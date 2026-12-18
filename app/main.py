
import os
import json
import asyncio
import urllib.request
import urllib.parse
import urllib.error
from contextlib import asynccontextmanager
from html import escape

from fastapi import FastAPI, Request, Form
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from starlette.middleware.sessions import SessionMiddleware

from sqlalchemy import select, func, desc

from app.db import Session, init_db
from app.models import (
    User,
    GemTopup,
    Order,
    Product,
    GemVault,
    GemLedger,
)


# =========================
# تنظیمات
# =========================

PANEL_USERNAME = os.getenv("PANEL_USERNAME", "admin")
PANEL_PASSWORD = os.getenv("PANEL_PASSWORD", "")
SESSION_SECRET = os.getenv("SESSION_SECRET", "")

if not PANEL_PASSWORD:
    raise RuntimeError("PANEL_PASSWORD is not set")

if not SESSION_SECRET:
    raise RuntimeError("SESSION_SECRET is not set")


# =========================
# راه‌اندازی
# =========================

@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()

    async with Session() as s:
        async with s.begin():
            vault = await s.get(GemVault, 1)

            if vault is None:
                s.add(GemVault(id=1, balance=100000))
                await s.flush()

                s.add(GemLedger(
                    telegram_id=None,
                    amount=100000,
                    transaction_type="initial",
                    balance_after=100000,
                    description="موجودی اولیه خزانه جم",
                ))

    yield


app = FastAPI(title="No-vix Admin Panel", lifespan=lifespan)

app.add_middleware(
    SessionMiddleware,
    secret_key=SESSION_SECRET,
    same_site="lax",
    https_only=True,
)


# =========================
# ابزارهای عمومی
# =========================

def safe(value):
    return "" if value is None else escape(str(value))


def money(value):
    try:
        return f"{int(value):,}"
    except (ValueError, TypeError):
        return "0"


def redirect(path="/"):
    return RedirectResponse(path, status_code=303)


def is_logged_in(request: Request):
    return bool(request.session.get("logged_in"))


def login_required(request: Request):
    if not is_logged_in(request):
        return redirect("/login")
    return None


def price_display(product):
    if product.product_type == "vpn":
        return f"💎 {money(product.price_gem)}"
    return f"{money(product.price_toman)} تومان"


def status_badge(status):
    status = str(status or "").lower()

    labels = {
        "pending": "در انتظار",
        "pending_delivery": "در انتظار تحویل",
        "awaiting_service": "در انتظار سرویس",
        "approved": "تأیید شده",
        "rejected": "رد شده",
        "completed": "تکمیل شده",
        "cancelled": "لغو شده",
    }

    css = status if status in (
        "pending",
        "approved",
        "rejected",
        "completed",
        "cancelled",
    ) else ""

    return (
        f'<span class="badge {css}">'
        f'{labels.get(status, safe(status))}'
        f'</span>'
    )


# =========================
# دریافت امن فیش از تلگرام
# =========================

async def get_telegram_receipt(file_id: str):
    token = os.getenv("TELEGRAM_BOT_TOKEN")

    if not token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is not configured")

    if not file_id:
        raise ValueError("Receipt file ID is empty")

    def download():
        api_url = (
            f"https://api.telegram.org/bot{token}/getFile"
        )

        payload = json.dumps({
            "file_id": file_id
        }).encode("utf-8")

        api_request = urllib.request.Request(
            api_url,
            data=payload,
            headers={
                "Content-Type": "application/json",
                "User-Agent": "No-vix-Admin/1.0",
            },
            method="POST",
        )

        with urllib.request.urlopen(
            api_request,
            timeout=20,
        ) as response:
            result = json.loads(response.read().decode("utf-8"))

        if not result.get("ok"):
            raise RuntimeError("Telegram getFile failed")

        file_path = result.get("result", {}).get("file_path")

        if not file_path:
            raise RuntimeError("Telegram did not return file path")

        # مسیر فایل از پاسخ رسمی تلگرام دریافت می‌شود.
        encoded_path = urllib.parse.quote(file_path, safe="/")

        download_url = (
            f"https://api.telegram.org/file/bot{token}/{encoded_path}"
        )

        file_request = urllib.request.Request(
            download_url,
            headers={"User-Agent": "No-vix-Admin/1.0"},
        )

        with urllib.request.urlopen(
            file_request,
            timeout=30,
        ) as response:
            content = response.read(20 * 1024 * 1024 + 1)
            content_type = response.headers.get(
                "Content-Type",
                "application/octet-stream",
            ).split(";")[0].strip().lower()

        if len(content) > 20 * 1024 * 1024:
            raise RuntimeError("Receipt file is too large")

        # بعضی فایل‌های PDF ممکن است با octet-stream برگردند.
        if content_type == "application/octet-stream":
            guessed_type = None

            import mimetypes
            guessed_type, _ = mimetypes.guess_type(file_path)

            if guessed_type:
                content_type = guessed_type

        if not (
            content_type.startswith("image/")
            or content_type == "application/pdf"
        ):
            raise RuntimeError("Unsupported receipt file type")

        return content, content_type

    return await asyncio.to_thread(download)

async def receipt_response(file_id: str):
    try:
        content, content_type = await get_telegram_receipt(file_id)

        return Response(
            content=content,
            media_type=content_type,
            headers={
                "Content-Disposition": "inline",
                "Cache-Control": "no-store, private",
                "X-Content-Type-Options": "nosniff",
            },
        )

    except Exception as exc:
        token = os.getenv("TELEGRAM_BOT_TOKEN", "")

        # ثبت خطا بدون افشای توکن
        error_message = str(exc).replace(token, "[REDACTED]") if token else str(exc)

        print(
            f"[RECEIPT ERROR] "
            f"{type(exc).__name__}: {error_message}",
            flush=True,
        )

        return HTMLResponse(
            """
            <html lang="fa" dir="rtl">
            <meta charset="UTF-8">
            <body style="font-family:sans-serif;background:#090b16;color:white;padding:30px">
                <h3>دریافت فیش ناموفق بود.</h3>
                <p>لطفاً لاگ پنل را بررسی کنید.</p>
            </body>
            </html>
            """,
            status_code=502,
        )
