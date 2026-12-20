import logging
from dataclasses import dataclass
from datetime import datetime, time, timezone
from html import escape

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError

from app import telegram
from app.db import Session
from app.models import (
    ALL_STATUSES,
    OPEN_STATUSES,
    PRODUCT_TYPES,
    Order,
    Product,
    Status,
    User,
    utcnow,
)
from app.security import decrypt_config, encrypt_config
from app.config import settings
from app.utils import TZ, jdate, parse_int

logger = logging.getLogger(__name__)

LINE = "〰️〰️〰️〰️〰️〰️"
TYPE_ICONS = {"vpn": "🚀", "stars": "⭐", "premium": "👑"}

MAX_INT = 2_147_483_647
MAX_BIGINT = 9_223_372_036_854_775_807


@dataclass
class Outcome:
    ok: bool
    message: str
    warn: bool = False
    skipped: bool = False


@dataclass
class Snap:
    id: int
    telegram_id: int
    product_type: str
    product_name: str
    recipient: str | None
    admin_message_id: int | None
    prev_status: str
    started: datetime | None = None
    expires: datetime | None = None


def _snap(order: Order) -> Snap:
    return Snap(
        id=order.id,
        telegram_id=order.telegram_id,
        product_type=order.product_type,
        product_name=order.product_name,
        recipient=order.recipient,
        admin_message_id=order.admin_message_id,
        prev_status=order.status,
        started=order.service_started_at,
        expires=order.service_expires_at,
    )


# --------------------------------------------------
# Messages sent to the buyer (same look as the bot)
# --------------------------------------------------

def approval_text(snap: Snap, code: str, resend: bool = False) -> str:
    icon = TYPE_ICONS.get(snap.product_type, "🛒")
    title = (
        "🔁 <b>ارسال مجدد اطلاعات سفارش</b>"
        if resend
        else "🎉 <b>سفارش شما تأیید شد!</b>"
    )

    lines = [
        title,
        LINE,
        "",
        f"{icon} محصول: {escape(snap.product_name)}",
        f"🔖 شماره سفارش: #{snap.id}",
    ]

    if snap.recipient:
        lines.append(f"🎯 گیرنده: {escape(snap.recipient)}")

    if snap.started:
        lines.append(f"📅 شروع سرویس: {jdate(snap.started, False)}")

    if snap.expires:
        lines.append(f"⏳ انقضای سرویس: {jdate(snap.expires, False)}")

    if code:
        if snap.product_type == "vpn":
            lines += [
                "",
                "🔑 <b>کد / کانفیگ شما:</b>",
                f"<code>{escape(code)}</code>",
            ]
        elif snap.product_type == "stars":
            lines += [
                "",
                "⭐ <b>استارز شما با موفقیت شارژ شد!</b>",
                f"<code>{escape(code)}</code>",
            ]
        elif snap.product_type == "premium":
            lines += [
                "",
                "👑 <b>اشتراک پرمیوم شما فعال شد!</b>",
                f"<code>{escape(code)}</code>",
            ]
        else:
            lines += [
                "",
                "🔑 <b>اطلاعات سفارش شما:</b>",
                f"<code>{escape(code)}</code>",
            ]

    if snap.product_type == "vpn":
        lines += ["", "📡 دریافت دوباره: /subscription"]

    lines += ["", f"از خریدت ممنونیم 💙 {escape(settings.brand)}"]

    return "\n".join(lines)


def rejection_text(order_id: int, reason: str | None) -> str:
    text = f"❌ <b>سفارش #{order_id} رد شد.</b>"

    if reason:
        text += f"\n\n📝 دلیل: {escape(reason)}"

    text += "\n\nدر صورت اشتباه بودن، با پشتیبانی در ارتباط باش."
    return text


# --------------------------------------------------
# Claim an order (safe against double handling)
# --------------------------------------------------

