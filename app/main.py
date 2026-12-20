import hmac
import os
import re
import json
import asyncio
import urllib.request
import urllib.error
from urllib.parse import quote
from sqlalchemy import select
from html import escape
from datetime import datetime, date, time, timezone
from zoneinfo import ZoneInfo
from contextlib import asynccontextmanager
from decimal import Decimal, ROUND_CEILING
from time import monotonic

import jdatetime
from cryptography.fernet import Fernet, InvalidToken

from fastapi import FastAPI, Request, Form, HTTPException
from fastapi.responses import (
    HTMLResponse,
    RedirectResponse,
    Response,
)
from starlette.middleware.sessions import SessionMiddleware

from sqlalchemy import select, func, desc

from app.db import Session, init_db
from app.models import AuditLog, User, Order, Product, PricingSettings, Setting


# =========================================================
# تنظیمات
# =========================================================

PANEL_USERNAME = os.getenv("PANEL_USERNAME", "admin")
PANEL_PASSWORD = os.getenv("PANEL_PASSWORD", "")
SESSION_SECRET = os.getenv("SESSION_SECRET", "")

BOT_TOKEN = os.getenv("BOT_TOKEN") or os.getenv("TELEGRAM_BOT_TOKEN")
ENCRYPTION_KEY = os.getenv("ENCRYPTION_KEY")

TEHRAN = ZoneInfo("Asia/Tehran")

if not PANEL_PASSWORD:
    raise RuntimeError("PANEL_PASSWORD تنظیم نشده است.")

if not SESSION_SECRET:
    raise RuntimeError("SESSION_SECRET تنظیم نشده است.")


# =========================================================
# ابزارهای عمومی
# =========================================================

def safe(value):
    if value is None:
        return ""
    return escape(str(value))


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


def persian_datetime(value):
    if value is None:
        return "—"

    try:
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)

        local_value = value.astimezone(TEHRAN)
        jalali_value = jdatetime.datetime.fromgregorian(
            datetime=local_value
        )

        return jalali_value.strftime("%Y/%m/%d - %H:%M")
    except Exception:
        return "—"


def parse_service_date(value: str):
    if not value:
        return None

    parsed = date.fromisoformat(value)

    local_dt = datetime.combine(
        parsed,
        time.min,
    ).replace(tzinfo=TEHRAN)

    return local_dt.astimezone(timezone.utc)


def status_badge(status):
    status = str(status or "").lower()

    labels = {
        "pending": "در انتظار",
        "approved": "تأیید شده",
        "rejected": "رد شده",
        "completed": "تکمیل شده",
        "cancelled": "لغو شده",
    }

    css = status if status in labels else ""

    return (
        f'<span class="badge {css}">'
        f'{labels.get(status, safe(status))}</span>'
    )


# =========================================================
# رمزگذاری کانفیگ
# =========================================================

def get_fernet():
    if not ENCRYPTION_KEY:
        raise RuntimeError(
            "ENCRYPTION_KEY در تنظیمات هاست تنظیم نشده است."
        )

    try:
        return Fernet(ENCRYPTION_KEY.encode())
    except Exception as exc:
        raise RuntimeError(
            "ENCRYPTION_KEY معتبر نیست."
        ) from exc


def encrypt_config(config: str) -> str:
    return get_fernet().encrypt(
        config.encode("utf-8")
    ).decode("utf-8")


def decrypt_config(config: str) -> str:
    return get_fernet().decrypt(
        config.encode("utf-8")
    ).decode("utf-8")


# =========================================================
# ارتباط با Telegram Bot API
# =========================================================

def telegram_api_request_sync(method, payload):
    if not BOT_TOKEN:
        raise RuntimeError(
            "BOT_TOKEN یا TELEGRAM_BOT_TOKEN در هاست تنظیم نشده است."
        )

    url = f"https://api.telegram.org/bot{BOT_TOKEN}/{method}"

    data = json.dumps(payload).encode("utf-8")

    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=25) as response:
            result = json.loads(
                response.read().decode("utf-8")
            )

        if not result.get("ok"):
            raise RuntimeError(
                result.get("description", "خطای ناشناخته تلگرام")
            )

        return result

    except urllib.error.HTTPError as exc:
        try:
            detail = exc.read().decode("utf-8")
        except Exception:
            detail = str(exc)

        raise RuntimeError(
            f"خطای تلگرام: {detail}"
        ) from exc

    except urllib.error.URLError as exc:
        raise RuntimeError(
            f"ارتباط با تلگرام برقرار نشد: {exc}"
        ) from exc


def telegram_send_message_sync(chat_id: int, message: str):
    return telegram_api_request_sync(
        "sendMessage",
        {
            "chat_id": int(chat_id),
            "text": message,
        },
    )


async def telegram_send_message(chat_id: int, message: str):
    return await asyncio.to_thread(
        telegram_send_message_sync,
        chat_id,
        message,
    )


# =========================================================
# دریافت فیش از تلگرام
# =========================================================

def telegram_download_file_sync(file_id: str):
    """
    فایل فیش را با file_id از تلگرام دریافت می‌کند.
    توکن ربات فقط در سمت سرور استفاده می‌شود.
    """

    if not BOT_TOKEN:
        raise RuntimeError(
            "توکن ربات در تنظیمات هاست وجود ندارد."
        )

    result = telegram_api_request_sync(
        "getFile",
        {"file_id": file_id},
    )

    file_path = result.get("result", {}).get("file_path")

    if not file_path:
        raise RuntimeError(
            "تلگرام مسیر فایل فیش را برنگرداند."
        )

    # دریافت فایل از سرور تلگرام
    file_url = (
        f"https://api.telegram.org/file/bot{BOT_TOKEN}/"
        f"{file_path}"
    )

    req = urllib.request.Request(
        file_url,
        headers={"User-Agent": "No-vix-Admin"},
    )

    try:
        with urllib.request.urlopen(req, timeout=40) as response:
            content = response.read()
            content_type = response.headers.get(
                "Content-Type",
                "application/octet-stream",
            )

    except Exception as exc:
        raise RuntimeError(
            f"دانلود فیش از تلگرام ناموفق بود: {exc}"
        ) from exc

    # محدودیت حفاظتی برای جلوگیری از دریافت فایل بسیار بزرگ
    if len(content) > 20 * 1024 * 1024:
        raise RuntimeError(
            "حجم فیش بیشتر از حد مجاز است."
        )

    return content, content_type, file_path


async def telegram_download_file(file_id: str):
    return await asyncio.to_thread(
        telegram_download_file_sync,
        file_id,
    )


# =========================================================
# قالب اصلی پنل (تم بنفش نئونی NO-VIX)
# =========================================================