@app.get("/receipts/order/{order_id}")
async def view_order_receipt(request: Request, order_id: int):
    check = login_required(request)
    if check:
        return check

    async with Session() as s:
        order = await s.get(Order, order_id)

        if order is None or not order.receipt_file_id:
            return HTMLResponse(
                "برای این سفارش فیشی ثبت نشده است.",
                status_code=404,
            )

        file_id = order.receipt_file_id

    return await receipt_response(file_id)


@app.get("/receipts/topup/{topup_id}")
async def view_topup_receipt(request: Request, topup_id: int):
    check = login_required(request)
    if check:
        return check

    async with Session() as s:
        topup = await s.get(GemTopup, topup_id)

        if topup is None or not topup.receipt_file_id:
            return HTMLResponse(
                "برای این درخواست شارژ فیشی ثبت نشده است.",
                status_code=404,
            )

        file_id = topup.receipt_file_id

    return await receipt_response(file_id)


# =========================
# قالب اصلی پنل
# =========================

def page_layout(content, active="dashboard", title="پنل مدیریت"):
    nav_items = [
        ("/", "dashboard", "داشبورد", "🏠"),
        ("/products", "products", "محصولات", "📦"),
        ("/vault", "vault", "خزانه جم", "💎"),
        ("/topups", "topups", "شارژهای جم", "💰"),
        ("/orders", "orders", "سفارش‌ها", "🧾"),
        ("/users", "users", "کاربران", "👥"),
    ]

    nav = ""

    for url, key, label, icon in nav_items:
        selected = "active" if active == key else ""

        nav += f"""
        <a class="nav-link {selected}" href="{url}">
            <span>{icon}</span><span>{label}</span>
        </a>
        """

    return HTMLResponse(f"""
<!DOCTYPE html>
<html lang="fa" dir="rtl">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{safe(title)} | No-vix</title>

<style>
@import url('https://fonts.googleapis.com/css2?family=Vazirmatn:wght@300;400;500;600;700;800&display=swap');

:root {{
    --bg:#090b16;
    --panel:#111426;
    --border:rgba(255,255,255,.08);
    --text:#f5f5ff;
    --muted:#9ba1bd;
    --purple:#8b5cf6;
    --pink:#ec4899;
}}

* {{box-sizing:border-box}}

body {{
    margin:0;
    background:
      radial-gradient(circle at 15% 10%,rgba(139,92,246,.13),transparent 30%),
      radial-gradient(circle at 90% 80%,rgba(236,72,153,.08),transparent 30%),
      var(--bg);
    color:var(--text);
    font-family:'Vazirmatn',sans-serif;
}}

a {{color:inherit;text-decoration:none}}
button,input,select,textarea {{font-family:inherit}}

.app {{display:flex;min-height:100vh}}

.sidebar {{
    width:250px;
    background:rgba(17,20,38,.94);
    border-left:1px solid var(--border);
    padding:24px 16px;
    position:fixed;
    right:0;top:0;bottom:0;
    z-index:20;
}}

.brand {{
    display:flex;align-items:center;gap:12px;
    padding:8px 10px 28px;
    font-size:21px;font-weight:800;
}}

.brand-icon {{
    width:42px;height:42px;border-radius:14px;
    display:grid;place-items:center;
    background:linear-gradient(135deg,var(--purple),var(--pink));
}}

.nav-title {{color:var(--muted);font-size:11px;padding:10px 12px}}

.nav-link {{
    display:flex;gap:12px;align-items:center;
    padding:13px 14px;margin:5px 0;
    border-radius:12px;color:var(--muted);
}}

.nav-link:hover,.nav-link.active {{
    color:white;
    background:linear-gradient(110deg,rgba(139,92,246,.24),rgba(236,72,153,.12));
    border:1px solid rgba(139,92,246,.18);
}}

.main {{
    width:calc(100% - 250px);
    margin-right:250px;
    padding:30px;
    min-width:0;
}}

.topbar {{
    display:flex;justify-content:space-between;
    align-items:center;gap:15px;margin-bottom:28px;
}}

.topbar h1 {{margin:0;font-size:24px}}
.muted {{color:var(--muted);font-size:13px}}

.panel {{
    background:linear-gradient(145deg,rgba(23,27,49,.95),rgba(17,20,38,.95));
    border:1px solid var(--border);
    border-radius:18px;padding:22px;margin-bottom:20px;
}}

.panel h2 {{font-size:17px;margin:0 0 18px}}

.stats {{
    display:grid;
    grid-template-columns:repeat(4,minmax(0,1fr));
    gap:16px;margin-bottom:22px;
}}

.stat {{
    background:linear-gradient(145deg,#191d35,#111426);
    border:1px solid var(--border);
    border-radius:18px;padding:20px;
}}

.stat-icon {{font-size:24px;margin-bottom:12px}}
.stat-value {{font-size:25px;font-weight:800;margin:5px 0}}
.stat-label {{color:var(--muted);font-size:13px}}

.table-wrap {{overflow-x:auto}}

table {{width:100%;border-collapse:collapse;min-width:650px}}

th,td {{
    padding:14px 12px;text-align:right;
    border-bottom:1px solid var(--border);
    font-size:13px;
}}

th {{color:var(--muted);font-weight:500}}
td {{color:#e8e9f5}}
tr:last-child td {{border-bottom:0}}

.btn {{
    border:0;border-radius:10px;padding:10px 15px;
    color:white;background:linear-gradient(120deg,var(--purple),var(--pink));
    cursor:pointer;font-size:13px;font-weight:600;
    display:inline-flex;align-items:center;justify-content:center;gap:6px;
}}

.btn:hover {{filter:brightness(1.12)}}
.btn.small {{padding:7px 10px;font-size:12px}}
.btn.green {{background:#15803d}}
.btn.red {{background:#b91c1c}}
.btn.gray {{background:#343951}}
.btn.yellow {{background:#a16207}}

.actions {{display:flex;gap:7px;flex-wrap:wrap}}

input,select,textarea {{
    width:100%;background:#0c1020;
    border:1px solid rgba(255,255,255,.12);
    border-radius:11px;padding:12px 14px;
    color:white;outline:none;margin:7px 0 15px;
}}

input:focus,select:focus,textarea:focus {{
    border-color:var(--purple);
}}

label {{color:#c5c8dc;font-size:13px}}

.form-grid {{
    display:grid;grid-template-columns:repeat(2,minmax(0,1fr));
    gap:14px;
}}

.form-actions {{display:flex;gap:10px;flex-wrap:wrap}}

.badge {{
    display:inline-block;border-radius:20px;
    padding:5px 10px;font-size:11px;background:#343951;
}}

.badge.pending {{color:#fbbf24;background:rgba(245,158,11,.12)}}
.badge.approved,.badge.completed {{color:#4ade80;background:rgba(34,197,94,.12)}}
.badge.rejected,.badge.cancelled {{color:#f87171;background:rgba(239,68,68,.12)}}

.empty {{text-align:center;padding:35px;color:var(--muted)}}
.search {{display:flex;gap:10px;align-items:center}}
.search input {{margin:0}}

.mobile-menu {{display:none}}

.mobile-nav {{
    display:none;background:#171b31;
    border:1px solid var(--border);
    border-radius:14px;padding:10px;margin-bottom:15px;
}}

.mobile-nav.open {{display:block}}
.mobile-nav a {{display:block;padding:10px;color:var(--muted)}}

.receipt-frame {{
    width:100%;
    height:650px;
    border:1px solid var(--border);
    border-radius:14px;
    background:#fff;
}}

.receipt-box {{
    padding:15px;
    border:1px solid var(--border);
    border-radius:14px;
    margin-top:15px;
}}

@media(max-width:1000px) {{
    .stats {{grid-template-columns:repeat(2,minmax(0,1fr))}}
}}

@media(max-width:700px) {{
    .sidebar {{display:none}}
    .main {{width:100%;margin:0;padding:18px 13px}}
    .stats {{grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}}
    .stat {{padding:14px}}
    .stat-value {{font-size:20px}}
    .panel {{padding:15px}}
    .form-grid {{grid-template-columns:1fr;gap:0}}
    .topbar h1 {{font-size:19px}}
    .mobile-menu {{display:inline-flex}}
    .receipt-frame {{height:450px}}
}}
</style>
</head>

<body>
<div class="app">

<aside class="sidebar">
    <div class="brand">
        <div class="brand-icon">N</div>
        <span>No-vix</span>
    </div>

    <div class="nav-title">مدیریت فروشگاه</div>
    {nav}

    <div style="position:absolute;bottom:22px;right:16px;left:16px">
        <a class="nav-link" href="/logout">🚪 خروج از پنل</a>
        <div class="muted" style="padding:10px">No-vix Admin Panel</div>
    </div>
</aside>

<main class="main">
    <div class="topbar">
        <div>
            <h1>{safe(title)}</h1>
            <div class="muted">مدیریت فروشگاه نوویکس</div>
        </div>

        <button class="btn mobile-menu"
          onclick="document.getElementById('mobileNav').classList.toggle('open')">
          ☰ منو
        </button>
    </div>

    <div class="mobile-nav" id="mobileNav">
        {nav}
        <a href="/logout">🚪 خروج</a>
    </div>

    {content}
</main>
</div>
</body>
</html>
""")