async def _claim(
    order_id: int,
    new_status: str,
    *,
    config: str | None = None,
    reason: str | None = None,
    started=None,
    expires=None,
):
    async with Session() as session:
        async with session.begin():
            order = await session.get(Order, order_id, with_for_update=True)

            if order is None or order.status not in OPEN_STATUSES:
                return None

            snap = _snap(order)
            order.status = new_status

            if new_status == Status.COMPLETED:
                order.delivered_at = utcnow()

                if config:
                    order.config_encrypted = config

                if started:
                    order.service_started_at = started
                    snap.started = started

                if expires:
                    order.service_expires_at = expires
                    snap.expires = expires
            else:
                order.reject_reason = reason

            return snap


async def _revert(order_id: int, status: str):
    async with Session() as session:
        async with session.begin():
            order = await session.get(Order, order_id, with_for_update=True)

            if order is not None:
                order.status = status
                order.delivered_at = None


async def approve_order(
    order_id: int,
    code: str = "",
    started=None,
    expires=None,
    allow_vpn: bool = True,
) -> Outcome:
    code = (code or "").strip()

    async with Session() as session:
        order = await session.get(Order, order_id)

        if order is None:
            return Outcome(False, "سفارش پیدا نشد.")

        if order.status not in OPEN_STATUSES:
            return Outcome(False, "این سفارش قبلاً بررسی شده است.")

        is_vpn = order.product_type == "vpn"

    if is_vpn and not allow_vpn:
        return Outcome(
            False,
            f"سفارش #{order_id} از نوع VPN است و کانفیگ لازم دارد.",
            skipped=True,
        )

    if is_vpn and len(code) < 5:
        return Outcome(False, "برای سفارش VPN باید کانفیگ را وارد کنی.")

    try:
        encrypted = encrypt_config(code) if code else None
    except Exception as exc:
        return Outcome(False, f"خطای رمزنگاری: {exc}")

    snap = await _claim(
        order_id,
        Status.COMPLETED,
        config=encrypted,
        started=started,
        expires=expires,
    )

    if snap is None:
        return Outcome(False, "این سفارش همین الان بررسی شد.")

    try:
        await telegram.send_message(
            snap.telegram_id,
            approval_text(snap, code),
        )
    except telegram.TelegramError as exc:
        await _revert(order_id, snap.prev_status)
        return Outcome(
            False,
            f"پیام به کاربر نرسید ({exc}). سفارش در صف ماند؛ دوباره تلاش کن.",
        )

    await telegram.clear_admin_buttons(snap.admin_message_id)

    return Outcome(True, f"سفارش #{order_id} تأیید و برای کاربر ارسال شد.")


async def reject_order(order_id: int, reason: str = "") -> Outcome:
    reason = (reason or "").strip() or None
    snap = await _claim(order_id, Status.REJECTED, reason=reason)

    if snap is None:
        return Outcome(False, "این سفارش قبلاً بررسی شده یا وجود ندارد.")

    delivered = True

    try:
        await telegram.send_message(
            snap.telegram_id,
            rejection_text(order_id, reason),
        )
    except telegram.TelegramError:
        delivered = False

    await telegram.clear_admin_buttons(snap.admin_message_id)

    if delivered:
        return Outcome(True, f"سفارش #{order_id} رد شد.")

    return Outcome(
        True,
        f"سفارش #{order_id} رد شد، ولی پیام به کاربر نرسید.",
        warn=True,
    )


async def resend_config(order_id: int) -> Outcome:
    async with Session() as session:
        order = await session.get(Order, order_id)

        if (
            order is None
            or order.product_type != "vpn"
            or order.status != Status.COMPLETED
            or not order.config_encrypted
        ):
            return Outcome(False, "کانفیگی برای ارسال مجدد وجود ندارد.")

        snap = _snap(order)
        encrypted = order.config_encrypted

    try:
        code = decrypt_config(encrypted)
        await telegram.send_message(
            snap.telegram_id,
            approval_text(snap, code, resend=True),
        )
    except (ValueError, RuntimeError, telegram.TelegramError) as exc:
        return Outcome(False, str(exc))

    return Outcome(True, "کانفیگ دوباره برای کاربر ارسال شد.")


