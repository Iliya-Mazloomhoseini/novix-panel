```python
import os
import html
import json
import asyncio
import urllib.request
import urllib.parse
import urllib.error

from contextlib import asynccontextmanager
from datetime import datetime

from cryptography.fernet import Fernet, InvalidToken

from fastapi import FastAPI, Request, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from starlette.middleware.sessions import SessionMiddleware

from sqlalchemy import select, func, desc
from sqlalchemy.exc import SQLAlchemyError

from app.db import Session, init_db
from app.models import User, GemTopup, Order, Product, GemVault, GemLedger


# ---------------------------------------------------------
# Settings
# ---------------------------------------------------------

PANEL_USERNAME = os.getenv("PANEL_USERNAME", "admin")
PANEL_PASSWORD = os.getenv("PANEL_PASSWORD", "")
SESSION_SECRET = os.getenv("SESSION_SECRET", "")
BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN") or os.getenv("BOT_TOKEN", "")
ENCRYPTION_KEY = os.getenv("ENCRYPTION_KEY", "")

if not PANEL_PASSWORD:
    raise RuntimeError("PANEL_PASSWORD is missing")

if not SESSION_SECRET:
    raise RuntimeError("SESSION_SECRET is missing")

if not ENCRYPTION_KEY:
    raise RuntimeError("ENCRYPTION_KEY is missing")

try:
    cipher = Fernet(ENCRYPTION_KEY.encode())
except Exception as exc:
    raise RuntimeError("ENCRYPTION_KEY is invalid") from exc


# ---------------------------------------------------------
# Helpers
# ---------------------------------------------------------

def e(value):
    return html.escape(str(value if value is not None else ""))


def money(value):
    return f"{int(value or 0):,} تومان"


def gems(value):
    return f"{int(value or 0):,} Gem"


def encrypt_text(value):
    if not value:
        return None
    return cipher.encrypt(value.encode("utf-8")).decode("utf-8")


def decrypt_text(value):
    if not value:
        return ""
    try:
        return cipher.decrypt(value.encode("utf-8")).decode("utf-8")
    except (InvalidToken, ValueError):
        return "خطا در رمزگشایی اطلاعات تحویل"


def telegram_request(method, data=None):
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN is missing")

    url = f"https://api.telegram.org/bot{BOT_TOKEN}/{method}"
    encoded = urllib.parse.urlencode(data or {}).encode()

    req = urllib.request.Request(
        url,
        data=encoded,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )

    with urllib.request.urlopen(req, timeout=20) as response:
        result = json.loads(response.read().decode("utf-8"))

    if not result.get("ok"):
        raise RuntimeError(result.get("description", "Telegram API error"))

    return result


def send_telegram_message(chat_id, message):
    return telegram_request(
        "sendMessage",
        {
            "chat_id": str(chat_id),
            "text": message,
            "parse_mode": "HTML",
        },
    )


async def notify_user(chat_id, message):
    try:
        await asyncio.to_thread(
            send_telegram_message,
            chat_id,
            message,
        )
        return True
    except Exception:
        return False


async def get_receipt_file(file_id):
    if not BOT_TOKEN:
        raise RuntimeError("توکن ربات تنظیم نشده است")

    result = await asyncio.to_thread(
        telegram_request,
        "getFile",
        {"file_id": file_id},
    )

    file_path = result["result"]["file_path"]

    url = f"https://api.telegram.org/file/bot{BOT_TOKEN}/{file_path}"

    def download():
        request = urllib.request.Request(url)
        with urllib.request.urlopen(request, timeout=30) as response:
            content_type = response.headers.get("Content-Type", "")
            content = response.read(20 * 1024 * 1024 + 1)

        if len(content) > 20 * 1024 * 1024:
            raise RuntimeError("فایل بزرگ‌تر از حد مجاز است")

        return content, content_type

    return await asyncio.to_thread(download)


def redirect(path):
    return RedirectResponse(path, status_code=303)


def layout(title, content, request):
    logged_in = request.session.get("logged_in") is True

    if logged_in:
        sidebar = """
        <aside class="sidebar">
            <div class="brand">NO-VIX <span>ADMIN</span></div>
            <a href="/">داشبورد</a>
            <a href="/products">مدیریت محصولات</a>
            <a href="/vault">خزانه جم</a>
            <a href="/topups">شارژهای جم</a>
            <a href="/orders">سفارش‌ها</a>
            <a href="/users">کاربران</a>
            <a href="/logout" class="logout">خروج از پنل</a>
        </aside>
        """
    else:
        sidebar = ""

    return f"""
    <!DOCTYPE html>
    <html lang="fa" dir="rtl">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1">
        <title>{e(title)} | No-vix Admin</title>
        <link rel="preconnect" href="https://fonts.googleapis.com">
        <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
        <link href="https://fonts.googleapis.com/css2?family=Vazirmatn:wght@400;500;600;700;800&display=swap" rel="stylesheet">
        <style>
            * {{ box-sizing: border-box; }}
            body {{
                margin: 0;
                background: #100d1c;
                color: #f5f2ff;
                font-family: Vazirmatn, sans-serif;
            }}
            a {{ color: inherit; text-decoration: none; }}
            .sidebar {{
                position: fixed;
                right: 0;
                top: 0;
                bottom: 0;
                width: 235px;
                background: #191329;
                border-left: 1px solid #302544;
                padding: 28px 18px;
            }}
            .brand {{
                font-size: 23px;
                font-weight: 800;
                color: #ff65b5;
                margin: 0 10px 35px;
            }}
            .brand span {{
                display: block;
                color: #a99bbf;
                font-size: 11px;
                letter-spacing: 4px;
            }}
            .sidebar a {{
                display: block;
                padding: 13px 15px;
                margin: 5px 0;
                border-radius: 12px;
                color: #c9bfdc;
                transition: .2s;
            }}
            .sidebar a:hover {{
                background: #302342;
                color: white;
            }}
            .sidebar .logout {{
                margin-top: 35px;
                color: #ff8caa;
            }}
            .main {{
                margin-right: 235px;
                padding: 30px;
                max-width: 1500px;
            }}
            h1 {{ font-size: 25px; margin: 0 0 25px; }}
            h2 {{ font-size: 18px; margin: 0 0 18px; }}
            .muted {{ color: #a99dbb; }}
            .grid {{
                display: grid;
                grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
                gap: 15px;
                margin-bottom: 25px;
            }}
            .card {{
                background: #1c172b;
                border: 1px solid #342847;
                border-radius: 17px;
                padding: 20px;
                margin-bottom: 18px;
            }}
            .stat {{
                font-size: 25px;
                font-weight: 800;
                color: #ff78bf;
                margin-top: 10px;
            }}
            .btn {{
                display: inline-block;
                border: 0;
                border-radius: 10px;
                padding: 10px 16px;
                background: #d946a0;
                color: white;
                font-family: inherit;
                cursor: pointer;
                font-size: 13px;
                margin: 3px;
            }}
            .btn:hover {{ opacity: .85; }}
            .btn.secondary {{ background: #403454; }}
            .btn.danger {{ background: #a93655; }}
            .btn.success {{ background: #197c65; }}
            input, select, textarea {{
                width: 100%;
                background: #100d1c;
                color: white;
                border: 1px solid #443456;
                border-radius: 10px;
                padding: 12px;
                margin: 7px 0 15px;
                font-family: inherit;
                outline: none;
            }}
            textarea {{ min-height: 120px; resize: vertical; }}
            label {{
                display: block;
                color: #c8bdd8;
                font-size: 13px;
            }}
            table {{
                width: 100%;
                border-collapse: collapse;
                min-width: 650px;
            }}
            th, td {{
                padding: 13px 10px;
                border-bottom: 1px solid #342847;
                text-align: right;
                font-size: 13px;
            }}
            th {{ color: #ff83c4; }}
            .table-wrap {{ overflow-x: auto; }}
            .tag {{
                display: inline-block;
                padding: 5px 9px;
                border-radius: 8px;
                background: #342847;
                font-size: 12px;
            }}
            .notice {{
                padding: 13px;
                background: #2b2039;
                border: 1px solid #49345d;
                border-radius: 12px;
                margin-bottom: 15px;
                color: #e8dafa;
            }}
            .form-grid {{
                display: grid;
                grid-template-columns: repeat(2, minmax(0, 1fr));
                gap: 12px;
            }}
            @media(max-width: 800px) {{
                .sidebar {{
                    position: static;
                    width: 100%;
                    padding: 12px;
                    display: flex;
                    flex-wrap: wrap;
                    gap: 4px;
                }}
                .brand {{
                    width: 100%;
                    margin: 5px 10px;
                }}
                .sidebar a {{ padding: 9px; font-size: 12px; }}
                .sidebar .logout {{ margin-top: 0; }}
                .main {{ margin: 0; padding: 17px; }}
                .form-grid {{ grid-template-columns: 1fr; }}
            }}
        </style>
    </head>
    <body>
        {sidebar}
        <main class="main">
            {content}
        </main>
    </body>
    </html>
    """


def page(title, content, request):
    return HTMLResponse(layout(title, content, request))


def login_required(request):
    if request.session.get("logged_in") is not True:
        return False
    return True


# ---------------------------------------------------------
# Application
# ---------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()

    async with Session() as db:
        vault = await db.get(GemVault, 1)
        if vault is None:
            db.add(GemVault(id=1, balance=100000))
            await db.commit()

    yield


app = FastAPI(title="No-vix Admin", lifespan=lifespan)

app.add_middleware(
    SessionMiddleware,
    secret_key=SESSION_SECRET,
    https_only=True,
    same_site="lax",
)


# ---------------------------------------------------------
# Login
# ---------------------------------------------------------

@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    if login_required(request):
        return redirect("/")

    content = """
    <div style="max-width:420px;margin:9vh auto">
        <div class="card">
            <h1 style="text-align:center">NO-VIX ADMIN</h1>
            <p class="muted" style="text-align:center">ورود به پنل مدیریت</p>
            <form method="post" action="/login">
                <label>نام کاربری</label>
                <input name="username" required>
                <label>رمز عبور</label>
                <input name="password" type="password" required>
                <button class="btn" style="width:100%">ورود</button>
            </form>
        </div>
    </div>
    """
    return page("ورود", content, request)


@app.post("/login")
async def login(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
):
    if username == PANEL_USERNAME and password == PANEL_PASSWORD:
        request.session.clear()
        request.session["logged_in"] = True
        return redirect("/")

    content = """
    <div class="card">
        <h2>اطلاعات ورود اشتباه است.</h2>
        <a class="btn" href="/login">تلاش مجدد</a>
    </div>
    """
    return page("خطا در ورود", content, request)


@app.get("/logout")
async def logout(request: Request):
    request.session.clear()
    return redirect("/login")


# ---------------------------------------------------------
# Dashboard
# ---------------------------------------------------------

@app.get("/", response_class=HTMLResponse)
async def dashboard(request: Request):
    if not login_required(request):
        return redirect("/login")

    async with Session() as db:
        users_count = await db.scalar(
            select(func.count(User.id))
        ) or 0

        pending_topups = await db.scalar(
            select(func.count(GemTopup.id)).where(
                GemTopup.status == "pending"
            )
        ) or 0

        pending_orders = await db.scalar(
            select(func.count(Order.id)).where(
                Order.status.in_(["pending", "pending_delivery", "awaiting_service"])
            )
        ) or 0

        active_products = await db.scalar(
            select(func.count(Product.id)).where(
                Product.is_active.is_(True)
            )
        ) or 0

        vault = await db.get(GemVault, 1)
        vault_balance = vault.balance if vault else 0

        recent = (
            await db.scalars(
                select(Order).order_by(desc(Order.id)).limit(10)
            )
        ).all()

    rows = ""
    for order in recent:
        rows += f"""
        <tr>
            <td>#{order.id}</td>
            <td>{e(order.telegram_id)}</td>
            <td>{e(order.product_name)}</td>
            <td>{gems(order.amount_gem)}</td>
            <td><span class="tag">{e(order.status)}</span></td>
            <td><a class="btn secondary" href="/orders/{order.id}">مشاهده</a></td>
        </tr>
        """

    content = f"""
    <h1>داشبورد مدیریت</h1>

    <div class="grid">
        <div class="card">
            <div class="muted">کاربران</div>
            <div class="stat">{users_count:,}</div>
        </div>
        <div class="card">
            <div class="muted">شارژهای در انتظار</div>
            <div class="stat">{pending_topups:,}</div>
        </div>
        <div class="card">
            <div class="muted">سفارش‌های در انتظار</div>
            <div class="stat">{pending_orders:,}</div>
        </div>
        <div class="card">
            <div class="muted">محصولات فعال</div>
            <div class="stat">{active_products:,}</div>
        </div>
        <div class="card">
            <div class="muted">موجودی خزانه</div>
            <div class="stat">{vault_balance:,}</div>
            <div class="muted">Gem</div>
        </div>
    </div>

    <div class="card">
        <h2>آخرین سفارش‌ها</h2>
        <div class="table-wrap">
            <table>
                <tr>
                    <th>شماره</th><th>شناسه تلگرام</th><th>محصول</th>
                    <th>مبلغ</th><th>وضعیت</th><th>عملیات</th>
                </tr>
                {rows or '<tr><td colspan="6">سفارشی وجود ندارد.</td></tr>'}
            </table>
        </div>
    </div>
    """
    return page("داشبورد", content, request)


# ---------------------------------------------------------
# Products
# ---------------------------------------------------------

@app.get("/products", response_class=HTMLResponse)
async def products_page(request: Request):
    if not login_required(request):
        return redirect("/login")

    async with Session() as db:
        products = (
            await db.scalars(
                select(Product).order_by(desc(Product.id))
            )
        ).all()

    rows = ""
    for product in products:
        rows += f"""
        <tr>
            <td>{product.id}</td>
            <td>{e(product.name)}</td>
            <td>{e(product.product_type)}</td>
            <td>{gems(product.price_gem)}</td>
            <td>{money(product.price_toman)}</td>
            <td>{'فعال' if product.is_active else 'غیرفعال'}</td>
            <td>
                <form method="post" action="/products/{product.id}/toggle">
                    <button class="btn secondary">تغییر وضعیت</button>
                </form>
                <form method="post" action="/products/{product.id}/delete">
                    <button class="btn danger">حذف</button>
                </form>
            </td>
        </tr>
        """

    content = f"""
    <h1>مدیریت محصولات</h1>

    <div class="card">
        <h2>افزودن محصول جدید</h2>
        <form method="post" action="/products/add">
            <div class="form-grid">
                <div>
                    <label>نام محصول</label>
                    <input name="name" required maxlength="200">
                </div>
                <div>
                    <label>نوع محصول</label>
                    <select name="product_type">
                        <option value="vpn">VPN</option>
                        <option value="premium">تلگرام پرمیوم</option>
                    </select>
                </div>
                <div>
                    <label>قیمت به Gem</label>
                    <input name="price_gem" type="number" min="0" value="0" required>
                </div>
                <div>
                    <label>قیمت به تومان</label>
                    <input name="price_toman" type="number" min="0" value="0" required>
                </div>
            </div>
            <label>توضیحات</label>
            <textarea name="description"></textarea>
            <button class="btn">افزودن محصول</button>
        </form>
    </div>

    <div class="card">
        <h2>فهرست محصولات</h2>
        <div class="table-wrap">
            <table>
                <tr>
                    <th>ID</th><th>نام</th><th>نوع</th><th>قیمت جم</th>
                    <th>قیمت تومان</th><th>وضعیت</th><th>عملیات</th>
                </tr>
                {rows or '<tr><td colspan="7">محصولی ثبت نشده است.</td></tr>'}
            </table>
        </div>
    </div>
    """
    return page("محصولات", content, request)


@app.post("/products/add")
async def add_product(
    request: Request,
    name: str = Form(...),
    product_type: str = Form(...),
    price_gem: int = Form(...),
    price_toman: int = Form(...),
    description: str = Form(""),
):
    if not login_required(request):
        return redirect("/login")

    if product_type not in ("vpn", "premium"):
        raise HTTPException(400, "نوع محصول نامعتبر است")

    if price_gem < 0 or price_toman < 0:
        raise HTTPException(400, "قیمت نامعتبر است")

    async with Session() as db:
        db.add(
            Product(
                name=name.strip(),
                product_type=product_type,
                description=description.strip(),
                price_gem=price_gem,
                price_toman=price_toman,
                is_active=True,
            )
        )
        await db.commit()

    return redirect("/products")


@app.post("/products/{product_id}/toggle")
async def toggle_product(request: Request, product_id: int):
    if not login_required(request):
        return redirect("/login")

    async with Session() as db:
        product = await db.get(Product, product_id)
        if product:
            product.is_active = not product.is_active
            await db.commit()

    return redirect("/products")


@app.post("/products/{product_id}/delete")
async def delete_product(request: Request, product_id: int):
    if not login_required(request):
        return redirect("/login")

    async with Session() as db:
        product = await db.get(Product, product_id)
        if product:
            product.is_active = False
            await db.commit()

    return redirect("/products")


# ---------------------------------------------------------
# Gem Vault
# ---------------------------------------------------------

@app.get("/vault", response_class=HTMLResponse)
async def vault_page(request: Request):
    if not login_required(request):
        return redirect("/login")

    async with Session() as db:
        vault = await db.get(GemVault, 1)
        balance = vault.balance if vault else 0

        ledger = (
            await db.scalars(
                select(GemLedger).order_by(desc(GemLedger.id)).limit(30)
            )
        ).all()

    rows = ""
    for item in ledger:
        rows += f"""
        <tr>
            <td>{item.id}</td>
            <td>{e(item.transaction_type)}</td>
            <td>{item.amount:,}</td>
            <td>{item.balance_after:,}</td>
            <td>{e(item.description)}</td>
            <td>{item.created_at}</td>
        </tr>
        """

    content = f"""
    <h1>خزانه جم</h1>

    <div class="card">
        <div class="muted">موجودی فعلی خزانه</div>
        <div class="stat">{balance:,} Gem</div>
    </div>

    <div class="card">
        <h2>افزایش موجودی خزانه</h2>
        <form method="post" action="/vault/add">
            <label>مقدار Gem</label>
            <input name="amount" type="number" min="1" required>
            <label>توضیحات</label>
            <input name="description" maxlength="500">
            <button class="btn">ثبت افزایش موجودی</button>
        </form>
    </div>

    <div class="card">
        <h2>تراکنش‌های اخیر</h2>
        <div class="table-wrap">
            <table>
                <tr>
                    <th>ID</th><th>نوع</th><th>مقدار</th>
                    <th>موجودی بعد</th><th>توضیحات</th><th>تاریخ</th>
                </tr>
                {rows or '<tr><td colspan="6">تراکنشی وجود ندارد.</td></tr>'}
            </table>
        </div>
    </div>
    """
    return page("خزانه جم", content, request)


@app.post("/vault/add")
async def vault_add(
    request: Request,
    amount: int = Form(...),
    description: str = Form(""),
):
    if not login_required(request):
        return redirect("/login")

    if amount <= 0:
        raise HTTPException(400, "مقدار باید مثبت باشد")

    async with Session() as db:
        vault = await db.get(GemVault, 1)

        if vault is None:
            vault = GemVault(id=1, balance=0)
            db.add(vault)
            await db.flush()

        vault.balance += amount

        db.add(
            GemLedger(
                telegram_id=None,
                transaction_type="vault_add",
                amount=amount,
                balance_after=vault.balance,
                description=description.strip() or "افزایش دستی خزانه",
                reference_id=None,
            )
        )
        await db.commit()

    return redirect("/vault")


# ---------------------------------------------------------
# Topups
# ---------------------------------------------------------

@app.get("/topups", response_class=HTMLResponse)
async def topups_page(request: Request):
    if not login_required(request):
        return redirect("/login")

    async with Session() as db:
        topups = (
            await db.scalars(
                select(GemTopup).order_by(desc(GemTopup.id)).limit(300)
            )
        ).all()

    rows = ""
    for topup in topups:
        receipt = (
            f'<a class="btn secondary" href="/receipts/topup/{topup.id}">مشاهده فیش</a>'
            if topup.receipt_file_id else "بدون فیش"
        )

        actions = ""
        if topup.status == "pending":
            actions = f"""
            <form method="post" action="/topups/{topup.id}/approve">
                <button class="btn success">تأیید و واریز جم</button>
            </form>
            <form method="post" action="/topups/{topup.id}/reject">
                <button class="btn danger">رد شارژ</button>
            </form>
            """

        rows += f"""
        <tr>
            <td>#{topup.id}</td>
            <td>{topup.telegram_id}</td>
            <td>{gems(topup.amount_gem)}</td>
            <td>{money(topup.amount_toman)}</td>
            <td><span class="tag">{e(topup.status)}</span></td>
            <td>{receipt}</td>
            <td>{actions}</td>
        </tr>
        """

    content = f"""
    <h1>شارژهای جم</h1>
    <div class="card">
        <div class="table-wrap">
            <table>
                <tr>
                    <th>شماره</th><th>کاربر</th><th>مقدار جم</th>
                    <th>مبلغ</th><th>وضعیت</th><th>فیش</th><th>عملیات</th>
                </tr>
                {rows or '<tr><td colspan="7">شارژی ثبت نشده است.</td></tr>'}
            </table>
        </div>
    </div>
    """
    return page("شارژهای جم", content, request)


@app.post("/topups/{topup_id}/approve")
async def approve_topup(request: Request, topup_id: int):
    if not login_required(request):
        return redirect("/login")

    user_id = None
    amount = 0

    async with Session() as db:
        topup = await db.scalar(
            select(GemTopup)
            .where(GemTopup.id == topup_id)
            .with_for_update()
        )

        if topup is None:
            raise HTTPException(404, "شارژ پیدا نشد")

        if topup.status != "pending":
            return redirect("/topups")

        user = await db.scalar(
            select(User)
            .where(User.telegram_id == topup.telegram_id)
            .with_for_update()
        )

        if user is None:
            raise HTTPException(404, "کاربر پیدا نشد")

        vault = await db.scalar(
            select(GemVault)
            .where(GemVault.id == 1)
            .with_for_update()
        )

        if vault is None:
            raise HTTPException(500, "خزانه جم وجود ندارد")

        if vault.balance < topup.amount_gem:
            raise HTTPException(400, "موجودی خزانه برای این شارژ کافی نیست")

        amount = topup.amount_gem
        user.gem_balance += amount
        vault.balance -= amount
        topup.status = "approved"

        db.add(
            GemLedger(
                telegram_id=user.telegram_id,
                transaction_type="topup",
                amount=amount,
                balance_after=user.gem_balance,
                description=f"تأیید شارژ شماره {topup.id}",
                reference_id=topup.id,
            )
        )

        db.add(
            GemLedger(
                telegram_id=None,
                transaction_type="vault_sale",
                amount=-amount,
                balance_after=vault.balance,
                description=f"فروش جم به کاربر {user.telegram_id}",
                reference_id=topup.id,
            )
        )

        user_id = user.telegram_id
        await db.commit()

    await notify_user(
        user_id,
        f"✅ شارژ جم شما تأیید شد.\n\n💎 مقدار واریزی: {amount:,} Gem",
    )

    return redirect("/topups")


@app.post("/topups/{topup_id}/reject")
async def reject_topup(request: Request, topup_id: int):
    if not login_required(request):
        return redirect("/login")

    user_id = None

    async with Session() as db:
        topup = await db.scalar(
            select(GemTopup)
            .where(GemTopup.id == topup_id)
            .with_for_update()
        )

        if topup is None:
            raise HTTPException(404, "شارژ پیدا نشد")

        if topup.status != "pending":
            return redirect("/topups")

        topup.status = "rejected"
        user_id = topup.telegram_id
        amount = topup.amount_gem
        await db.commit()

    await notify_user(
        user_id,
        f"❌ درخواست شارژ شماره {topup_id} رد شد.\nمقدار درخواست: {amount:,} Gem",
    )

    return redirect("/topups")


# ---------------------------------------------------------
# Receipts
# ---------------------------------------------------------

@app.get("/receipts/{receipt_type}/{item_id}")
async def receipt_view(
    request: Request,
    receipt_type: str,
    item_id: int,
):
    if not login_required(request):
        return redirect("/login")

    if receipt_type not in ("order", "topup"):
        raise HTTPException(404, "نوع فیش نامعتبر است")

    async with Session() as db:
        if receipt_type == "order":
            item = await db.get(Order, item_id)
        else:
            item = await db.get(GemTopup, item_id)

        if item is None or not item.receipt_file_id:
            raise HTTPException(404, "فیش پیدا نشد")

        file_id = item.receipt_file_id

    try:
        content, content_type = await get_receipt_file(file_id)
    except Exception:
        raise HTTPException(502, "دریافت فیش از تلگرام ناموفق بود")

    allowed = (
        content_type.startswith("image/")
        or content_type == "application/pdf"
    )

    if not allowed:
        raise HTTPException(415, "نوع فایل پشتیبانی نمی‌شود")

    return Response(
        content=content,
        media_type=content_type,
        headers={"Content-Disposition": "inline"},
    )


# ---------------------------------------------------------
# Orders
# ---------------------------------------------------------

@app.get("/orders", response_class=HTMLResponse)
async def orders_page(request: Request):
    if not login_required(request):
        return redirect("/login")

    async with Session() as db:
        orders = (
            await db.scalars(
                select(Order).order_by(desc(Order.id)).limit(300)
            )
        ).all()

    rows = ""
    for order in orders:
        receipt = (
            f'<a class="btn secondary" href="/receipts/order/{order.id}">فیش</a>'
            if order.receipt_file_id else "-"
        )

        rows += f"""
        <tr>
            <td>#{order.id}</td>
            <td>{order.telegram_id}</td>
            <td>{e(order.product_name)}</td>
            <td>{e(order.product_type)}</td>
            <td>{gems(order.amount_gem)}</td>
            <td><span class="tag">{e(order.status)}</span></td>
            <td>{receipt}</td>
            <td><a class="btn secondary" href="/orders/{order.id}">مدیریت</a></td>
        </tr>
        """

    content = f"""
    <h1>مدیریت سفارش‌ها</h1>
    <div class="card">
        <div class="table-wrap">
            <table>
                <tr>
                    <th>شماره</th><th>کاربر</th><th>محصول</th>
                    <th>نوع</th><th>مبلغ</th><th>وضعیت</th>
                    <th>فیش</th><th>مدیریت</th>
                </tr>
                {rows or '<tr><td colspan="8">سفارشی وجود ندارد.</td></tr>'}
            </table>
        </div>
    </div>
    """
    return page("سفارش‌ها", content, request)


@app.get("/orders/{order_id}", response_class=HTMLResponse)
async def order_detail(request: Request, order_id: int):
    if not login_required(request):
        return redirect("/login")

    async with Session() as db:
        order = await db.get(Order, order_id)

        if order is None:
            raise HTTPException(404, "سفارش پیدا نشد")

        delivery = decrypt_text(order.config_encrypted)

    receipt = (
        f'<a class="btn secondary" href="/receipts/order/{order.id}">مشاهده فیش پرداخت</a>'
        if order.receipt_file_id else "فیشی ثبت نشده است"
    )

    content = f"""
    <h1>مدیریت سفارش #{order.id}</h1>

    <div class="card">
        <h2>اطلاعات سفارش</h2>
        <p>شناسه تلگرام: <b>{order.telegram_id}</b></p>
        <p>محصول: <b>{e(order.product_name)}</b></p>
        <p>نوع محصول: <b>{e(order.product_type)}</b></p>
        <p>مبلغ: <b>{gems(order.amount_gem)}</b></p>
        <p>مبلغ تومانی: <b>{money(order.amount_toman)}</b></p>
        <p>گیرنده: <b>{e(order.recipient or '-')}</b></p>
        <p>وضعیت فعلی: <span class="tag">{e(order.status)}</span></p>
        <p>تاریخ ثبت: {e(order.created_at)}</p>
        <p>{receipt}</p>
    </div>

    <div class="card">
        <h2>اطلاعات تحویل محصول</h2>
        <div class="notice">
            لینک یا کانفیگ VPN را اینجا وارد کن.
            برای تلگرام پرمیوم هم می‌توانی توضیحات فعال‌سازی را ثبت کنی.
            اطلاعات با کلید رمزنگاری پنل ذخیره می‌شوند.
        </div>

        <form method="post" action="/orders/{order.id}/update">
            <label>لینک یا کانفیگ / پیام تحویل به مشتری</label>
            <textarea name="delivery" placeholder="اطلاعات تحویل را اینجا وارد کن...">{e(delivery)}</textarea>

            <label>وضعیت سفارش</label>
            <select name="status">
                <option value="pending" {'selected' if order.status == 'pending' else ''}>در انتظار</option>
                <option value="pending_delivery" {'selected' if order.status == 'pending_delivery' else ''}>در انتظار تحویل</option>
                <option value="awaiting_service" {'selected' if order.status == 'awaiting_service' else ''}>در انتظار سرویس</option>
                <option value="approved" {'selected' if order.status == 'approved' else ''}>تأیید شده</option>
                <option value="completed" {'selected' if order.status == 'completed' else ''}>تکمیل شده</option>
                <option value="rejected" {'selected' if order.status == 'rejected' else ''}>رد شده</option>
                <option value="cancelled" {'selected' if order.status == 'cancelled' else ''}>لغو شده</option>
            </select>

            <button class="btn">ذخیره و اعمال وضعیت</button>
            <a class="btn secondary" href="/orders">بازگشت</a>
        </form>
    </div>
    """
    return page("جزئیات سفارش", content, request)


@app.post("/orders/{order_id}/update")
async def update_order(
    request: Request,
    order_id: int,
    delivery: str = Form(""),
    status: str = Form(...),
):
    if not login_required(request):
        return redirect("/login")

    allowed_statuses = {
        "pending",
        "pending_delivery",
        "awaiting_service",
        "approved",
        "completed",
        "rejected",
        "cancelled",
    }

    if status not in allowed_statuses:
        raise HTTPException(400, "وضعیت نامعتبر است")

    notify_id = None
    notify_message = None

    async with Session() as db:
        order = await db.scalar(
            select(Order)
            .where(Order.id == order_id)
            .with_for_update()
        )

        if order is None:
            raise HTTPException(404, "سفارش پیدا نشد")

        old_status = order.status

        # Store delivery information encrypted.
        order.config_encrypted = encrypt_text(delivery.strip()) if delivery.strip() else None
        order.status = status

        # Refund VPN Gem once when rejected or cancelled.
        if (
            status in ("rejected", "cancelled")
            and order.product_type == "vpn"
            and order.amount_gem > 0
        ):
            existing_refund = await db.scalar(
                select(GemLedger.id).where(
                    GemLedger.transaction_type == "refund",
                    GemLedger.reference_id == order.id,
                    GemLedger.telegram_id == order.telegram_id,
                ).limit(1)
            )

            if existing_refund is None:
                user = await db.scalar(
                    select(User)
                    .where(User.telegram_id == order.telegram_id)
                    .with_for_update()
                )

                if user:
                    user.gem_balance += order.amount_gem

                    db.add(
                        GemLedger(
                            telegram_id=user.telegram_id,
                            transaction_type="refund",
                            amount=order.amount_gem,
                            balance_after=user.gem_balance,
                            description=f"بازپرداخت سفارش VPN شماره {order.id}",
                            reference_id=order.id,
                        )
                    )

                    notify_id = user.telegram_id
                    notify_message = (
                        f"💎 مبلغ {order.amount_gem:,} Gem بابت لغو یا رد سفارش "
                        f"شماره {order.id} به کیف پول شما برگشت داده شد."
                    )

        # Notify customer when the order is completed.
        if status == "completed" and old_status != "completed":
            notify_id = order.telegram_id

            if delivery.strip():
                notify_message = (
                    f"✅ سفارش شما تکمیل شد.\n"
                    f"شماره سفارش: {order.id}\n\n"
                    f"اطلاعات تحویل:\n{html.escape(delivery.strip())}"
                )
            else:
                notify_message = (
                    f"✅ سفارش شماره {order.id} تکمیل شد."
                )

        # Notify customer about rejection if no refund notification exists.
        if status == "rejected" and old_status != "rejected" and notify_message is None:
            notify_id = order.telegram_id
            notify_message = f"❌ سفارش شماره {order.id} رد شد."

        await db.commit()

    if notify_id and notify_message:
        await notify_user(notify_id, notify_message)

    return redirect(f"/orders/{order_id}")


# ---------------------------------------------------------
# Users
# ---------------------------------------------------------

@app.get("/users", response_class=HTMLResponse)
async def users_page(
    request: Request,
    q: str = "",
):
    if not login_required(request):
        return redirect("/login")

    async with Session() as db:
        statement = select(User).order_by(desc(User.id))

        if q.strip():
            search = q.strip()

            if search.isdigit():
                statement = statement.where(
                    User.telegram_id == int(search)
                )
            else:
                statement = statement.where(
                    User.username.ilike(f"%{search}%")
                )

        users = (
            await db.scalars(statement.limit(300))
        ).all()

    rows = ""
    for user in users:
        rows += f"""
        <tr>
            <td>{user.id}</td>
            <td>{user.telegram_id}</td>
            <td>{e(user.username or '-')}</td>
            <td>{e(user.first_name or '-')}</td>
            <td>{gems(user.gem_balance)}</td>
            <td>{e(user.created_at)}</td>
        </tr>
        """

    content = f"""
    <h1>مدیریت کاربران</h1>

    <div class="card">
        <form method="get" action="/users">
            <label>جستجو با شناسه تلگرام یا نام کاربری</label>
            <input name="q" value="{e(q)}" placeholder="Telegram ID یا username">
            <button class="btn">جستجو</button>
            <a class="btn secondary" href="/users">پاک کردن جستجو</a>
        </form>
    </div>

    <div class="card">
        <div class="table-wrap">
            <table>
                <tr>
                    <th>ID</th><th>شناسه تلگرام</th><th>نام کاربری</th>
                    <th>نام</th><th>موجودی</th><th>تاریخ عضویت</th>
                </tr>
                {rows or '<tr><td colspan="6">کاربری پیدا نشد.</td></tr>'}
            </table>
        </div>
    </div>
    """
    return page("کاربران", content, request)
```