# =========================
# ورود و خروج
# =========================

def login_html(error=""):
    error_html = ""

    if error:
        error_html = f"""
        <div style="color:#f87171;background:#3b1725;padding:12px;border-radius:10px;margin-bottom:15px">
            {safe(error)}
        </div>
        """

    return HTMLResponse(f"""
<!DOCTYPE html>
<html lang="fa" dir="rtl">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ورود به پنل No-vix</title>
<style>
@import url('https://fonts.googleapis.com/css2?family=Vazirmatn:wght@400;600;800&display=swap');
*{{box-sizing:border-box}}
body{{
    margin:0;min-height:100vh;display:grid;place-items:center;
    background:radial-gradient(circle at 20% 20%,#302052,transparent 35%),#090b16;
    font-family:Vazirmatn,sans-serif;color:white;padding:20px;
}}
.card{{
    width:100%;max-width:410px;background:#171b31;
    border:1px solid #ffffff18;padding:30px;border-radius:22px;
}}
h1{{font-size:23px;margin-top:0}}
p{{color:#9ba1bd;font-size:13px}}
label{{font-size:13px;color:#c5c8dc}}
input{{
    width:100%;background:#0c1020;border:1px solid #ffffff20;
    border-radius:11px;padding:13px;margin:8px 0 18px;
    color:white;font-family:inherit;
}}
button{{
    width:100%;padding:13px;border:0;border-radius:11px;
    background:linear-gradient(120deg,#8b5cf6,#ec4899);
    color:white;font-family:inherit;font-weight:bold;cursor:pointer;
}}
.logo{{
    width:55px;height:55px;border-radius:17px;display:grid;
    place-items:center;background:linear-gradient(120deg,#8b5cf6,#ec4899);
    font-size:25px;font-weight:800;margin-bottom:20px;
}}
</style>
</head>
<body>
<div class="card">
    <div class="logo">N</div>
    <h1>ورود به پنل نوویکس</h1>
    <p>برای ورود، اطلاعات مدیر را وارد کنید.</p>
    {error_html}

    <form method="post" action="/login">
        <label>نام کاربری</label>
        <input name="username" required autocomplete="username">

        <label>رمز عبور</label>
        <input name="password" type="password" required autocomplete="current-password">

        <button type="submit">ورود به پنل</button>
    </form>
</div>
</body>
</html>
""")