async def set_status_manual(order_id: int, status: str) -> Outcome:
    if status not in ALL_STATUSES:
        return Outcome(False, "وضعیت نامعتبر است.")

    async with Session() as session:
        async with session.begin():
            order = await session.get(Order, order_id, with_for_update=True)

            if order is None:
                return Outcome(False, "سفارش پیدا نشد.")

            order.status = status

    return Outcome(True, "وضعیت سفارش بدون ارسال پیام تغییر کرد.")


# --------------------------------------------------
# Order queries
# --------------------------------------------------

def _order_conditions(status: str, ptype: str, q: str):
    conditions = []

    if status == "open":
        conditions.append(Order.status.in_(OPEN_STATUSES))
    elif status in ALL_STATUSES:
        conditions.append(Order.status == status)

    if ptype in PRODUCT_TYPES:
        conditions.append(Order.product_type == ptype)

    q = (q or "").strip()

    if q:
        like = f"%{q}%"
        parts = [
            User.username.ilike(like),
            User.first_name.ilike(like),
            User.phone.ilike(like),
            Order.product_name.ilike(like),
            Order.recipient.ilike(like),
        ]

        digits = q.lstrip("#")

        if digits.isdigit():
            number = int(digits)

            if number <= MAX_INT:
                parts.append(Order.id == number)

            if number <= MAX_BIGINT:
                parts.append(Order.telegram_id == number)

            stripped = digits.lstrip("0")

            if stripped:
                parts.append(User.phone.ilike(f"%{stripped}%"))

        conditions.append(or_(*parts))

    return conditions


def _order_user_join():
    return select(Order, User).join(
        User, User.telegram_id == Order.telegram_id, isouter=True
    )


async def list_orders(status, ptype, q, page, size):
    conditions = _order_conditions(status, ptype, q)

    count_query = (
        select(func.count())
        .select_from(Order)
        .join(User, User.telegram_id == Order.telegram_id, isouter=True)
        .where(*conditions)
    )

    query = _order_user_join().where(*conditions)
    query = query.order_by(
        Order.id.asc() if status == "open" else Order.id.desc()
    )
    query = query.limit(size).offset((page - 1) * size)

    async with Session() as session:
        total = await session.scalar(count_query) or 0
        rows = (await session.execute(query)).all()

    return rows, total


async def orders_of_user(telegram_id: int, limit: int = 50):
    query = (
        _order_user_join()
        .where(Order.telegram_id == telegram_id)
        .order_by(Order.id.desc())
        .limit(limit)
    )

    async with Session() as session:
        return (await session.execute(query)).all()


async def get_order_with_user(order_id: int):
    if order_id > MAX_INT:
        return None

    async with Session() as session:
        row = (
            await session.execute(
                _order_user_join().where(Order.id == order_id)
            )
        ).first()

    return (row[0], row[1]) if row else None


async def next_open_order_id(current_id: int):
    async with Session() as session:
        found = await session.scalar(
            select(func.min(Order.id)).where(
                Order.status.in_(OPEN_STATUSES),
                Order.id > current_id,
            )
        )

        if found is None:
            found = await session.scalar(
                select(func.min(Order.id)).where(
                    Order.status.in_(OPEN_STATUSES),
                    Order.id != current_id,
                )
            )

    return found


async def pending_count() -> int:
    async with Session() as session:
        return int(
            await session.scalar(
                select(func.count())
                .select_from(Order)
                .where(Order.status.in_(OPEN_STATUSES))
            )
            or 0
        )


async def dashboard_stats() -> dict:
    today = datetime.combine(
        datetime.now(TZ).date(), time.min, tzinfo=TZ
    ).astimezone(timezone.utc)

    async with Session() as session:
        async def count(model, *conditions):
            return int(
                await session.scalar(
                    select(func.count()).select_from(model).where(*conditions)
                )
                or 0
            )

        return {
            "users": await count(User),
            "users_phone": await count(User, User.phone.is_not(None)),
            "open": await count(Order, Order.status.in_(OPEN_STATUSES)),
            "completed": await count(Order, Order.status == Status.COMPLETED),
            "today": await count(Order, Order.created_at >= today),
            "products": await count(Product, Product.is_active.is_(True)),
            "revenue": int(
                await session.scalar(
                    select(func.coalesce(func.sum(Order.amount_toman), 0))
                    .where(Order.status == Status.COMPLETED)
                )
                or 0
            ),
        }