def page_layout(content, active="dashboard", title="پنل مدیریت"):
    nav_items = [
        ("/", "dashboard", "داشبورد", "🏠"),
        ("/products", "products", "محصولات", "📦"),
        ("/pricing", "pricing", "قیمت‌گذاری خودکار", "💹"),
        ("/settings", "settings", "تنظیمات ربات", "⚙️"),
        ("/orders", "orders", "سفارش‌ها", "🧾"),
        ("/users", "users", "کاربران", "👥"),
    ]

    nav = ""
    for url, key, label, icon in nav_items:
        selected = "active" if active == key else ""
        nav += f"""
        <a class="nav-link {selected}" href="{url}">
            <span class="nav-icon">{icon}</span><span>{label}</span>
        </a>
        """

    return HTMLResponse(f"""
<!DOCTYPE html>
<html lang="fa" dir="rtl">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{safe(title)} | No-Vix</title>
<style>
@import url('https://fonts.googleapis.com/css2?family=Vazirmatn:wght@300;400;500;600;700;800;900&display=swap');

:root {{
    --bg-1:#0a0620;
    --bg-2:#1a0b3d;
    --bg-3:#2d1b69;
    --panel:rgba(30,20,70,.55);
    --panel-solid:#1a1035;
    --border:rgba(139,92,246,.25);
    --border-glow:rgba(168,85,247,.5);
    --text:#f0eaff;
    --muted:#a89cc8;
    --purple:#a855f7;
    --violet:#7c3aed;
    --pink:#ec4899;
    --cyan:#22d3ee;
    --green:#34d399;
    --yellow:#fbbf24;
    --blue:#3b82f6;
    --red:#f87171;
}}

* {{box-sizing:border-box}}

body {{
    margin:0;
    min-height:100vh;
    background:
        radial-gradient(ellipse at 20% 0%, rgba(124,58,237,.35), transparent 50%),
        radial-gradient(ellipse at 80% 100%, rgba(236,72,153,.15), transparent 50%),
        linear-gradient(160deg, #0a0620 0%, #150a35 40%, #1a0b3d 100%);
    color:var(--text);
    font-family:'Vazirmatn',sans-serif;
    overflow-x:hidden;
}}

body::before {{
    content:'';
    position:fixed;
    bottom:0; left:0; right:0;
    height:45vh;
    background:
        linear-gradient(to top, rgba(88,28,135,.6) 0%, transparent 100%),
        url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 1440 400'%3E%3Cpath fill='%231a0b3d' fill-opacity='0.8' d='M0,200 L200,100 L400,180 L600,80 L800,160 L1000,60 L1200,140 L1440,40 L1440,400 L0,400 Z'/%3E%3Cpath fill='%232d1b69' fill-opacity='0.5' d='M0,280 L300,180 L600,260 L900,160 L1200,240 L1440,180 L1440,400 L0,400 Z'/%3E%3C/svg%3E") no-repeat bottom;
    background-size:cover;
    z-index:0;
    pointer-events:none;
}}

a {{color:inherit;text-decoration:none}}
button,input,select,textarea {{font-family:inherit}}

.app {{display:flex;min-height:100vh;position:relative;z-index:1}}

.sidebar {{
    width:260px;
    background:linear-gradient(180deg, rgba(30,20,70,.75), rgba(15,8,40,.85));
    backdrop-filter:blur(20px);
    -webkit-backdrop-filter:blur(20px);
    border-left:1px solid var(--border);
    padding:24px 16px;
    position:fixed;
    right:0;top:0;bottom:0;
    z-index:20;
    box-shadow:-5px 0 40px rgba(124,58,237,.15);
}}

.brand {{
    display:flex;
    align-items:center;
    gap:12px;
    padding:8px 10px 28px;
    font-size:22px;
    font-weight:900;
    letter-spacing:1px;
}}

.brand-icon {{
    width:44px;height:44px;
    border-radius:14px;
    display:grid;place-items:center;
    background:linear-gradient(135deg,var(--purple),var(--pink));
    box-shadow:0 0 25px rgba(168,85,247,.6), inset 0 0 15px rgba(255,255,255,.2);
    font-size:20px;
    font-weight:900;
}}

.nav-title {{
    color:var(--muted);
    font-size:11px;
    padding:10px 12px;
    text-transform:uppercase;
    letter-spacing:1px;
}}

.nav-link {{
    display:flex;gap:12px;align-items:center;
    padding:12px 14px;margin:5px 0;
    border-radius:12px;
    color:var(--muted);
    transition:all .25s;
    font-size:14px;
    font-weight:500;
    position:relative;
}}

.nav-icon {{font-size:18px;width:24px;text-align:center}}

.nav-link:hover {{
    color:white;
    background:rgba(139,92,246,.12);
}}

.nav-link.active {{
    color:white;
    background:linear-gradient(110deg, rgba(168,85,247,.35), rgba(236,72,153,.15));
    border:1px solid rgba(168,85,247,.4);
    box-shadow:0 0 20px rgba(168,85,247,.25), inset 0 0 20px rgba(168,85,247,.1);
}}

.nav-link.active::before {{
    content:'';
    position:absolute;
    right:-1px;top:50%;
    transform:translateY(-50%);
    width:3px;height:60%;
    background:var(--purple);
    border-radius:3px;
    box-shadow:0 0 10px var(--purple);
}}

.main {{
    width:calc(100% - 260px);
    margin-right:260px;
    padding:30px;
    min-width:0;
}}

.topbar {{
    display:flex;justify-content:space-between;
    align-items:center;gap:15px;margin-bottom:28px;
    padding:16px 22px;
    background:var(--panel);
    backdrop-filter:blur(20px);
    -webkit-backdrop-filter:blur(20px);
    border:1px solid var(--border);
    border-radius:18px;
    box-shadow:0 4px 30px rgba(0,0,0,.3);
}}

.topbar h1 {{
    margin:0;font-size:22px;
    background:linear-gradient(135deg, #fff, #c4b5fd);
    -webkit-background-clip:text;
    -webkit-text-fill-color:transparent;
}}

.muted {{color:var(--muted);font-size:13px}}

.panel {{
    background:var(--panel);
    backdrop-filter:blur(20px);
    -webkit-backdrop-filter:blur(20px);
    border:1px solid var(--border);
    border-radius:18px;
    padding:24px;
    margin-bottom:20px;
    box-shadow:0 8px 40px rgba(0,0,0,.3), inset 0 1px 0 rgba(255,255,255,.05);
    position:relative;
    overflow:hidden;
}}

.panel::before {{
    content:'';
    position:absolute;
    top:0;left:0;right:0;
    height:1px;
    background:linear-gradient(90deg, transparent, rgba(168,85,247,.6), transparent);
}}

.panel h2 {{
    font-size:17px;
    margin:0 0 18px;
    display:flex;
    align-items:center;
    gap:8px;
    color:#e9d5ff;
}}

.stats {{
    display:grid;
    grid-template-columns:repeat(4,minmax(0,1fr));
    gap:16px;margin-bottom:22px;
}}

.stat {{
    background:linear-gradient(145deg, rgba(45,27,105,.7), rgba(26,11,61,.8));
    backdrop-filter:blur(15px);
    border:1px solid var(--border);
    border-radius:18px;
    padding:22px;
    position:relative;
    overflow:hidden;
    transition:transform .25s, box-shadow .25s;
}}

.stat:hover {{
    transform:translateY(-3px);
    box-shadow:0 12px 40px rgba(139,92,246,.3);
}}

.stat::after {{
    content:'';
    position:absolute;
    top:-20px;right:-20px;
    width:80px;height:80px;
    border-radius:50%;
    background:radial-gradient(circle, rgba(168,85,247,.25), transparent 70%);
}}

.stat-icon {{
    font-size:26px;
    margin-bottom:12px;
    width:52px;height:52px;
    display:grid;place-items:center;
    border-radius:14px;
    background:rgba(168,85,247,.15);
    border:1px solid rgba(168,85,247,.3);
}}

.stat-value {{
    font-size:28px;
    font-weight:900;
    margin:5px 0;
    background:linear-gradient(135deg, #fff, #c4b5fd);
    -webkit-background-clip:text;
    -webkit-text-fill-color:transparent;
}}

.stat-label {{color:var(--muted);font-size:13px}}

.stat:nth-child(1) .stat-icon {{background:rgba(168,85,247,.15);border-color:rgba(168,85,247,.4)}}
.stat:nth-child(2) .stat-icon {{background:rgba(52,211,153,.15);border-color:rgba(52,211,153,.4)}}
.stat:nth-child(3) .stat-icon {{background:rgba(251,191,36,.15);border-color:rgba(251,191,36,.4)}}
.stat:nth-child(4) .stat-icon {{background:rgba(59,130,246,.15);border-color:rgba(59,130,246,.4)}}

.table-wrap {{overflow-x:auto;border-radius:12px}}

table {{width:100%;border-collapse:collapse;min-width:650px}}
th,td {{
    padding:14px 12px;text-align:right;
    border-bottom:1px solid rgba(139,92,246,.12);
    font-size:13px;
}}
th {{
    color:var(--muted);
    font-weight:500;
    background:rgba(139,92,246,.05);
    font-size:12px;
}}
td {{color:#e8e0ff}}
tr:last-child td {{border-bottom:0}}
tbody tr {{transition:background .2s}}
tbody tr:hover {{background:rgba(139,92,246,.08)}}

.btn {{
    border:0;border-radius:10px;padding:10px 16px;
    color:white;
    background:linear-gradient(120deg, var(--purple), var(--pink));
    cursor:pointer;font-size:13px;font-weight:600;
    display:inline-flex;align-items:center;justify-content:center;gap:6px;
    transition:all .2s;
    box-shadow:0 4px 15px rgba(168,85,247,.3);
}}

.btn:hover {{
    filter:brightness(1.15);
    box-shadow:0 6px 25px rgba(168,85,247,.5);
    transform:translateY(-1px);
}}

.btn.small {{padding:7px 11px;font-size:12px}}
.btn.green {{background:linear-gradient(120deg, #059669, #34d399);box-shadow:0 4px 15px rgba(52,211,153,.3)}}
.btn.red {{background:linear-gradient(120deg, #b91c1c, #f87171);box-shadow:0 4px 15px rgba(248,113,113,.3)}}
.btn.gray {{background:linear-gradient(120deg, #3730a3, #6366f1);box-shadow:0 4px 15px rgba(99,102,241,.3)}}
.btn.yellow {{background:linear-gradient(120deg, #a16207, #fbbf24);box-shadow:0 4px 15px rgba(251,191,36,.3)}}
.btn:disabled {{opacity:.4;cursor:not-allowed;box-shadow:none}}

.actions,.form-actions {{display:flex;gap:7px;flex-wrap:wrap}}

input,select,textarea {{
    width:100%;
    background:rgba(10,6,32,.7);
    border:1px solid rgba(139,92,246,.3);
    border-radius:11px;
    padding:12px 14px;
    color:white;
    outline:none;
    margin:7px 0 15px;
    transition:all .2s;
    font-size:13px;
}}

textarea {{resize:vertical;line-height:1.9}}
input:focus,select:focus,textarea:focus {{
    border-color:var(--purple);
    box-shadow:0 0 0 3px rgba(168,85,247,.2), 0 0 20px rgba(168,85,247,.15);
    background:rgba(10,6,32,.9);
}}

input::placeholder,textarea::placeholder {{color:#6b5f8f}}

label {{color:#c4b5fd;font-size:13px;font-weight:500}}
.form-grid {{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}}

.badge {{
    display:inline-block;
    border-radius:20px;
    padding:5px 12px;
    font-size:11px;
    font-weight:600;
    background:rgba(139,92,246,.15);
    border:1px solid rgba(139,92,246,.3);
}}
.badge.pending {{color:#fbbf24;background:rgba(245,158,11,.12);border-color:rgba(245,158,11,.3)}}
.badge.approved,.badge.completed {{color:#4ade80;background:rgba(34,197,94,.12);border-color:rgba(34,197,94,.3)}}
.badge.rejected,.badge.cancelled {{color:#f87171;background:rgba(239,68,68,.12);border-color:rgba(239,68,68,.3)}}

.empty {{text-align:center;padding:40px;color:var(--muted)}}
.search {{display:flex;gap:10px;align-items:center}}
.search input {{margin:0}}

.notice {{
    padding:14px 16px;
    border-radius:12px;
    margin-bottom:15px;
    background:rgba(34,197,94,.12);
    color:#86efac;
    border:1px solid rgba(34,197,94,.3);
    overflow-wrap:anywhere;
}}
.notice.error {{
    background:rgba(239,68,68,.12);
    color:#fca5a5;
    border-color:rgba(239,68,68,.3);
}}

.code-input {{
    direction:ltr;
    text-align:left;
    font-family:monospace;
    min-height:150px;
}}

.receipt-frame {{
    width:100%;
    height:650px;
    border:1px solid var(--border);
    border-radius:12px;
    background:#fff;
}}

.receipt-image {{
    max-width:100%;
    max-height:700px;
    display:block;
    margin:15px auto;
    border-radius:12px;
}}

.mobile-menu {{display:none}}

.mobile-nav {{
    display:none;
    background:var(--panel);
    backdrop-filter:blur(20px);
    border:1px solid var(--border);
    border-radius:14px;
    padding:10px;
    margin-bottom:15px;
}}
.mobile-nav.open {{display:block}}
.mobile-nav a {{display:block;padding:10px;color:var(--muted);border-radius:8px}}
.mobile-nav a:hover {{background:rgba(139,92,246,.15);color:white}}

::-webkit-scrollbar {{width:8px;height:8px}}
::-webkit-scrollbar-track {{background:rgba(10,6,32,.5)}}
::-webkit-scrollbar-thumb {{background:linear-gradient(var(--purple), var(--violet));border-radius:4px}}
::-webkit-scrollbar-thumb:hover {{background:var(--pink)}}

@media(max-width:1000px) {{
    .stats {{grid-template-columns:repeat(2,minmax(0,1fr))}}
}}

@media(max-width:700px) {{
    .sidebar {{display:none}}
    .main {{width:100%;margin:0;padding:18px 13px}}
    .stats {{grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}}
    .stat {{padding:16px}}
    .stat-value {{font-size:22px}}
    .panel {{padding:16px}}
    .form-grid {{grid-template-columns:1fr;gap:0}}
    .topbar h1 {{font-size:18px}}
    .topbar {{padding:14px 16px}}
    .mobile-menu {{display:inline-flex}}
    .receipt-frame {{height:500px}}
}}
</style>
</head>
<body>
<div class="app">

<aside class="sidebar">
    <div class="brand">
        <div class="brand-icon">N</div>
        <span>NO-VIX</span>
    </div>

    <div class="nav-title">مدیریت فروشگاه</div>
    {nav}

    <div style="position:absolute;bottom:22px;right:16px;left:16px">
        <div style="background:rgba(139,92,246,.1);border:1px solid var(--border);border-radius:14px;padding:12px;margin-bottom:10px;text-align:center">
            <div style="font-size:20px;margin-bottom:4px">✈️</div>
            <div style="font-size:11px;color:var(--muted);direction:ltr">@TheNoVix_bot</div>
            <div style="font-size:10px;color:var(--muted);margin-top:2px">پشتیبانی بات</div>
        </div>
        <a class="nav-link" href="/logout">🚪 خروج از پنل</a>
    </div>
</aside>

<main class="main">
    <div class="topbar">
        <div>
            <h1>{safe(title)}</h1>
            <div class="muted">مدیریت حرفه‌ای فروشگاه ربات</div>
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


# =========================================================
# راه‌اندازی دیتابیس
# =========================================================

def fetch_usd_toman_sync():
    req = urllib.request.Request(
        "https://nerkhara.com/api/v1/latest/usd.json",
        headers={"User-Agent": "No-Vix-Pricing/1.0"},
    )
    with urllib.request.urlopen(req, timeout=15) as response:
        data = json.loads(response.read().decode("utf-8"))
    item = data.get("item") or {}
    price = float(item.get("price") or 0)
    if item.get("unit") != "IRT" or price <= 0 or item.get("stale") is True:
        raise ValueError("نرخ دلار API معتبر یا به‌روز نیست")
    return price, item.get("updated_utc")


async def refresh_dynamic_prices():
    """Fetch one free USD rate every ten minutes; preserve prices on failures."""
    try:
        rate, _source_time = await asyncio.to_thread(fetch_usd_toman_sync)
        async with Session() as session:
            async with session.begin():
                settings = await session.get(PricingSettings, 1)
                if settings is None:
                    settings = PricingSettings(id=1, margin_percent=0)
                    session.add(settings)
                    await session.flush()
                settings.usd_toman = rate
                settings.rate_updated_at = datetime.now(timezone.utc)
                settings.rate_source = "NerkhAra / USD Tehran free market"
                products = (await session.execute(
                    select(Product).where(Product.product_type.in_(("stars", "premium")))
                )).scalars().all()
                margin = max(0.0, float(settings.margin_percent or 0))
                for product in products:
                    supplier = float(product.supplier_price_usd or 0)
                    telegram = float(product.telegram_price_usd or 0)
                    base_usd = max(supplier, telegram)
                    if base_usd > 0:
                        product.price_toman = int(round(base_usd * rate * (1 + margin / 100)))
    except Exception as exc:
        print(f"[pricing] refresh failed; keeping previous prices: {exc}")


async def pricing_refresh_loop():
    while True:
        await refresh_dynamic_prices()
        await asyncio.sleep(600)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    task = asyncio.create_task(pricing_refresh_loop())
    try:
        yield
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


app = FastAPI(
    title="No-vix Admin Panel",
    lifespan=lifespan,
)

app.add_middleware(
    SessionMiddleware,
    secret_key=SESSION_SECRET,
    same_site="lax",
    https_only=True,
)


# =========================================================
# ورود و خروج
# =========================================================

def login_html(error=""):
    error_html = ""

    if error:
        error_html = (
            f'<div class="error">{safe(error)}</div>'
        )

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
body{{margin:0;min-height:100vh;display:grid;place-items:center;
background:radial-gradient(circle at 20% 20%,#302052,transparent 35%),#090b16;
font-family:Vazirmatn,sans-serif;color:white;padding:20px}}
.card{{width:100%;max-width:410px;background:#171b31;border:1px solid #ffffff18;
padding:30px;border-radius:22px;box-shadow:0 20px 70px #0008}}
h1{{font-size:23px;margin-top:0}}p{{color:#9ba1bd;font-size:13px}}
label{{font-size:13px;color:#c5c8dc}}
input{{width:100%;background:#0c1020;border:1px solid #ffffff20;
border-radius:11px;padding:13px;margin:8px 0 18px;color:white;font-family:inherit}}
button{{width:100%;padding:13px;border:0;border-radius:11px;
background:linear-gradient(120deg,#8b5cf6,#ec4899);color:white;
font-family:inherit;font-weight:bold;cursor:pointer}}
.logo{{width:55px;height:55px;border-radius:17px;display:grid;place-items:center;
background:linear-gradient(120deg,#8b5cf6,#ec4899);font-size:25px;font-weight:800;margin-bottom:20px}}
.error{{color:#f87171;background:#3b1725;padding:12px;border-radius:10px;margin-bottom:15px}}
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


LOGIN_MAX_FAILS = 5
LOGIN_WINDOW = 600.0
_login_fails: dict[str, list[float]] = {}


def _client_ip(request: Request) -> str:
    trust = os.getenv("TRUST_PROXY", "0").strip().lower() in ("1", "true", "yes", "on")
    forwarded = request.headers.get("x-forwarded-for", "")
    if trust and forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _recent_fails(ip: str) -> list[float]:
    now = monotonic()
    fails = [t for t in _login_fails.get(ip, []) if now - t < LOGIN_WINDOW]
    if fails:
        _login_fails[ip] = fails
    else:
        _login_fails.pop(ip, None)
    return fails


@app.post("/login")
async def login(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
):
    ip = _client_ip(request)

    if len(_recent_fails(ip)) >= LOGIN_MAX_FAILS:
        return login_html(
            "تلاش‌های ناموفق زیاد بود. ۱۰ دقیقه‌ی دیگر دوباره امتحان کن."
        )

    user_ok = hmac.compare_digest(
        username.encode("utf-8"), PANEL_USERNAME.encode("utf-8")
    )
    pass_ok = hmac.compare_digest(
        password.encode("utf-8"), PANEL_PASSWORD.encode("utf-8")
    )

    if user_ok and pass_ok:
        _login_fails.pop(ip, None)
        request.session.clear()
        request.session["logged_in"] = True
        return redirect("/")

    _login_fails.setdefault(ip, []).append(monotonic())

    return login_html(
        "نام کاربری یا رمز عبور اشتباه است."
    )


@app.get("/logout")
async def logout(request: Request):
    request.session.clear()
    return redirect("/login")


# =========================================================
# داشبورد
# =========================================================

@app.get("/", response_class=HTMLResponse)
async def dashboard(request: Request):
    check = login_required(request)
    if check:
        return check

    async with Session() as s:
        users_count = await s.scalar(
            select(func.count()).select_from(User)
        )

        pending_orders = await s.scalar(
            select(func.count())
            .select_from(Order)
            .where(Order.status == "pending")
        )

        active_products = await s.scalar(
            select(func.count())
            .select_from(Product)
            .where(Product.is_active.is_(True))
        )

        recent_orders = (
            await s.execute(
                select(Order)
                .order_by(desc(Order.created_at))
                .limit(8)
            )
        ).scalars().all()

    rows = ""

    for order in recent_orders:
        rows += f"""
        <tr>
            <td>#{order.id}</td>
            <td>{safe(order.telegram_id)}</td>
            <td>{safe(order.product_type)}</td>
            <td>{status_badge(order.status)}</td>
            <td>
                <a class="btn small" href="/orders/{order.id}">
                    جزئیات
                </a>
            </td>
        </tr>
        """

    if not rows:
        rows = """
        <tr>
            <td colspan="5" class="empty">
                هنوز سفارشی ثبت نشده است.
            </td>
        </tr>
        """

    content = f"""
    <div class="stats">
        <div class="stat">
            <div class="stat-icon">👥</div>
            <div class="stat-value">{money(users_count or 0)}</div>
            <div class="stat-label">کل کاربران</div>
        </div>

        <div class="stat">
            <div class="stat-icon">🧾</div>
            <div class="stat-value">{money(pending_orders or 0)}</div>
            <div class="stat-label">سفارش‌های در انتظار</div>
        </div>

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

    <div class="panel">
        <h2>آخرین سفارش‌ها</h2>
        <div class="table-wrap">
        <table>
        <thead>
        <tr>
            <th>شماره</th>
            <th>شناسه تلگرام</th>
            <th>نوع محصول</th>
            <th>وضعیت</th>
            <th>جزئیات</th>
        </tr>
        </thead>
        <tbody>{rows}</tbody>
        </table>
        </div>
    </div>
    """

    return page_layout(
        content,
        "dashboard",
        "داشبورد",
    )


# =========================================================
# محصولات
# =========================================================

@app.get("/products", response_class=HTMLResponse)
async def products_page(request: Request):
    check = login_required(request)
    if check:
        return check

    async with Session() as s:
        products = (
            await s.execute(
                select(Product).order_by(desc(Product.id))
            )
        ).scalars().all()

    rows = ""

    for p in products:
        active_text = "فعال" if p.is_active else "غیرفعال"
        toggle_text = (
            "غیرفعال کردن"
            if p.is_active
            else "فعال کردن"
        )

        rows += f"""
        <tr>
            <td>#{p.id}</td>
            <td>{safe(p.name)}</td>
            <td>{safe(p.product_type)}</td>
            <td>{money(p.price_toman)} تومان</td>
            <td>{active_text}</td>
            <td>
                <div class="actions">
                    <a class="btn small"
                        href="/products/{p.id}/edit">
                        ✏️ ویرایش
                    </a>

                    <form method="post"
                        action="/products/{p.id}/toggle">
                        <button class="btn small yellow">
                            {toggle_text}
                        </button>
                    </form>

                    <form method="post"
                        action="/products/{p.id}/delete"
                        onsubmit="return confirm('محصول حذف شود؟')">
                        <button class="btn small red">
                            حذف
                        </button>
                    </form>
                </div>
            </td>
        </tr>
        """

    if not rows:
        rows = """
        <tr>
            <td colspan="6" class="empty">
                هنوز محصولی ثبت نشده است.
            </td>
        </tr>
        """

    content = f"""
    <div class="panel">
        <h2>افزودن محصول جدید</h2>

        <form method="post" action="/products/add">
            <div class="form-grid">
                <div>
                    <label>نام محصول</label>
                    <input name="name" required
                        placeholder="مثلاً VPN یک ماهه">
                </div>

                <div>
                    <label>نوع محصول</label>
                    <select name="product_type" required>
                        <option value="vpn">VPN</option>
                        <option value="stars">Telegram Stars</option>
                        <option value="premium">Telegram Premium</option>
                    </select>
                </div>

                <div>
                    <label>قیمت دستی به تومان (برای VPN)</label>
                    <input name="price_toman" type="number"
                        min="0" value="0">
                </div>
                <div>
                    <label>قیمت خرید تأمین‌کننده (دلار)</label>
                    <input name="supplier_price_usd" type="number" step="0.01" min="0" value="0">
                </div>
                <div>
                    <label>قیمت مرجع تلگرام (دلار)</label>
                    <input name="telegram_price_usd" type="number" step="0.01" min="0" value="0">
                </div>
            </div>

            <label>توضیحات محصول</label>
            <textarea name="description" rows="3"></textarea>

            <button class="btn">➕ افزودن محصول</button>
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
            <th>قیمت تومان</th>
            <th>وضعیت</th>
            <th>عملیات</th>
        </tr>
        </thead>
        <tbody>{rows}</tbody>
        </table>
        </div>
    </div>
    """

    return page_layout(
        content,
        "products",
        "مدیریت محصولات",
    )


@app.post("/products/add")
async def add_product(
    request: Request,
    name: str = Form(...),
    product_type: str = Form(...),
    price_toman: int = Form(0),
    description: str = Form(""),
    supplier_price_usd: float = Form(0),
    telegram_price_usd: float = Form(0),
):
    check = login_required(request)
    if check:
        return check

    if (
        product_type not in ("vpn", "stars", "premium")
        or price_toman < 0
    ):
        return redirect("/products")

    async with Session() as s:
        async with s.begin():
            s.add(Product(
                name=name.strip(),
                product_type=product_type,
                description=description.strip(),
                price_toman=price_toman,
                supplier_price_usd=max(0, supplier_price_usd),
                telegram_price_usd=max(0, telegram_price_usd),
                is_active=True,
            ))

    return redirect("/products")


@app.get("/products/{product_id}/edit", response_class=HTMLResponse)
async def edit_product_page(
    request: Request,
    product_id: int,
):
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

        <form method="post"
            action="/products/{product.id}/edit">

            <label>نام محصول</label>
            <input name="name"
                value="{safe(product.name)}" required>

            <label>نوع محصول</label>
            <select name="product_type">
                <option value="vpn"
                    {"selected" if product.product_type == "vpn" else ""}>
                    VPN
                </option>
                <option value="stars"
                    {"selected" if product.product_type == "stars" else ""}>
                    Telegram Stars
                </option>
                <option value="premium"
                    {"selected" if product.product_type == "premium" else ""}>
                    Telegram Premium
                </option>
            </select>

            <div class="form-grid">
                <div>
                    <label>قیمت تومان</label>
                    <input name="price_toman" type="number"
                        min="0" value="{product.price_toman}">
                </div>
                <div>
                    <label>قیمت خرید تأمین‌کننده (دلار)</label>
                    <input name="supplier_price_usd" type="number" step="0.01" min="0" value="{product.supplier_price_usd}">
                </div>
                <div>
                    <label>قیمت مرجع تلگرام (دلار)</label>
                    <input name="telegram_price_usd" type="number" step="0.01" min="0" value="{product.telegram_price_usd}">
                </div>
            </div>

            <label>توضیحات</label>
            <textarea name="description" rows="4">{safe(product.description)}</textarea>

            <div class="form-actions">
                <button class="btn">💾 ذخیره تغییرات</button>
                <a class="btn gray" href="/products">بازگشت</a>
            </div>
        </form>
    </div>
    """

    return page_layout(
        content,
        "products",
        "ویرایش محصول",
    )


@app.post("/products/{product_id}/edit")
async def edit_product(
    request: Request,
    product_id: int,
    name: str = Form(...),
    product_type: str = Form(...),
    price_toman: int = Form(0),
    description: str = Form(""),
    supplier_price_usd: float = Form(0),
    telegram_price_usd: float = Form(0),
):
    check = login_required(request)
    if check:
        return check

    if (
        product_type not in ("vpn", "stars", "premium")
        or price_toman < 0
    ):
        return redirect("/products")

    async with Session() as s:
        async with s.begin():
            product = await s.get(Product, product_id)

            if product:
                product.name = name.strip()
                product.product_type = product_type
                product.price_toman = price_toman
                product.supplier_price_usd = max(0, supplier_price_usd)
                product.telegram_price_usd = max(0, telegram_price_usd)
                product.description = description.strip()

    return redirect("/products")


@app.post("/products/{product_id}/toggle")
async def toggle_product(
    request: Request,
    product_id: int,
):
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
async def delete_product(
    request: Request,
    product_id: int,
):
    check = login_required(request)
    if check:
        return check

    async with Session() as s:
        async with s.begin():
            product = await s.get(Product, product_id)

            if product:
                result = await s.execute(
                    select(Order.id)
                    .where(Order.product_id == product_id)
                    .limit(1)
                )

                has_orders = result.scalar_one_or_none() is not None

                if has_orders:
                    product.is_active = False
                else:
                    await s.delete(product)

    return redirect("/products")

# =========================================================
# سفارش‌ها
# =========================================================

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
        receipt_label = (
            "📎 فیش موجود"
            if order.receipt_file_id
            else "بدون فیش"
        )

        rows += f"""
        <tr>
            <td>#{order.id}</td>
            <td>{safe(order.telegram_id)}</td>
            <td>{safe(order.product_type)}</td>
            <td>{money(order.amount_toman)} تومان</td>
            <td>{safe(persian_datetime(order.created_at))}</td>
            <td>{status_badge(order.status)}</td>
            <td>{receipt_label}</td>
            <td>
                <a class="btn small" href="/orders/{order.id}">
                    مشاهده و ویرایش
                </a>
            </td>
        </tr>
        """

    if not rows:
        rows = """
        <tr>
            <td colspan="8" class="empty">
                سفارشی وجود ندارد.
            </td>
        </tr>
        """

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
            <th>مبلغ تومان</th>
            <th>تاریخ ثبت (شمسی)</th>
            <th>وضعیت</th>
            <th>فیش</th>
            <th>جزئیات</th>
        </tr>
        </thead>
        <tbody>{rows}</tbody>
        </table>
        </div>
    </div>
    """

    return page_layout(
        content,
        "orders",
        "مدیریت سفارش‌ها",
    )


# =========================================================
# مشاهده فیش سفارش
# =========================================================

@app.get("/orders/{order_id}/receipt")
async def view_order_receipt(
    request: Request,
    order_id: int,
):
    check = login_required(request)
    if check:
        raise HTTPException(
            status_code=401,
            detail="ابتدا وارد پنل شوید.",
        )

    async with Session() as s:
        order = await s.get(Order, order_id)

        if not order:
            raise HTTPException(
                status_code=404,
                detail="سفارش پیدا نشد.",
            )

        file_id = order.receipt_file_id

    if not file_id:
        raise HTTPException(
            status_code=404,
            detail="برای این سفارش فیشی ثبت نشده است.",
        )

    try:
        content, content_type, file_path = (
            await telegram_download_file(file_id)
        )
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"دریافت فیش از تلگرام ناموفق بود: {exc}",
        )

    filename = file_path.split("/")[-1]
    safe_filename = quote(filename)

    headers = {
        "Content-Disposition": (
            f"inline; filename*=UTF-8''{safe_filename}"
        ),
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
    }

    return Response(
        content=content,
        media_type=content_type,
        headers=headers,
    )


# =========================================================
# جزئیات سفارش
# =========================================================

@app.get("/orders/{order_id}", response_class=HTMLResponse)
async def order_detail(
    request: Request,
    order_id: int,
):
    check = login_required(request)
    if check:
        return check

    async with Session() as s:
        order = await s.get(Order, order_id)

    if not order:
        return redirect("/orders")

    is_vpn = (
        str(order.product_type).lower() == "vpn"
    )

    has_config = bool(order.config_encrypted)
    has_receipt = bool(order.receipt_file_id)

    error_message = request.query_params.get("error", "")
    success_message = request.query_params.get("success", "")

    notices = ""

    if error_message:
        notices += (
            f'<div class="notice error">'
            f'{safe(error_message)}</div>'
        )

    if success_message:
        notices += (
            f'<div class="notice">'
            f'{safe(success_message)}</div>'
        )

    # -----------------------------------------------------
    # بخش فیش واریزی
    # -----------------------------------------------------

    if has_receipt:
        receipt_section = f"""
        <div class="panel">
            <h2>🧾 فیش واریزی مشتری</h2>

            <div class="notice">
                مشتری برای این سفارش فیش پرداخت ارسال کرده است.
                قبل از تأیید سفارش، مبلغ و اطلاعات فیش را بررسی کن.
            </div>

            <p class="muted">
                فایل فیش از تلگرام دریافت می‌شود و فقط مدیر واردشده
                به پنل می‌تواند آن را مشاهده کند.
            </p>

            <div class="actions">
                <a class="btn green"
                    href="/orders/{order.id}/receipt"
                    target="_blank" rel="noopener">
                    👁️ مشاهده فیش در صفحه جدید
                </a>

                <a class="btn gray"
                    href="/orders/{order.id}/receipt"
                    download>
                    ⬇️ دریافت فیش
                </a>
            </div>

            <div style="margin-top:18px">
                <iframe
                    class="receipt-frame"
                    src="/orders/{order.id}/receipt"
                    title="فیش پرداخت سفارش {order.id}">
                </iframe>
            </div>
        </div>
        """
    else:
        receipt_section = """
        <div class="panel">
            <h2>🧾 فیش واریزی مشتری</h2>
            <div class="notice error">
                برای این سفارش فیشی در دیتابیس ثبت نشده است.
            </div>
        </div>
        """

    # -----------------------------------------------------
    # بخش تحویل VPN
    # -----------------------------------------------------

    if is_vpn:
        started = ""
        expires = ""

        if order.service_started_at:
            started = (
                order.service_started_at
                .astimezone(TEHRAN)
                .date()
                .isoformat()
            )

        if order.service_expires_at:
            expires = (
                order.service_expires_at
                .astimezone(TEHRAN)
                .date()
                .isoformat()
            )

        service_section = f"""
        <div class="panel">
            <h2>🔐 تحویل سرویس VPN</h2>

            <p class="muted">
                کانفیگ را وارد کن. ابتدا اطلاعات در دیتابیس ذخیره
                می‌شود و سپس پیام برای مشتری ارسال خواهد شد.
                اگر ارسال تلگرام ناموفق باشد، امکان ارسال مجدد وجود دارد.
            </p>

            <form method="post"
                action="/orders/{order.id}/send-config"
                onsubmit="return confirm('کانفیگ برای مشتری ارسال شود؟')">

                <label>کانفیگ یا لینک اتصال VPN</label>

                <textarea
                    class="code-input"
                    name="config"
                    rows="8"
                    placeholder="کانفیگ VPN را اینجا قرار بده..."
                    required></textarea>

                <div class="form-grid">
                    <div>
                        <label>تاریخ شروع سرویس</label>
                        <input
                            type="date"
                            name="started_at"
                            value="{started}"
                            required>
                    </div>

                    <div>
                        <label>تاریخ انقضای سرویس</label>
                        <input
                            type="date"
                            name="expires_at"
                            value="{expires}"
                            required>
                    </div>
                </div>

                <button class="btn green" type="submit">
                    🚀 ثبت و ارسال کانفیگ به مشتری
                </button>
            </form>

            <div style="margin-top:20px">
                <h2>وضعیت کانفیگ</h2>

                {
                    "<div class='notice'>کانفیگ این سفارش ذخیره شده است.</div>"
                    if has_config
                    else "<div class='muted'>هنوز کانفیگی برای این سفارش ثبت نشده است.</div>"
                }
            </div>

            <form method="post"
                action="/orders/{order.id}/resend-config"
                onsubmit="return confirm('کانفیگ ذخیره‌شده دوباره ارسال شود؟')">

                <button class="btn gray"
                    type="submit"
                    {"disabled" if not has_config else ""}>
                    🔁 ارسال مجدد کانفیگ
                </button>
            </form>
        </div>
        """
    else:
        service_section = """
        <div class="panel">
            <h2>محصول تلگرام پرمیوم / استارز</h2>
            <p class="muted">
                برای این نوع سفارش، بخش ارسال کانفیگ VPN غیرفعال است.
            </p>
        </div>
        """

    # -----------------------------------------------------
    # اطلاعات سفارش و وضعیت
    # -----------------------------------------------------

    content = f"""
    {notices}

    {receipt_section}

    <div class="panel">
        <h2>اطلاعات سفارش شماره {order.id}</h2>

        <p>شناسه تلگرام مشتری:
            <b>{safe(order.telegram_id)}</b>
        </p>

        <p>نوع محصول:
            <b>{safe(order.product_type)}</b>
        </p>

        <p>نام محصول:
            <b>{safe(order.product_name)}</b>
        </p>

        <p>مبلغ تومان:
            <b>{money(order.amount_toman)}</b>
        </p>

        <p>تاریخ ساخت سفارش:
            <b>{safe(persian_datetime(order.created_at))}</b>
        </p>

        <p>شروع سرویس:
            <b>{safe(persian_datetime(order.service_started_at))}</b>
        </p>

        <p>انقضای سرویس:
            <b>{safe(persian_datetime(order.service_expires_at))}</b>
        </p>

        <p>وضعیت فعلی:
            {status_badge(order.status)}
        </p>

        <form method="post"
            action="/orders/{order.id}/update">

            <label>وضعیت سفارش</label>

            <select name="status">
                <option value="pending"
                    {"selected" if order.status == "pending" else ""}>
                    در انتظار
                </option>

                <option value="approved"
                    {"selected" if order.status == "approved" else ""}>
                    تأیید شده
                </option>

                <option value="completed"
                    {"selected" if order.status == "completed" else ""}>
                    تکمیل شده
                </option>

                <option value="rejected"
                    {"selected" if order.status == "rejected" else ""}>
                    رد شده
                </option>

                <option value="cancelled"
                    {"selected" if order.status == "cancelled" else ""}>
                    لغو شده
                </option>
            </select>

            <label>توضیحات سفارش</label>

            <textarea name="description"
                rows="4">{safe(order.description)}</textarea>

            <div class="form-actions">
                <button class="btn" type="submit">
                    💾 ذخیره سفارش
                </button>

                <a href="/orders" class="btn gray">
                    بازگشت
                </a>
            </div>
        </form>
    </div>

    {service_section}
    """

    return page_layout(
        content,
        "orders",
        f"سفارش #{order.id}",
    )


# =========================================================
# ثبت و ارسال کانفیگ
# =========================================================

@app.post("/orders/{order_id}/send-config")
async def send_order_config(
    request: Request,
    order_id: int,
    config: str = Form(...),
    started_at: str = Form(...),
    expires_at: str = Form(...),
):
    check = login_required(request)
    if check:
        return check

    config = config.strip()

    if not config:
        return redirect(
            f"/orders/{order_id}?error=کانفیگ خالی است."
        )

    try:
        started = parse_service_date(started_at)
        expires = parse_service_date(expires_at)

        if not started or not expires:
            return redirect(
                f"/orders/{order_id}?error=تاریخ‌ها معتبر نیستند."
            )

        if expires <= started:
            return redirect(
                f"/orders/{order_id}?error=تاریخ انقضا باید بعد از تاریخ شروع باشد."
            )

        encrypted = encrypt_config(config)

    except Exception as exc:
        return redirect(
            f"/orders/{order_id}?error={quote(str(exc))}"
        )

    async with Session() as s:
        async with s.begin():
            order = await s.get(
                Order,
                order_id,
                with_for_update=True,
            )

            if order is None:
                return redirect("/orders")

            if str(order.product_type).lower() != "vpn":
                return redirect(
                    f"/orders/{order_id}?error=این سفارش از نوع VPN نیست."
                )

            telegram_id = order.telegram_id

            order.config_encrypted = encrypted
            order.service_started_at = started
            order.service_expires_at = expires

    message = (
        "✅ سرویس VPN شما آماده شد.\n\n"
        f"شماره سفارش: {order_id}\n"
        f"شروع سرویس: {started_at}\n"
        f"انقضای سرویس: {expires_at}\n\n"
        "🔐 کانفیگ اتصال شما:\n\n"
        f"{config}\n\n"
        "این اطلاعات را نزد خود نگه دارید."
    )

    try:
        await telegram_send_message(
            telegram_id,
            message,
        )

    except Exception as exc:
        return redirect(
            f"/orders/{order_id}?error={quote(str(exc))}"
        )

    async with Session() as s:
        async with s.begin():
            order = await s.get(
                Order,
                order_id,
                with_for_update=True,
            )

            if order:
                order.status = "completed"

    await post_receipt_channel(order_id)

    return redirect(
        f"/orders/{order_id}?success=کانفیگ با موفقیت برای مشتری ارسال شد."
    )


# =========================================================
# ارسال مجدد کانفیگ
# =========================================================

@app.post("/orders/{order_id}/resend-config")
async def resend_order_config(
    request: Request,
    order_id: int,
):
    check = login_required(request)
    if check:
        return check

    async with Session() as s:
        order = await s.get(Order, order_id)

        if not order:
            return redirect("/orders")

        if str(order.product_type).lower() != "vpn":
            return redirect(
                f"/orders/{order_id}?error=این سفارش VPN نیست."
            )

        if not order.config_encrypted:
            return redirect(
                f"/orders/{order_id}?error=برای این سفارش کانفیگی ثبت نشده است."
            )

        try:
            config = decrypt_config(
                order.config_encrypted
            )

        except InvalidToken:
            return redirect(
                f"/orders/{order_id}?error=رمزگشایی کانفیگ ناموفق بود؛ کلید رمزگذاری را بررسی کن."
            )

        except Exception as exc:
            return redirect(
                f"/orders/{order_id}?error={quote(str(exc))}"
            )

        telegram_id = order.telegram_id

        started = (
            order.service_started_at
            .astimezone(TEHRAN)
            .date()
            .isoformat()
            if order.service_started_at
            else "ثبت نشده"
        )

        expires = (
            order.service_expires_at
            .astimezone(TEHRAN)
            .date()
            .isoformat()
            if order.service_expires_at
            else "ثبت نشده"
        )

    message = (
        "🔁 ارسال مجدد اطلاعات سرویس VPN\n\n"
        f"شماره سفارش: {order_id}\n"
        f"شروع سرویس: {started}\n"
        f"انقضای سرویس: {expires}\n\n"
        "🔐 کانفیگ اتصال:\n\n"
        f"{config}"
    )

    try:
        await telegram_send_message(
            telegram_id,
            message,
        )

    except Exception as exc:
        return redirect(
            f"/orders/{order_id}?error={quote(str(exc))}"
        )

    return redirect(
        f"/orders/{order_id}?success=کانفیگ دوباره ارسال شد."
    )


# =========================================================
# ذخیره تغییرات سفارش
# =========================================================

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
        "approved",
        "completed",
        "rejected",
        "cancelled",
    }

    if status not in allowed_statuses:
        return redirect("/orders")

    async with Session() as s:
        async with s.begin():
            order = await s.get(Order, order_id)

            if order:
                order.status = status
                order.description = description.strip()

    if status == "completed":
        await post_receipt_channel(order_id)

    return redirect("/orders")


# =========================================================
# کاربران
# =========================================================

@app.get("/users", response_class=HTMLResponse)
async def users_page(
    request: Request,
    q: str = "",
):
    check = login_required(request)
    if check:
        return check

    async with Session() as s:
        query = (
            select(User)
            .order_by(desc(User.id))
            .limit(200)
        )

        if q.strip():
            if q.strip().isdigit():
                query = (
                    select(User)
                    .where(
                        User.telegram_id == int(q.strip())
                    )
                    .order_by(desc(User.id))
                )
            else:
                query = (
                    select(User)
                    .where(
                        User.username.ilike(
                            f"%{q.strip()}%"
                        )
                    )
                    .order_by(desc(User.id))
                    .limit(200)
                )

        users = (
            await s.execute(query)
        ).scalars().all()

    rows = ""

    for user in users:
        username = (
            f"@{safe(user.username)}"
            if user.username
            else "—"
        )

        rows += f"""
        <tr>
            <td>#{user.id}</td>
            <td>{safe(user.telegram_id)}</td>
            <td>{username}</td>
        </tr>
        """

    if not rows:
        rows = """
        <tr>
            <td colspan="3" class="empty">
                کاربری پیدا نشد.
            </td>
        </tr>
        """

    content = f"""
    <div class="panel">
        <h2>جستجوی کاربران</h2>

        <form class="search"
            method="get"
            action="/users">

            <input name="q"
                value="{safe(q)}"
                placeholder="شناسه تلگرام یا نام کاربری">

            <button class="btn">جستجو</button>

            <a class="btn gray" href="/users">
                پاک کردن
            </a>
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
        </tr>
        </thead>
        <tbody>{rows}</tbody>
        </table>
        </div>
    </div>
    """

    return page_layout(
        content,
        "users",
        "مدیریت کاربران",
    )

# =========================================================
# تنظیمات قیمت‌گذاری خودکار Stars و Premium
# =========================================================

@app.get("/pricing", response_class=HTMLResponse)
async def pricing_page(request: Request):
    check = login_required(request)
    if check:
        return check
    async with Session() as session:
        settings = await session.get(PricingSettings, 1)
        products = (await session.execute(
            select(Product).where(Product.product_type.in_(("stars", "premium"))).order_by(Product.id)
        )).scalars().all()
    margin = float(settings.margin_percent or 0) if settings else 0
    rate = float(settings.usd_toman or 0) if settings else 0
    updated = persian_datetime(settings.rate_updated_at) if settings and settings.rate_updated_at else "هنوز دریافت نشده"
    rows = ""
    for product in products:
        rows += f"<tr><td>{safe(product.name)}</td><td>{money(product.supplier_price_usd)} $</td><td>{money(product.telegram_price_usd)} $</td><td>{money(product.price_toman)} تومان</td></tr>"
    if not rows:
        rows = '<tr><td colspan="4">برای Stars یا Premium محصولی ثبت نشده است.</td></tr>'
    content = f"""
    <div class="panel">
      <h2>تنظیمات قیمت‌گذاری خودکار</h2>
      <p>درصد سود را هر زمان تغییر بده. نرخ دلار بازار آزاد به‌صورت رایگان از نرخ‌آرا دریافت می‌شود؛ هر ۱۰ دقیقه یک درخواست.</p>
      <form method="post" action="/pricing/save">
        <label>درصد سود روی قیمت پایه</label>
        <input name="margin_percent" type="number" min="0" max="500" step="0.1" value="{margin}" required>
        <button class="btn">ذخیره درصد سود</button>
      </form>
      <hr>
      <p><b>نرخ دلار فعلی:</b> {money(rate)} تومان</p>
      <p><b>آخرین دریافت:</b> {safe(updated)}</p>
      <p><b>منبع:</b> نرخ‌آرا (NerkhAra) — دلار بازار آزاد تهران</p>
      <form method="post" action="/pricing/refresh"><button class="btn">به‌روزرسانی همین حالا</button></form>
      <small>اگر API قطع باشد، قیمت قبلی حفظ می‌شود. VPN تحت تأثیر این سیستم نیست.</small>
    </div>
    <div class="panel">
      <h2>منابع قیمت محصولات</h2>
      <p>برای هر محصول قیمت دلاری تأمین‌کننده و قیمت مرجع تلگرام را وارد کن. سیستم عدد بزرگ‌تر را مبنا می‌گیرد و درصد سود را اضافه می‌کند.</p>
      <div class="table-wrap"><table><thead><tr><th>محصول</th><th>تأمین‌کننده</th><th>مرجع تلگرام</th><th>قیمت فروش</th></tr></thead><tbody>{rows}</tbody></table></div>
      <p>قیمت‌های دلاری را از صفحه افزودن/ویرایش محصول ثبت کن. همه قیمت‌های ربات به تومان نمایش داده می‌شوند.</p>
    </div>
    """
    return page_layout(content, "pricing", "قیمت‌گذاری خودکار")


@app.post("/pricing/save")
async def pricing_save(request: Request, margin_percent: float = Form(...)):
    check = login_required(request)
    if check:
        return check
    if margin_percent < 0 or margin_percent > 500:
        return redirect("/pricing")
    async with Session() as session:
        async with session.begin():
            settings = await session.get(PricingSettings, 1)
            if settings is None:
                settings = PricingSettings(id=1, margin_percent=margin_percent)
                session.add(settings)
            else:
                settings.margin_percent = margin_percent
                settings.updated_at = datetime.now(timezone.utc)
    await refresh_dynamic_prices()
    return redirect("/pricing")


@app.post("/pricing/refresh")
async def pricing_refresh(request: Request):
    check = login_required(request)
    if check:
        return check
    await refresh_dynamic_prices()
    return redirect("/pricing")


# =========================================================
# تنظیمات ربات: قیمت استارز، لینک‌ها، کانال رسیدها
# =========================================================

BRAND = os.getenv("BRAND_NAME", "No-Vix")
LINE = "〰️〰️〰️〰️〰️〰️"
_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def calc_stars_total(star_usd, usd_toman, margin_percent, quantity: int) -> int:
    """(دلار هر استارز × نرخ دلار) × (۱ + درصد سود ÷ ۱۰۰) × تعداد، رو به بالا."""
    total = (
        Decimal(str(star_usd))
        * Decimal(str(usd_toman))
        * (Decimal(1) + Decimal(str(margin_percent)) / Decimal(100))
        * quantity
    )
    return int(total.to_integral_value(rounding=ROUND_CEILING))


def mask_handle(value) -> str:
    raw = (value or "").strip().lstrip("@")
    if not raw:
        return "—"
    if raw.isdigit():
        return f"{raw[:2]}***{raw[-2:]}" if len(raw) > 4 else "***"
    if len(raw) <= 4:
        return f"@{raw[:1]}***"
    return f"@{raw[:3]}***{raw[-2:]}"


def parse_chat_id(raw):
    value = (raw or "").strip()
    if re.fullmatch(r"-?\d{5,20}", value):
        return int(value)
    if re.fullmatch(r"@[A-Za-z][A-Za-z0-9_]{4,31}", value):
        return value
    return None


def link_url(raw):
    value = (raw or "").strip()
    if not value:
        return None
    if value.startswith("@"):
        name = value[1:]
    else:
        match = re.fullmatch(
            r"(?:https?://)?(?:t|telegram)\.me/([A-Za-z0-9_+/]{3,64})",
            value,
        )
        name = match.group(1) if match else ""
    return f"https://t.me/{name}" if name else None


async def load_settings() -> dict:
    async with Session() as s:
        rows = (await s.execute(select(Setting))).scalars().all()
    return {row.key: row.value for row in rows}


async def save_settings(values: dict):
    now = datetime.now(timezone.utc)
    async with Session() as s:
        async with s.begin():
            for key, value in values.items():
                row = await s.get(Setting, key)
                if row is None:
                    s.add(Setting(key=key, value=value, updated_at=now))
                else:
                    row.value = value
                    row.updated_at = now


def receipt_channel_text(order, user) -> str:
    if order.recipient:
        who = mask_handle(order.recipient)
    elif user and user.username:
        who = mask_handle(user.username)
    else:
        who = f"***{str(order.telegram_id)[-3:]}"

    icons = {"vpn": "🚀", "stars": "⭐", "premium": "👑"}
    icon = icons.get(order.product_type, "🛒")

    return (
        f"✅ <b>سفارش #{order.id} تکمیل شد</b>\n"
        f"{LINE}\n\n"
        "<blockquote>"
        f"{icon} محصول: <b>{escape(order.product_name or '')}</b>\n"
        f"🎯 گیرنده: <code>{escape(who)}</code>\n"
        f"💰 مبلغ: <b>{int(order.amount_toman or 0):,} تومان</b>"
        "</blockquote>\n\n"
        f"🔒 {escape(BRAND)}"
    )


async def post_receipt_channel(order_id: int):
    """متن رسید (بدون عکس) را فقط یک بار در کانال رسیدها می‌فرستد.
    هیچ‌وقت جریان اصلی را خراب نمی‌کند."""
    try:
        values = await load_settings()
        chat_id = parse_chat_id(values.get("receipts_channel_id"))

        if chat_id is None:
            return

        async with Session() as s:
            async with s.begin():
                order = await s.get(Order, order_id, with_for_update=True)

                if (
                    order is None
                    or order.status != "completed"
                    or order.channel_posted_at is not None
                ):
                    return

                order.channel_posted_at = datetime.now(timezone.utc)
                user = (await s.execute(
                    select(User).where(User.telegram_id == order.telegram_id)
                )).scalar_one_or_none()
                text = receipt_channel_text(order, user)

        try:
            await asyncio.to_thread(
                telegram_api_request_sync,
                "sendMessage",
                {
                    "chat_id": chat_id,
                    "text": text,
                    "parse_mode": "HTML",
                    "disable_web_page_preview": True,
                },
            )
        except Exception as exc:
            async with Session() as s:
                async with s.begin():
                    order = await s.get(Order, order_id)
                    if order:
                        order.channel_posted_at = None
            print(f"[channel] post failed for order {order_id}: {exc}")

    except Exception as exc:
        print(f"[channel] unexpected error for order {order_id}: {exc}")


def _num(raw: str):
    try:
        return float((raw or "").strip().translate(_DIGITS).replace("٫", "."))
    except ValueError:
        return None


@app.get("/settings", response_class=HTMLResponse)
async def settings_page(request: Request):
    check = login_required(request)
    if check:
        return check

    values = await load_settings()

    async with Session() as s:
        pricing = await s.get(PricingSettings, 1)

    star_usd = _num(values.get("star_usd_price", "")) or 0
    smin = int(_num(values.get("stars_min", "")) or 50)
    smax = int(_num(values.get("stars_max", "")) or 1000)
    rate = float(pricing.usd_toman or 0) if pricing else 0
    margin = float(pricing.margin_percent or 0) if pricing else 0

    if star_usd > 0 and rate > 0:
        preview = (
            f"<p><b>{smin:,} استارز:</b> "
            f"{calc_stars_total(star_usd, rate, margin, smin):,} تومان</p>"
            f"<p><b>{smax:,} استارز:</b> "
            f"{calc_stars_total(star_usd, rate, margin, smax):,} تومان</p>"
        )
    else:
        preview = (
            "<p>بعد از ثبت قیمت دلاری هر استارز و دریافت نرخ دلار، "
            "پیش‌نمایش قیمت اینجا نمایش داده می‌شود.</p>"
        )

    error = request.query_params.get("error", "")
    success = request.query_params.get("success", "")
    flash = ""
    if error:
        flash = f'<div class="notice error">{safe(error)}</div>'
    elif success:
        flash = f'<div class="notice">{safe(success)}</div>'

    content = f"""
    {flash}
    <form method="post" action="/settings/save">
      <div class="panel">
        <h2>⭐ قیمت و محدوده خرید استارز</h2>
        <p>قیمت دلاریِ <b>یک</b> استارز را وارد کن. قیمت نهایی این‌طور حساب می‌شود:
        (دلار هر استارز × نرخ دلار) × (۱ + درصد سود ÷ ۱۰۰) × تعداد.</p>
        <div class="form-grid">
          <div>
            <label>قیمت دلاری هر استارز</label>
            <input name="star_usd_price" type="number" step="any" min="0"
                   value="{safe(values.get('star_usd_price', ''))}" required>
          </div>
          <div>
            <label>نرخ دلار فعلی (خودکار)</label>
            <input value="{money(rate)} تومان" disabled>
          </div>
          <div>
            <label>حداقل تعداد استارز</label>
            <input name="stars_min" type="number" min="1" value="{smin}" required>
          </div>
          <div>
            <label>حداکثر تعداد استارز</label>
            <input name="stars_max" type="number" min="1" value="{smax}" required>
          </div>
        </div>
        <p><b>درصد سود فعلی:</b> {margin:g}٪
           (از صفحه <a href="/pricing">قیمت‌گذاری خودکار</a> تغییر می‌کند)</p>
        {preview}
      </div>

      <div class="panel">
        <h2>🔗 لینک‌ها و کانال‌ها</h2>
        <div class="form-grid">
          <div>
            <label>یوزرنیم پشتیبانی</label>
            <input name="support_username" dir="ltr" placeholder="@support"
                   value="{safe(values.get('support_username', ''))}">
          </div>
          <div>
            <label>لینک کانال اخبار و قیمت‌ها</label>
            <input name="news_channel_link" dir="ltr" placeholder="https://t.me/..."
                   value="{safe(values.get('news_channel_link', ''))}">
          </div>
          <div>
            <label>لینک کانال رسیدها (برای نمایش به کاربران)</label>
            <input name="receipts_channel_link" dir="ltr" placeholder="https://t.me/..."
                   value="{safe(values.get('receipts_channel_link', ''))}">
          </div>
          <div>
            <label>آیدی کانال رسیدها (برای ارسال خودکار)</label>
            <input name="receipts_channel_id" dir="ltr" placeholder="-1001234567890"
                   value="{safe(values.get('receipts_channel_id', ''))}">
          </div>
        </div>
        <small>ربات باید در کانال رسیدها ادمین باشد و اجازه‌ی ارسال پیام داشته باشد.
        اگر آیدی خالی باشد، رسیدی ارسال نمی‌شود.</small>
        <div class="form-actions">
          <button class="btn">💾 ذخیره تنظیمات</button>
        </div>
      </div>
    </form>
    """
    return page_layout(content, "settings", "تنظیمات ربات")


@app.post("/settings/save")
async def settings_save(
    request: Request,
    star_usd_price: str = Form(""),
    stars_min: str = Form(""),
    stars_max: str = Form(""),
    support_username: str = Form(""),
    news_channel_link: str = Form(""),
    receipts_channel_link: str = Form(""),
    receipts_channel_id: str = Form(""),
):
    check = login_required(request)
    if check:
        return check

    def fail(message: str):
        return redirect(f"/settings?error={quote(message)}")

    usd = _num(star_usd_price)
    low = _num(stars_min)
    high = _num(stars_max)

    if usd is None or not (0 < usd <= 100):
        return fail("قیمت دلاری هر استارز باید عددی بزرگ‌تر از صفر باشد.")

    if low is None or high is None or low != int(low) or high != int(high):
        return fail("حداقل و حداکثر باید عدد صحیح باشند.")

    low, high = int(low), int(high)

    if low < 1 or high < low or high > 100000:
        return fail("محدوده‌ی تعداد معتبر نیست (حداقل ۱ و حداکثر ۱۰۰۰۰۰).")

    support = support_username.strip().lstrip("@")
    if support and not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{4,31}", support):
        return fail("یوزرنیم پشتیبانی معتبر نیست.")

    news = receipts = ""
    if news_channel_link.strip():
        news = link_url(news_channel_link) or ""
        if not news:
            return fail("لینک کانال اخبار باید از t.me باشد.")

    if receipts_channel_link.strip():
        receipts = link_url(receipts_channel_link) or ""
        if not receipts:
            return fail("لینک کانال رسیدها باید از t.me باشد.")

    channel_id = ""
    if receipts_channel_id.strip():
        parsed = parse_chat_id(receipts_channel_id)
        if parsed is None:
            return fail("آیدی کانال معتبر نیست (مثل -1001234567890).")
        channel_id = str(parsed)

    await save_settings({
        "star_usd_price": f"{usd:g}",
        "stars_min": str(low),
        "stars_max": str(high),
        "support_username": support,
        "news_channel_link": news,
        "receipts_channel_link": receipts,
        "receipts_channel_id": channel_id,
    })

    async with Session() as s:
        async with s.begin():
            s.add(AuditLog(
                actor=PANEL_USERNAME,
                action="settings_update",
                target="novix_settings",
                details=f"star_usd={usd:g}, min={low}, max={high}",
                ip=_client_ip(request),
            ))

    return redirect("/settings?success=" + quote("تنظیمات ذخیره شد."))