@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    if is_logged_in(request):
        return redirect("/")
    return login_html()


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

    return login_html("نام کاربری یا رمز عبور اشتباه است.")


@app.get("/logout")
async def logout(request: Request):
    request.session.clear()
    return redirect("/login")


# =========================
# داشبورد
# =========================

@app.get("/", response_class=HTMLResponse)
async def dashboard(request: Request):
    check = login_required(request)
    if check:
        return check

    async with Session() as s:
        users_count = await s.scalar(
            select(func.count()).select_from(User)
        )

        pending_topups = await s.scalar(
            select(func.count()).select_from(GemTopup)
            .where(GemTopup.status == "pending")
        )

        pending_orders = await s.scalar(
            select(func.count()).select_from(Order)
            .where(Order.status.in_([
                "pending",
                "pending_delivery",
                "awaiting_service",
            ]))
        )

        active_products = await s.scalar(
            select(func.count()).select_from(Product)
            .where(Product.is_active.is_(True))
        )

        vault = await s.get(GemVault, 1)
        vault_balance = vault.balance if vault else 0

        recent_orders = (
            await s.execute(
                select(Order).order_by(desc(Order.created_at)).limit(8)
            )
        ).scalars().all()

    rows = ""

    for order in recent_orders:
        amount = (
            f"💎 {money(order.amount_gem)}"
            if order.product_type == "vpn"
            else f"{money(order.amount_toman)} تومان"
        )

        rows += f"""
        <tr>
            <td>#{order.id}</td>
            <td>{safe(order.telegram_id)}</td>
            <td>{safe(order.product_type)}</td>
            <td>{amount}</td>
            <td>{status_badge(order.status)}</td>
        </tr>
        """

    if not rows:
        rows = '<tr><td colspan="5" class="empty">هنوز سفارشی ثبت نشده است.</td></tr>'

    content = f"""
    <div class="stats">
        <div class="stat">
            <div class="stat-icon">👥</div>
            <div class="stat-value">{money(users_count or 0)}</div>
            <div class="stat-label">کل کاربران</div>
        </div>

        <div class="stat">
            <div class="stat-icon">💰</div>
            <div class="stat-value">{money(pending_topups or 0)}</div>
            <div class="stat-label">شارژهای در انتظار</div>
        </div>

        <div class="stat">
            <div class="stat-icon">🧾</div>
            <div class="stat-value">{money(pending_orders or 0)}</div>
            <div class="stat-label">سفارش‌های در انتظار</div>
        </div>

        <div class="stat">
            <div class="stat-icon">💎</div>
            <div class="stat-value">{money(vault_balance)}</div>
            <div class="stat-label">موجودی خزانه جم</div>
        </div>
    </div>

    <div class="panel">
        <h2>وضعیت فروشگاه</h2>

        <div class="stats">
            <div class="stat">
                <div class="stat-icon">📦</div>
                <div class="stat-value">{money(active_products or 0)}</div>
                <div class="stat-label">محصول فعال</div>
            </div>

            <div class="stat">
                <div class="stat-icon">⚙️</div>
                <div class="stat-value">فعال</div>
                <div class="stat-label">وضعیت پنل</div>
            </div>
        </div>
    </div>

    <div class="panel">
        <h2>آخرین سفارش‌ها</h2>

        <div class="table-wrap">
        <table>
            <thead>
                <tr>
                    <th>شماره</th>
                    <th>شناسه تلگرام</th>
                    <th>نوع محصول</th>
                    <th>مبلغ</th>
                    <th>وضعیت</th>
                </tr>
            </thead>
            <tbody>{rows}</tbody>
        </table>
        </div>
    </div>
    """

    return page_layout(content, "dashboard", "داشبورد")


# =========================
# محصولات
# =========================