# --------------------------------------------------
# Users
# --------------------------------------------------

def _user_conditions(q: str):
    q = (q or "").strip()

    if not q:
        return []

    like = f"%{q}%"
    parts = [
        User.username.ilike(like),
        User.first_name.ilike(like),
        User.phone.ilike(like),
    ]

    digits = q.lstrip("#")

    if digits.isdigit():
        number = int(digits)

        if number <= MAX_BIGINT:
            parts.append(User.telegram_id == number)

        stripped = digits.lstrip("0")

        if stripped:
            parts.append(User.phone.ilike(f"%{stripped}%"))

    return [or_(*parts)]


async def list_users(q: str, page: int, size: int):
    conditions = _user_conditions(q)

    counts = (
        select(
            Order.telegram_id.label("tid"),
            func.count(Order.id).label("n"),
        )
        .group_by(Order.telegram_id)
        .subquery()
    )

    query = (
        select(User, func.coalesce(counts.c.n, 0))
        .outerjoin(counts, counts.c.tid == User.telegram_id)
        .where(*conditions)
        .order_by(User.id.desc())
        .limit(size)
        .offset((page - 1) * size)
    )

    async with Session() as session:
        total = await session.scalar(
            select(func.count()).select_from(User).where(*conditions)
        ) or 0
        rows = (await session.execute(query)).all()

    return rows, total


async def get_user_by_id(user_id: int):
    if user_id > MAX_INT:
        return None

    async with Session() as session:
        return await session.get(User, user_id)


async def same_phone_users(phone: str, exclude_telegram_id: int):
    if not phone:
        return []

    async with Session() as session:
        result = await session.execute(
            select(User).where(
                User.phone == phone,
                User.telegram_id != exclude_telegram_id,
            )
        )
        return list(result.scalars().all())


# --------------------------------------------------
# Products
# --------------------------------------------------

def parse_bulk_products(text: str):
    """Each line: name | price | description (optional)."""
    items, errors = [], []

    for number, raw in enumerate((text or "").splitlines(), 1):
        line = raw.strip()

        if not line:
            continue

        parts = [part.strip() for part in line.split("|", 2)]

        if len(parts) < 2 or not parts[0]:
            errors.append(number)
            continue

        try:
            price = parse_int(parts[1])
        except ValueError:
            errors.append(number)
            continue

        if price <= 0:
            errors.append(number)
            continue

        items.append((parts[0], price, parts[2] if len(parts) > 2 else ""))

    return items, errors


async def list_products():
    async with Session() as session:
        result = await session.execute(
            select(Product).order_by(Product.id.desc())
        )
        return list(result.scalars().all())


async def get_product(product_id: int):
    if product_id > MAX_INT:
        return None

    async with Session() as session:
        return await session.get(Product, product_id)


async def add_products(ptype: str, items) -> int:
    async with Session() as session:
        async with session.begin():
            for name, price, description in items:
                session.add(
                    Product(
                        name=name,
                        product_type=ptype,
                        price_toman=price,
                        description=description,
                        is_active=True,
                    )
                )

    return len(items)


async def update_product(product_id, name, ptype, price, description):
    async with Session() as session:
        async with session.begin():
            product = await session.get(Product, product_id)

            if product is None:
                return False

            product.name = name
            product.product_type = ptype
            product.price_toman = price
            product.description = description
            return True


async def toggle_product(product_id: int):
    async with Session() as session:
        async with session.begin():
            product = await session.get(Product, product_id)

            if product is None:
                return None

            product.is_active = not product.is_active
            return product.is_active


async def delete_product(product_id: int) -> str:
    async with Session() as session:
        product = await session.get(Product, product_id)

        if product is None:
            return "missing"

        try:
            await session.delete(product)
            await session.commit()
            return "deleted"
        except IntegrityError:
            await session.rollback()

    # The product has orders, so it is deactivated instead of deleted.
    async with Session() as session:
        async with session.begin():
            product = await session.get(Product, product_id)

            if product is not None:
                product.is_active = False

    return "deactivated"