@app.get("/products", response_class=HTMLResponse)
async def products_page(request: Request):
    check = login_required(request)
    if check:
        return check

    async with Session() as s:
        products = (
            await s.execute(select(Product).order_by(desc(Product.id)))
        ).scalars().all()

    rows = ""

    for p in products:
        active_text = "فعال" if p.is_active else "غیرفعال"
        toggle_text = "غیرفعال کردن" if p.is_active else "فعال کردن"

        rows += f"""
        <tr>
            <td>#{p.id}</td>
            <td>{safe(p.name)}</td>
            <td>{safe(p.product_type)}</td>
            <td>{price_display(p)}</td>
            <td>{money(p.price_toman)} تومان</td>
            <td>{active_text}</td>
            <td>
                <div class="actions">
                    <a class="btn small" href="/products/{p.id}/edit">✏️ ویرایش</a>

                    <form method="post" action="/products/{p.id}/toggle">
                        <button class="btn small yellow" type="submit">{toggle_text}</button>
                    </form>

                    <form method="post" action="/products/{p.id}/delete"
                      onsubmit="return confirm('محصول حذف شود؟')">
                        <button class="btn small red" type="submit">حذف</button>
                    </form>
                </div>
            </td>
        </tr>
        """

    if not rows:
        rows = '<tr><td colspan="7" class="empty">هنوز محصولی ثبت نشده است.</td></tr>'

    content = """
    <div class="panel">
        <h2>افزودن محصول جدید</h2>

        <p class="muted">
            برای VPN هر دو قیمت تومان و جم را وارد کن؛ مشتری فقط قیمت جم را می‌بیند و با جم پرداخت می‌کند.
            تلگرام پرمیوم با پرداخت تومانی و ارسال رسید ثبت می‌شود.
        </p>

        <form method="post" action="/products/add">
            <div class="form-grid">
                <div>
                    <label>نام محصول</label>
                    <input name="name" required placeholder="مثلاً VPN یک ماهه">
                </div>

                <div>
                    <label>نوع محصول</label>
                    <select name="product_type" required>
                        <option value="vpn">VPN</option>
                        <option value="premium">Telegram Premium</option>
                    </select>
                </div>

                <div>
                    <label>قیمت به جم (برای VPN)</label>
                    <input name="price_gem" type="number" min="0" value="0">
                    <small class="muted">مثلاً 7؛ در فروشگاه با 💎 نمایش داده می‌شود.</small>
                </div>

                <div>
                    <label>قیمت به تومان</label>
                    <input name="price_toman" type="number" min="0" value="0">
                    <small class="muted">برای VPN قیمت مرجع و برای پرمیوم مبلغ پرداخت است.</small>
                </div>
            </div>

            <label>توضیحات محصول</label>
            <textarea name="description" rows="3" placeholder="توضیحات محصول..."></textarea>

            <button class="btn" type="submit">➕ افزودن محصول</button>
        </form>
    </div>

    <div class="panel">
        <h2>لیست محصولات</h2>

        <div class="table-wrap">
        <table>
            <thead>
                <tr>
                    <th>شناسه</th>
                    <th>نام</th>
                    <th>نوع</th>
                    <th>قیمت فروش</th>
                    <th>قیمت تومان</th>
                    <th>وضعیت</th>
                    <th>عملیات</th>
                </tr>
            </thead>
            <tbody>""" + rows + """</tbody>
        </table>
        </div>
    </div>
    """

    return page_layout(content, "products", "مدیریت محصولات")


def valid_product_prices(product_type, price_gem, price_toman):
    if product_type == "vpn":
        return price_gem > 0 and price_toman >= 0

    if product_type == "premium":
        return price_toman > 0 and price_gem == 0

    return False


@app.post("/products/add")
async def add_product(
    request: Request,
    name: str = Form(...),
    product_type: str = Form(...),
    price_gem: int = Form(0),
    price_toman: int = Form(0),
    description: str = Form(""),
):
    check = login_required(request)
    if check:
        return check

    name = name.strip()

    if not name or price_gem < 0 or price_toman < 0:
        return redirect("/products")

    if not valid_product_prices(product_type, price_gem, price_toman):
        return redirect("/products")

    async with Session() as s:
        async with s.begin():
            s.add(Product(
                name=name,
                product_type=product_type,
                description=description.strip(),
                price_gem=price_gem,
                price_toman=price_toman,
                is_active=True,
            ))

    return redirect("/products")


@app.get("/products/{product_id}/edit", response_class=HTMLResponse)
async def edit_product_page(request: Request, product_id: int):
    check = login_required(request)
    if check:
        return check

    async with Session() as s:
        product = await s.get(Product, product_id)

    if not product:
        return redirect("/products")

    content = f"""
    <div class="panel">
        <h2>ویرایش محصول #{product.id}</h2>

        <form method="post" action="/products/{product.id}/edit">
            <label>نام محصول</label>
            <input name="name" value="{safe(product.name)}" required>

            <label>نوع محصول</label>
            <select name="product_type">
                <option value="vpn" {"selected" if product.product_type == "vpn" else ""}>VPN</option>
                <option value="premium" {"selected" if product.product_type == "premium" else ""}>Telegram Premium</option>
            </select>

            <div class="form-grid">
                <div>
                    <label>قیمت جم (برای VPN)</label>
                    <input name="price_gem" type="number" min="0" value="{product.price_gem}">
                </div>

                <div>
                    <label>قیمت تومان</label>
                    <input name="price_toman" type="number" min="0" value="{product.price_toman}">
                </div>
            </div>

            <label>توضیحات</label>
            <textarea name="description" rows="4">{safe(product.description)}</textarea>

            <div class="form-actions">
                <button class="btn" type="submit">💾 ذخیره تغییرات</button>
                <a class="btn gray" href="/products">بازگشت</a>
            </div>
        </form>
    </div>
    """

    return page_layout(content, "products", "ویرایش محصول")


@app.post("/products/{product_id}/edit")
async def edit_product(
    request: Request,
    product_id: int,
    name: str = Form(...),
    product_type: str = Form(...),
    price_gem: int = Form(0),
    price_toman: int = Form(0),
    description: str = Form(""),
):
    check = login_required(request)
    if check:
        return check

    name = name.strip()

    if not name or price_gem < 0 or price_toman < 0:
        return redirect("/products")

    if not valid_product_prices(product_type, price_gem, price_toman):
        return redirect("/products")

    async with Session() as s:
        async with s.begin():
            product = await s.get(Product, product_id)

            if product:
                product.name = name
                product.product_type = product_type
                product.price_gem = price_gem
                product.price_toman = price_toman
                product.description = description.strip()

    return redirect("/products")


@app.post("/products/{product_id}/toggle")
async def toggle_product(request: Request, product_id: int):
    check = login_required(request)
    if check:
        return check

    async with Session() as s:
        async with s.begin():
            product = await s.get(Product, product_id)

            if product:
                product.is_active = not product.is_active

    return redirect("/products")


@app.post("/products/{product_id}/delete")
async def delete_product(request: Request, product_id: int):
    check = login_required(request)
    if check:
        return check

    async with Session() as s:
        async with s.begin():
            product = await s.get(Product, product_id)

            if product:
                existing_order = await s.scalar(
                    select(Order.id)
                    .where(Order.product_id == product_id)
                    .limit(1)
                )

                if existing_order:
                    product.is_active = False
                else:
                    await s.delete(product)

    return redirect("/products")


# =========================
# خزانه جم
# =========================

@app.get("/vault", response_class=HTMLResponse)
async def vault_page(request: Request):
    check = login_required(request)
    if check:
        return check

    async with Session() as s:
        vault = await s.get(GemVault, 1)

        ledger_rows = (
            await s.execute(
                select(GemLedger)
                .order_by(desc(GemLedger.created_at))
                .limit(50)
            )
        ).scalars().all()

    balance = vault.balance if vault else 0
    rows = ""

    for item in ledger_rows:
        amount_text = f"{'+' if item.amount > 0 else ''}{money(item.amount)}"

        rows += f"""
        <tr>
            <td>#{item.id}</td>
            <td>{safe(item.transaction_type)}</td>
            <td>{amount_text} جم</td>
            <td>{money(item.balance_after)} جم</td>
            <td>{safe(item.description)}</td>
            <td>{safe(item.created_at)}</td>
        </tr>
        """

    if not rows:
        rows = '<tr><td colspan="6" class="empty">هنوز تراکنشی ثبت نشده است.</td></tr>'

    content = f"""
    <div class="stats">
        <div class="stat">
            <div class="stat-icon">💎</div>
            <div class="stat-value">{money(balance)}</div>
            <div class="stat-label">موجودی فعلی خزانه جم</div>
        </div>
    </div>

    <div class="panel">
        <h2>افزودن موجودی به خزانه</h2>
        <p class="muted">برای ثبت موجودی اولیه یا افزایش دستی خزانه.</p>

        <form method="post" action="/vault/add">
            <label>مقدار جم</label>
            <input name="amount" type="number" min="1" required>

            <label>توضیحات</label>
            <input name="description" placeholder="توضیح تراکنش">

            <button class="btn" type="submit">➕ افزایش موجودی خزانه</button>
        </form>
    </div>

    <div class="panel">
        <h2>تاریخچه تراکنش‌های خزانه</h2>

        <div class="table-wrap">
        <table>
            <thead>
                <tr>
                    <th>شناسه</th>
                    <th>نوع تراکنش</th>
                    <th>مقدار</th>
                    <th>موجودی پس از تراکنش</th>
                    <th>توضیحات</th>
                    <th>تاریخ</th>
                </tr>
            </thead>
            <tbody>{rows}</tbody>
        </table>
        </div>
    </div>
    """

    return page_layout(content, "vault", "خزانه جم")


@app.post("/vault/add")
async def add_vault_balance(
    request: Request,
    amount: int = Form(...),
    description: str = Form(""),
):
    check = login_required(request)
    if check:
        return check

    if amount <= 0:
        return redirect("/vault")

    async with Session() as s:
        async with s.begin():
            vault = await s.get(GemVault, 1, with_for_update=True)

            if vault is None:
                vault = GemVault(id=1, balance=0)
                s.add(vault)
                await s.flush()

            vault.balance += amount

            s.add(GemLedger(
                telegram_id=None,
                amount=amount,
                transaction_type="admin_add",
                balance_after=vault.balance,
                description=description.strip() or "افزایش دستی خزانه",
            ))

    return redirect("/vault")


# =========================
# شارژهای جم
# =========================

@app.get("/topups", response_class=HTMLResponse)
async def topups_page(request: Request):
    check = login_required(request)
    if check:
        return check

    async with Session() as s:
        topups = (
            await s.execute(
                select(GemTopup)
                .order_by(desc(GemTopup.created_at))
                .limit(200)
            )
        ).scalars().all()

    rows = ""

    for t in topups:
        actions = ""

        if t.status == "pending":
            actions = f"""
            <div class="actions">
                <form method="post" action="/topups/{t.id}/approve"
                  onsubmit="return confirm('شارژ تأیید شود؟')">
                    <button class="btn small green" type="submit">تأیید</button>
                </form>

                <form method="post" action="/topups/{t.id}/reject"
                  onsubmit="return confirm('این شارژ رد شود؟')">
                    <button class="btn small red" type="submit">رد</button>
                </form>
            </div>
            """

        if t.receipt_file_id:
            receipt = (
                f'<a class="btn small" href="/receipts/topup/{t.id}" '
                f'target="_blank" rel="noopener">مشاهده فیش</a>'
            )
        else:
            receipt = '<span class="muted">ثبت نشده</span>'

        rows += f"""
        <tr>
            <td>#{t.id}</td>
            <td>{safe(t.telegram_id)}</td>
            <td>💎 {money(t.amount_gem)}</td>
            <td>{money(t.amount_toman)} تومان</td>
            <td>{receipt}</td>
            <td>{status_badge(t.status)}</td>
            <td>{actions}</td>
        </tr>
        """

    if not rows:
        rows = '<tr><td colspan="7" class="empty">شارژی ثبت نشده است.</td></tr>'

    content = f"""
    <div class="panel">
        <h2>درخواست‌های شارژ جم</h2>

        <p class="muted">
            با تأیید شارژ، موجودی خزانه کم و موجودی کیف پول کاربر زیاد می‌شود.
            برای بررسی رسید روی «مشاهده فیش» کلیک کن.
        </p>

        <div class="table-wrap">
        <table>
            <thead>
                <tr>
                    <th>شناسه</th>
                    <th>شناسه تلگرام</th>
                    <th>مقدار جم</th>
                    <th>مبلغ پرداختی</th>
                    <th>رسید</th>
                    <th>وضعیت</th>
                    <th>عملیات</th>
                </tr>
            </thead>
            <tbody>{rows}</tbody>
        </table>
        </div>
    </div>
    """

    return page_layout(content, "topups", "مدیریت شارژهای جم")


@app.post("/topups/{topup_id}/approve")
async def approve_topup(request: Request, topup_id: int):
    check = login_required(request)
    if check:
        return check

    async with Session() as s:
        async with s.begin():
            topup = await s.get(
                GemTopup,
                topup_id,
                with_for_update=True,
            )

            if (
                topup is None
                or topup.status != "pending"
                or topup.amount_gem <= 0
            ):
                return redirect("/topups")

            vault = await s.get(
                GemVault,
                1,
                with_for_update=True,
            )

            if vault is None or vault.balance < topup.amount_gem:
                return redirect("/topups")

            user_result = await s.execute(
                select(User)
                .where(User.telegram_id == topup.telegram_id)
                .with_for_update()
            )

            user = user_result.scalar_one_or_none()

            if user is None:
                return redirect("/topups")

            vault.balance -= topup.amount_gem
            user.gem_balance += topup.amount_gem
            topup.status = "approved"

            s.add(GemLedger(
                telegram_id=None,
                amount=-topup.amount_gem,
                transaction_type="topup_approved",
                balance_after=vault.balance,
                description=f"شارژ کیف پول کاربر {topup.telegram_id}",
                reference_id=topup.id,
            ))

            s.add(GemLedger(
                telegram_id=topup.telegram_id,
                amount=topup.amount_gem,
                transaction_type="topup_credit",
                balance_after=user.gem_balance,
                description=f"شارژ کیف پول؛ درخواست #{topup.id}",
                reference_id=topup.id,
            ))

    return redirect("/topups")


@app.post("/topups/{topup_id}/reject")
async def reject_topup(request: Request, topup_id: int):
    check = login_required(request)
    if check:
        return check

    async with Session() as s:
        async with s.begin():
            topup = await s.get(
                GemTopup,
                topup_id,
                with_for_update=True,
            )

            if topup and topup.status == "pending":
                topup.status = "rejected"

    return redirect("/topups")


# =========================
# سفارش‌ها
# =========================

@app.get("/orders", response_class=HTMLResponse)
async def orders_page(request: Request):
    check = login_required(request)
    if check:
        return check

    async with Session() as s:
        orders = (
            await s.execute(
                select(Order)
                .order_by(desc(Order.created_at))
                .limit(200)
            )
        ).scalars().all()

    rows = ""

    for order in orders:
        if order.product_type == "vpn":
            amount = f"💎 {money(order.amount_gem)}"
        else:
            amount = f"{money(order.amount_toman)} تومان"

        rows += f"""
        <tr>
            <td>#{order.id}</td>
            <td>{safe(order.telegram_id)}</td>
            <td>{safe(order.product_type)}</td>
            <td>{amount}</td>
            <td>{status_badge(order.status)}</td>
            <td>
                <a class="btn small" href="/orders/{order.id}">
                    مشاهده و مدیریت
                </a>
            </td>
        </tr>
        """

    if not rows:
        rows = '<tr><td colspan="6" class="empty">سفارشی وجود ندارد.</td></tr>'

    content = f"""
    <div class="panel">
        <h2>لیست سفارش‌ها</h2>

        <div class="table-wrap">
        <table>
            <thead>
                <tr>
                    <th>شماره</th>
                    <th>شناسه تلگرام</th>
                    <th>نوع محصول</th>
                    <th>مبلغ پرداختی</th>
                    <th>وضعیت</th>
                    <th>جزئیات</th>
                </tr>
            </thead>
            <tbody>{rows}</tbody>
        </table>
        </div>
    </div>
    """

    return page_layout(content, "orders", "مدیریت سفارش‌ها")


@app.get("/orders/{order_id}", response_class=HTMLResponse)
async def order_detail(request: Request, order_id: int):
    check = login_required(request)
    if check:
        return check

    async with Session() as s:
        order = await s.get(Order, order_id)

    if not order:
        return redirect("/orders")

    amount_html = (
        f"💎 {money(order.amount_gem)}"
        if order.product_type == "vpn"
        else f"{money(order.amount_toman)} تومان"
    )

    statuses = [
        ("pending", "در انتظار"),
        ("pending_delivery", "در انتظار تحویل VPN"),
        ("awaiting_service", "در انتظار سرویس"),
        ("approved", "تأیید شده"),
        ("completed", "تکمیل شده"),
        ("rejected", "رد شده"),
        ("cancelled", "لغو شده"),
    ]

    options = ""

    for value, label in statuses:
        selected = "selected" if order.status == value else ""
        options += (
            f'<option value="{value}" {selected}>{label}</option>'
        )

    # بخش نمایش فیش سفارش
    if order.receipt_file_id:
        receipt_html = f"""
        <div class="panel">
            <h2>🧾 فیش پرداخت مشتری</h2>

            <p class="muted">
                فیشی که مشتری هنگام ثبت سفارش ارسال کرده است.
            </p>

            <a class="btn" href="/receipts/order/{order.id}"
               target="_blank" rel="noopener">
                باز کردن فیش در صفحه جدید
            </a>

            <div class="receipt-box">
                <iframe
                    class="receipt-frame"
                    src="/receipts/order/{order.id}"
                    title="فیش پرداخت سفارش {order.id}">
                </iframe>
            </div>
        </div>
        """
    else:
        receipt_html = """
        <div class="panel">
            <h2>🧾 فیش پرداخت مشتری</h2>
            <p class="muted">
                برای این سفارش فیشی ثبت نشده است.
            </p>
        </div>
        """

    content = f"""
    <div class="panel">
        <h2>سفارش شماره {order.id}</h2>

        <p>شناسه تلگرام: <b>{safe(order.telegram_id)}</b></p>
        <p>نوع محصول: <b>{safe(order.product_type)}</b></p>
        <p>نام محصول: <b>{safe(order.product_name)}</b></p>
        <p>مبلغ پرداختی: <b>{amount_html}</b></p>
        <p>وضعیت فعلی: {status_badge(order.status)}</p>

        <form method="post" action="/orders/{order.id}/update"
          onsubmit="return confirm('تغییرات سفارش ذخیره شود؟')">

            <label>وضعیت سفارش</label>
            <select name="status">{options}</select>

            <label>توضیحات / اطلاعات تحویل محصول</label>
            <textarea name="description" rows="6">{safe(order.description)}</textarea>

            <div class="form-actions">
                <button class="btn" type="submit">💾 ذخیره سفارش</button>
                <a href="/orders" class="btn gray">بازگشت</a>
            </div>
        </form>

        <p class="muted">
            با رد یا لغو سفارش VPN، جم پرداختی به کیف پول مشتری برمی‌گردد.
            هر سفارش فقط یک بار بازپرداخت می‌شود.
        </p>
    </div>

    {receipt_html}
    """

    return page_layout(content, "orders", f"سفارش #{order.id}")


@app.post("/orders/{order_id}/update")
async def update_order(
    request: Request,
    order_id: int,
    status: str = Form(...),
    description: str = Form(""),
):
    check = login_required(request)
    if check:
        return check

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
        return redirect("/orders")

    async with Session() as s:
        async with s.begin():
            order = await s.get(
                Order,
                order_id,
                with_for_update=True,
            )

            if order is None:
                return redirect("/orders")

            old_status = order.status

            # سفارش نهایی‌شده را نمی‌توان دوباره باز کرد.
            if old_status in ("rejected", "cancelled"):
                if status != old_status:
                    return redirect(f"/orders/{order_id}")

            # سفارش تکمیل‌شده را نمی‌توان رد یا لغو کرد.
            if (
                old_status == "completed"
                and status in ("rejected", "cancelled")
            ):
                return redirect(f"/orders/{order_id}")

            is_first_refund_transition = (
                old_status not in ("rejected", "cancelled")
                and status in ("rejected", "cancelled")
            )

            if (
                is_first_refund_transition
                and order.product_type == "vpn"
                and order.amount_gem > 0
            ):
                # بررسی سابقه بازپرداخت برای جلوگیری از تکرار.
                existing_refund = await s.scalar(
                    select(GemLedger.id)
                    .where(
                        GemLedger.transaction_type == "refund",
                        GemLedger.reference_id == order.id,
                    )
                    .limit(1)
                )

                if existing_refund is None:
                    user_result = await s.execute(
                        select(User)
                        .where(User.telegram_id == order.telegram_id)
                        .with_for_update()
                    )

                    user = user_result.scalar_one_or_none()

                    if user is None:
                        return redirect(f"/orders/{order_id}")

                    user.gem_balance += order.amount_gem

                    s.add(GemLedger(
                        telegram_id=order.telegram_id,
                        amount=order.amount_gem,
                        transaction_type="refund",
                        balance_after=user.gem_balance,
                        description=f"بازگشت جم سفارش VPN شماره {order.id}",
                        reference_id=order.id,
                    ))

            order.status = status
            order.description = description.strip()

    return redirect(f"/orders/{order_id}")


# =========================
# کاربران
# =========================

@app.get("/users", response_class=HTMLResponse)
async def users_page(request: Request, q: str = ""):
    check = login_required(request)
    if check:
        return check

    async with Session() as s:
        query = select(User).order_by(desc(User.id)).limit(200)

        if q.strip():
            if q.strip().isdigit():
                query = (
                    select(User)
                    .where(User.telegram_id == int(q.strip()))
                    .order_by(desc(User.id))
                )
            else:
                query = (
                    select(User)
                    .where(User.username.ilike(f"%{q.strip()}%"))
                    .order_by(desc(User.id))
                    .limit(200)
                )

        users = (await s.execute(query)).scalars().all()

    rows = ""

    for user in users:
        username = f"@{safe(user.username)}" if user.username else "—"

        rows += f"""
        <tr>
            <td>#{user.id}</td>
            <td>{safe(user.telegram_id)}</td>
            <td>{username}</td>
            <td>💎 {money(user.gem_balance)}</td>
        </tr>
        """

    if not rows:
        rows = '<tr><td colspan="4" class="empty">کاربری پیدا نشد.</td></tr>'

    content = f"""
    <div class="panel">
        <h2>جستجوی کاربران</h2>

        <form class="search" method="get" action="/users">
            <input name="q" value="{safe(q)}"
                   placeholder="شناسه تلگرام یا نام کاربری">

            <button class="btn" type="submit">جستجو</button>
            <a class="btn gray" href="/users">پاک کردن</a>
        </form>
    </div>

    <div class="panel">
        <h2>لیست کاربران</h2>

        <div class="table-wrap">
        <table>
            <thead>
                <tr>
                    <th>شناسه داخلی</th>
                    <th>شناسه تلگرام</th>
                    <th>نام کاربری</th>
                    <th>موجودی کیف پول</th>
                </tr>
            </thead>
            <tbody>{rows}</tbody>
        </table>
        </div>
    </div>
    """

    return page_layout(content, "users", "مدیریت کاربران")
