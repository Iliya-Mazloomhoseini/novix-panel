
import os
from html import escape

from fastapi import FastAPI, Request, Form
from fastapi.responses import HTMLResponse, RedirectResponse
from starlette.middleware.sessions import SessionMiddleware

from sqlalchemy import select, func

from app.db import init_db, Session
from app.models import (
    User, GemTopup, Order, Product, GemVault, GemLedger
)


app = FastAPI(title="No-vix Admin")

app.add_middleware(
    SessionMiddleware,
    secret_key=os.environ["SESSION_SECRET"],
    https_only=True,
    same_site="lax"
)


@app.on_event("startup")
async def startup():
    await init_db()

    # ایجاد خزانه فقط در اولین راه‌اندازی
    async with Session() as s:
        async with s.begin():
            vault = await s.get(GemVault, 1)

            if vault is None:
                vault = GemVault(id=1, balance=100000)
                s.add(vault)
                await s.flush()

                s.add(GemLedger(
                    amount=100000,
                    transaction_type="initial",
                    balance_after=100000,
                    description="موجودی اولیه خزانه مدیر"
                ))


def e(value):
    return escape(str(value if value is not None else ""))


def money(value):
    return f"{int(value or 0):,}"


def status_label(status):
    labels = {
        "pending": "در انتظار",
        "approved": "تأیید شده",
        "rejected": "رد شده",
        "completed": "تکمیل شده",
        "active": "فعال",
        "cancelled": "لغو شده",
        "initial": "موجودی اولیه",
        "admin_add": "افزایش دستی",
        "customer_topup": "شارژ مشتری",
    }
    return labels.get(status, status)


def logged_in(request: Request):
    return request.session.get("logged_in") is True


def layout(content, active="dashboard"):
    nav = [
        ("dashboard", "/", "▦", "داشبورد"),
        ("products", "/products", "◇", "محصولات"),
        ("topups", "/topups", "💎", "شارژهای جم"),
        ("vault", "/vault", "💰", "خزانه جم"),
        ("orders", "/orders", "▤", "سفارش‌ها"),
        ("users", "/users", "♙", "کاربران"),
    ]

    links = "".join(
        f"""
        <a class="nav-link {'active' if key == active else ''}"
           href="{url}">
            <span class="nav-icon">{icon}</span>
            <span>{label}</span>
        </a>
        """
        for key, url, icon, label in nav
    )

    return HTMLResponse(f"""
<!doctype html>
<html lang="fa" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="theme-color" content="#090b16">
<title>No-vix Admin</title>

<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Vazirmatn:wght@300;400;500;600;700;800&display=swap" rel="stylesheet">

<style>
:root {{
    --bg: #090b16;
    --panel: #111426;
    --panel2: #171b31;
    --line: rgba(255,255,255,.08);
    --text: #f4f2ff;
    --muted: #9298b4;
    --purple: #8b5cf6;
    --pink: #ec4899;
    --green: #22c55e;
    --red: #ef4444;
}}

* {{ box-sizing: border-box; }}

html {{ scroll-behavior: smooth; }}

body {{
    margin: 0;
    min-height: 100vh;
    background:
        radial-gradient(ellipse at 80% 0%,rgba(124,58,237,.18),transparent 35%),
        radial-gradient(ellipse at 0% 100%,rgba(219,39,119,.10),transparent 35%),
        var(--bg);
    color: var(--text);
    font-family: 'Vazirmatn', Tahoma, sans-serif;
}}

a {{ color: inherit; text-decoration: none; }}

button, input, select, textarea {{ font-family: inherit; }}

.app {{ min-height: 100vh; }}

.sidebar {{
    width: 255px;
    background: rgba(14,17,34,.94);
    border-left: 1px solid var(--line);
    padding: 25px 17px;
    position: fixed;
    right: 0;
    top: 0;
    bottom: 0;
    z-index: 1002;
    backdrop-filter: blur(20px);
    overflow-y: auto;
}}

.brand {{
    display: flex;
    align-items: center;
    gap: 12px;
    padding: 5px 8px 30px;
}}

.brand-logo {{
    width: 45px;
    height: 45px;
    border-radius: 15px;
    display: grid;
    place-items: center;
    font-size: 23px;
    background: linear-gradient(135deg,#8b5cf6,#ec4899);
    box-shadow: 0 8px 30px #8b5cf655;
    flex-shrink: 0;
}}

.brand-name {{
    font-weight: 800;
    font-size: 19px;
    letter-spacing: 1px;
}}

.brand-sub {{
    color: var(--muted);
    font-size: 11px;
}}

.nav-title {{
    color: #747b9c;
    font-size: 11px;
    padding: 10px 12px;
}}

.sidebar nav {{
    display: flex;
    flex-direction: column;
    gap: 5px;
}}

.nav-link {{
    display: flex;
    align-items: center;
    gap: 13px;
    padding: 13px 14px;
    border-radius: 13px;
    color: #aeb3cc;
    transition: .2s;
}}

.nav-link:hover {{
    background: #ffffff0b;
    color: white;
    transform: translateX(-3px);
}}

.nav-link.active {{
    color: white;
    background: linear-gradient(100deg,#7c3aed55,#ec489933);
    border: 1px solid #a78bfa33;
    box-shadow: inset -3px 0 #a78bfa;
}}

.nav-icon {{
    width: 24px;
    text-align: center;
    font-size: 19px;
}}

.sidebar-bottom {{
    position: absolute;
    bottom: 22px;
    right: 17px;
    left: 17px;
    border: 1px solid var(--line);
    background: #ffffff08;
    padding: 14px;
    border-radius: 15px;
    color: var(--muted);
    font-size: 12px;
}}

.main {{
    margin-right: 255px;
    width: calc(100% - 255px);
    max-width: 1600px;
    padding: 30px 35px;
}}

.topbar {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 15px;
    margin-bottom: 30px;
}}

.topbar-right {{
    display: flex;
    align-items: center;
    gap: 12px;
}}

.page-title {{
    font-size: 25px;
    font-weight: 800;
    margin: 0;
}}

.page-sub {{
    color: var(--muted);
    font-size: 13px;
    margin-top: 5px;
}}

.admin-chip {{
    background: #171b31;
    border: 1px solid var(--line);
    padding: 10px 16px;
    border-radius: 13px;
    font-size: 13px;
    white-space: nowrap;
}}

.menu-toggle {{
    display: none;
    border: 1px solid var(--line);
    background: #171b31;
    color: white;
    width: 43px;
    height: 43px;
    border-radius: 12px;
    font-size: 22px;
    cursor: pointer;
}}

.sidebar-overlay {{ display: none; }}

.grid {{
    display: grid;
    grid-template-columns: repeat(4,minmax(0,1fr));
    gap: 17px;
    margin-bottom: 25px;
}}

.stat {{
    background: linear-gradient(145deg,#191d35,#111426);
    border: 1px solid var(--line);
    border-radius: 19px;
    padding: 21px;
    position: relative;
    overflow: hidden;
}}

.stat:after {{
    content: "";
    position: absolute;
    width: 100px;
    height: 100px;
    border-radius: 50%;
    background: #8b5cf622;
    filter: blur(25px);
    top: -40px;
    left: -25px;
}}

.stat-icon {{
    width: 42px;
    height: 42px;
    border-radius: 13px;
    display: grid;
    place-items: center;
    background: #8b5cf626;
    color: #c4b5fd;
    font-size: 21px;
    margin-bottom: 15px;
}}

.stat-number {{
    font-size: 25px;
    font-weight: 800;
}}

.stat-label {{
    color: var(--muted);
    font-size: 12px;
    margin-top: 4px;
}}

.panel, .card {{
    background: rgba(20,24,44,.88);
    border: 1px solid var(--line);
    border-radius: 19px;
    padding: 22px;
    margin-bottom: 20px;
}}

.panel-head {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 12px;
    margin-bottom: 18px;
}}

.panel-title, .card h2 {{
    font-size: 16px;
    font-weight: 700;
    margin: 0 0 16px;
}}

.btn {{
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 7px;
    border: 0;
    border-radius: 11px;
    padding: 11px 17px;
    font-family: inherit;
    font-size: 13px;
    font-weight: 600;
    color: white;
    cursor: pointer;
    background: linear-gradient(110deg,#7c3aed,#a855f7);
    box-shadow: 0 5px 20px #7c3aed33;
    transition: .2s;
}}

.btn:hover {{
    transform: translateY(-2px);
    filter: brightness(1.13);
}}

.btn.green {{
    background: linear-gradient(110deg,#059669,#22c55e);
}}

.btn.red {{
    background: linear-gradient(110deg,#dc2626,#f43f5e);
}}

.btn.gray {{
    background: #303650;
    box-shadow: none;
}}

.btn.primary {{
    background: linear-gradient(110deg,#7c3aed,#a855f7);
}}

.btn.secondary {{
    background: #303650;
    box-shadow: none;
}}

.btn.danger {{
    background: linear-gradient(110deg,#dc2626,#f43f5e);
}}

.btn.small {{
    padding: 7px 11px;
    font-size: 11px;
}}

.input, input, select, textarea {{
    width: 100%;
    background: #0d1122;
    border: 1px solid #303650;
    color: white;
    padding: 12px 14px;
    border-radius: 11px;
    outline: none;
    font-family: inherit;
    margin-top: 7px;
    max-width: 100%;
}}

.input:focus, input:focus, select:focus, textarea:focus {{
    border-color: #a78bfa;
    box-shadow: 0 0 0 3px #8b5cf622;
}}

select option {{
    background: #111426;
    color: white;
}}

textarea {{
    resize: vertical;
    min-height: 80px;
}}

.field {{ margin-bottom: 15px; }}

.field label, label {{
    font-size: 12px;
    color: #b9bfd7;
}}

.form-grid {{
    display: grid;
    grid-template-columns: repeat(2,minmax(0,1fr));
    gap: 14px;
}}

.table-wrap {{
    width: 100%;
    overflow-x: auto;
    -webkit-overflow-scrolling: touch;
}}

table {{
    width: 100%;
    border-collapse: collapse;
    white-space: nowrap;
    font-size: 12px;
}}

th {{
    color: #9298b4;
    font-weight: 500;
    background: #ffffff06;
}}

td, th {{
    padding: 14px 12px;
    text-align: right;
    border-bottom: 1px solid var(--line);
}}

tbody tr:hover {{ background: #ffffff05; }}

.badge {{
    display: inline-block;
    padding: 5px 10px;
    border-radius: 20px;
    font-size: 11px;
    background: #f59e0b20;
    color: #fbbf24;
}}

.badge.approved, .badge.completed, .badge.active,
.badge.success {{
    background: #22c55e20;
    color: #4ade80;
}}

.badge.rejected, .badge.cancelled, .badge.danger {{
    background: #ef444420;
    color: #fb7185;
}}

.actions {{
    display: flex;
    align-items: center;
    gap: 6px;
}}

.actions form {{ margin: 0; }}

.empty {{
    padding: 35px;
    text-align: center;
    color: var(--muted);
}}

.search {{
    max-width: 270px;
    margin: 0;
}}

.page-header {{ margin-bottom: 20px; }}

.page-header h1 {{
    font-size: 22px;
    margin: 0 0 6px;
}}

.page-header p {{
    font-size: 13px;
    color: var(--muted);
}}

@media(max-width: 1200px) {{
    .grid {{ grid-template-columns: repeat(2,minmax(0,1fr)); }}
    .main {{ padding: 25px 20px; }}
}}

@media(max-width: 700px) {{
    .sidebar {{
        position: fixed;
        top: 0;
        right: 0;
        bottom: 0;
        width: min(285px,82vw);
        height: 100vh;
        height: 100dvh;
        padding: 22px 16px;
        transform: translateX(110%);
        transition: transform .28s ease;
        z-index: 1002;
        overflow-y: auto;
    }}

    .sidebar.open {{ transform: translateX(0); }}

    .sidebar nav {{
        display: flex;
        flex-direction: column;
        overflow: visible;
    }}

    .nav-title {{ display: block; }}

    .nav-link {{
        width: 100%;
        padding: 13px;
        margin: 3px 0;
    }}

    .sidebar-bottom {{
        display: block;
        position: static;
        margin-top: 30px;
    }}

    .sidebar-overlay {{
        display: block;
        position: fixed;
        inset: 0;
        background: rgba(0,0,0,.65);
        backdrop-filter: blur(3px);
        z-index: 1001;
        opacity: 0;
        visibility: hidden;
        transition: .25s;
    }}

    .sidebar-overlay.show {{
        opacity: 1;
        visibility: visible;
    }}

    .main {{
        width: 100%;
        margin: 0;
        padding: 18px 13px;
    }}

    .menu-toggle {{
        display: inline-grid;
        place-items: center;
        flex-shrink: 0;
    }}

    .topbar {{
        align-items: center;
        gap: 10px;
        margin-bottom: 22px;
    }}

    .topbar-right {{ gap: 9px; }}

    .page-title {{ font-size: 19px; }}
    .page-sub {{ font-size: 11px; }}

    .admin-chip {{
        font-size: 10px;
        padding: 8px;
    }}

    .grid {{
        grid-template-columns: repeat(2,minmax(0,1fr));
        gap: 10px;
    }}

    .stat {{
        padding: 14px;
        border-radius: 15px;
    }}

    .stat-number {{ font-size: 19px; }}
    .stat-label {{ font-size: 11px; }}

    .form-grid {{ grid-template-columns: 1fr; }}

    .panel, .card {{
        padding: 15px;
        overflow: hidden;
    }}

    .panel-head {{
        align-items: flex-start;
        flex-wrap: wrap;
    }}

    table {{ min-width: 650px; }}

    .actions {{ flex-wrap: wrap; }}

    .search {{ max-width: 100%; }}
}}

@media(max-width: 380px) {{
    .main {{ padding: 14px 9px; }}
    .stat {{ padding: 11px; }}
    .stat-number {{ font-size: 17px; }}
    .admin-chip {{ display: none; }}
}}
</style>
</head>

<body>
<div class="app">

<div class="sidebar-overlay" id="sidebarOverlay"></div>

<aside class="sidebar" id="sidebar">
    <div class="brand">
        <div class="brand-logo">💎</div>
        <div>
            <div class="brand-name">NO-VIX</div>
            <div class="brand-sub">ADMIN CONTROL CENTER</div>
        </div>
    </div>

    <div class="nav-title">مدیریت فروشگاه</div>
    <nav id="sidebarNav">{links}</nav>

    <div class="sidebar-bottom">
        <div>💎 سیستم مدیریت No-vix</div>
        <div style="margin-top:5px">نسخه مدیریتی</div>
        <a href="/logout" style="display:block;margin-top:12px;color:#fda4af">
            خروج از حساب مدیر ↗
        </a>
    </div>
</aside>

<main class="main">
    <div class="topbar">
        <div class="topbar-right">
            <button class="menu-toggle" id="menuToggle"
                    type="button" aria-label="باز کردن منو"
                    aria-expanded="false">☰</button>
            <div>
                <h1 class="page-title">پنل مدیریت</h1>
                <div class="page-sub">مدیریت فروشگاه و سفارش‌های No-vix</div>
            </div>
        </div>
        <div class="admin-chip">● مدیر سیستم</div>
    </div>

    {content}
</main>
</div>

<script>
(function () {
    const sidebar = document.getElementById("sidebar");
    const toggle = document.getElementById("menuToggle");
    const overlay = document.getElementById("sidebarOverlay");

    if (!sidebar || !toggle || !overlay) return;

    function openMenu() {
        sidebar.classList.add("open");
        overlay.classList.add("show");
        toggle.setAttribute("aria-expanded", "true");
    }

    function closeMenu() {
        sidebar.classList.remove("open");
        overlay.classList.remove("show");
        toggle.setAttribute("aria-expanded", "false");
    }

    toggle.addEventListener("click", function () {
        sidebar.classList.contains("open") ? closeMenu() : openMenu();
    });

    overlay.addEventListener("click", closeMenu);

    sidebar.querySelectorAll("a").forEach(function (link) {
        link.addEventListener("click", closeMenu);
    });

    document.addEventListener("keydown", function (event) {
        if (event.key === "Escape") closeMenu();
    });
})();
</script>
</body>
</html>
""")


def login_page(error=""):
    error_html = (
        f'<div class="error">{e(error)}</div>' if error else ""
    )

    return HTMLResponse(f"""
<!doctype html>
<html lang="fa" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ورود مدیر No-vix</title>
<link href="https://fonts.googleapis.com/css2?family=Vazirmatn:wght@400;600;800&display=swap" rel="stylesheet">
<style>
* {{ box-sizing:border-box; }}
body {{
    margin:0;
    min-height:100vh;
    display:grid;
    place-items:center;
    background:radial-gradient(circle at 50% 0%,#4c1d95,#090b16 55%);
    color:white;
    font-family:Vazirmatn,Tahoma,sans-serif;
    padding:20px;
}}
.card {{
    width:100%;
    max-width:410px;
    padding:35px;
    border:1px solid #ffffff18;
    border-radius:25px;
    background:#17152be8;
    box-shadow:0 25px 90px #0008;
}}
.logo {{
    width:65px;
    height:65px;
    border-radius:20px;
    display:grid;
    place-items:center;
    font-size:30px;
    background:linear-gradient(135deg,#7c3aed,#ec4899);
    margin:0 auto 20px;
}}
h2 {{ text-align:center;margin:0 0 7px; }}
p {{ text-align:center;color:#aaa9c5;font-size:13px;margin-bottom:25px; }}
label {{ font-size:12px;color:#c4b5fd; }}
input {{
    display:block;
    width:100%;
    padding:14px;
    margin:8px 0 18px;
    border-radius:12px;
    border:1px solid #393453;
    background:#0d1020;
    color:white;
    font:inherit;
}}
button {{
    width:100%;
    padding:14px;
    border:0;
    border-radius:12px;
    background:linear-gradient(100deg,#7c3aed,#db2777);
    color:white;
    font:inherit;
    font-weight:700;
    cursor:pointer;
}}
.error {{
    color:#fb7185;
    text-align:center;
    margin-bottom:15px;
    font-size:13px;
}}
</style>
</head>
<body>
<form class="card" method="post" action="/login">
    <div class="logo">💎</div>
    <h2>NO-VIX ADMIN</h2>
    <p>به مرکز مدیریت فروشگاه خوش آمدی</p>
    {error_html}
    <label>نام کاربری</label>
    <input name="username" required autocomplete="username">
    <label>رمز عبور</label>
    <input name="password" type="password" required autocomplete="current-password">
    <button type="submit">ورود به پنل</button>
</form>
</body>
</html>
""")


@app.get("/login", response_class=HTMLResponse)
async def login_get(request: Request):
    if request.session.get("logged_in") is True:
        return RedirectResponse("/", status_code=303)
    return login_page()


@app.post("/login")
async def login(
    request: Request,
    username: str = Form(...),
    password: str = Form(...)
):
    if (
        username == os.environ["PANEL_USERNAME"]
        and password == os.environ["PANEL_PASSWORD"]
    ):
        request.session.clear()
        request.session["logged_in"] = True
        return RedirectResponse("/", status_code=303)

    return login_page("نام کاربری یا رمز عبور اشتباه است.")


@app.get("/logout")
async def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=303)


@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    if not logged_in(request):
        return RedirectResponse("/login", status_code=303)

    async with Session() as s:
        users = await s.scalar(
            select(func.count()).select_from(User)
        ) or 0

        topups = await s.scalar(
            select(func.count()).select_from(GemTopup)
            .where(GemTopup.status == "pending")
        ) or 0

        orders = await s.scalar(
            select(func.count()).select_from(Order)
            .where(Order.status == "pending")
        ) or 0

        products = await s.scalar(
            select(func.count()).select_from(Product)
            .where(Product.is_active.is_(True))
        ) or 0

        vault = await s.get(GemVault, 1)
        vault_balance = vault.balance if vault else 0

        recent = (
            await s.execute(
                select(Order).order_by(Order.id.desc()).limit(6)
            )
        ).scalars().all()

    rows = "".join(
        f"""
        <tr>
            <td>#{r.id}</td>
            <td>{e(r.telegram_id)}</td>
            <td>{e(r.product_type)}</td>
            <td>{money(r.amount_toman)} تومان</td>
            <td><span class="badge">{e(status_label(r.status))}</span></td>
        </tr>
        """
        for r in recent
    ) or '<tr><td colspan="5" class="empty">هنوز سفارشی ثبت نشده است.</td></tr>'

    content = f"""
    <section class="grid">
        <div class="stat">
            <div class="stat-icon">♙</div>
            <div class="stat-number">{money(users)}</div>
            <div class="stat-label">کل کاربران</div>
        </div>
        <div class="stat">
            <div class="stat-icon">💎</div>
            <div class="stat-number">{money(topups)}</div>
            <div class="stat-label">شارژ جم در انتظار</div>
        </div>
        <div class="stat">
            <div class="stat-icon">▤</div>
            <div class="stat-number">{money(orders)}</div>
            <div class="stat-label">سفارش در انتظار</div>
        </div>
        <div class="stat">
            <div class="stat-icon">◇</div>
            <div class="stat-number">{money(products)}</div>
            <div class="stat-label">محصول فعال</div>
        </div>
        <div class="stat">
            <div class="stat-icon">💰</div>
            <div class="stat-number">{money(vault_balance)}</div>
            <div class="stat-label">موجودی خزانه مدیر</div>
        </div>
    </section>

    <section class="panel">
        <div class="panel-head">
            <div class="panel-title">آخرین سفارش‌ها</div>
            <a class="btn small" href="/orders">همه سفارش‌ها</a>
        </div>
        <div class="table-wrap">
            <table>
                <thead>
                    <tr>
                        <th>شناسه</th>
                        <th>شناسه تلگرام</th>
                        <th>نوع محصول</th>
                        <th>مبلغ</th>
                        <th>وضعیت</th>
                    </tr>
                </thead>
                <tbody>{rows}</tbody>
            </table>
        </div>
    </section>
    """

    return layout(content, "dashboard")


@app.get("/products", response_class=HTMLResponse)
async def products_page(request: Request):
    if not logged_in(request):
        return RedirectResponse("/login", status_code=303)

    async with Session() as db:
        products = (
            await db.execute(
                select(Product).order_by(Product.id.desc())
            )
        ).scalars().all()

    rows = ""

    for p in products:
        status = "فعال" if p.is_active else "غیرفعال"
        status_class = "active" if p.is_active else "cancelled"

        rows += f"""
        <tr>
            <td>#{p.id}</td>
            <td>{e(p.name)}</td>
            <td>{e(p.product_type)}</td>
            <td>{money(p.price_gem)} 💎</td>
            <td>{money(p.price_toman)} تومان</td>
            <td><span class="badge {status_class}">{status}</span></td>
            <td>
                <div class="actions">
                    <a class="btn small" href="/products/{p.id}/edit">✏️ ویرایش</a>
                    <form method="post" action="/products/{p.id}/toggle">
                        <button class="btn small gray" type="submit">🔄 تغییر وضعیت</button>
                    </form>
                    <form method="post" action="/products/{p.id}/delete"
                          onsubmit="return confirm('از حذف این محصول مطمئنی؟')">
                        <button class="btn small red" type="submit">🗑 حذف</button>
                    </form>
                </div>
            </td>
        </tr>
        """

    content = f"""
    <div class="page-header">
        <h1>📦 مدیریت محصولات</h1>
        <p>افزودن و مدیریت محصولات فروشگاه No-vix</p>
    </div>

    <section class="panel">
        <h2>➕ افزودن محصول جدید</h2>
        <form method="post" action="/products/add">
            <div class="form-grid">
                <div class="field">
                    <label>نام محصول</label>
                    <input class="input" name="name" required placeholder="مثلاً VPN یک ماهه">
                </div>
                <div class="field">
                    <label>نوع محصول</label>
                    <select class="input" name="product_type" required>
                        <option value="vpn">VPN</option>
                        <option value="premium">Telegram Premium</option>
                    </select>
                </div>
                <div class="field">
                    <label>قیمت به Gem</label>
                    <input class="input" name="price_gem" type="number" min="0" value="0">
                </div>
                <div class="field">
                    <label>قیمت به تومان</label>
                    <input class="input" name="price_toman" type="number" min="0" value="0">
                </div>
            </div>
            <div class="field">
                <label>توضیحات محصول</label>
                <textarea class="input" name="description" placeholder="توضیحات محصول..."></textarea>
            </div>
            <button class="btn" type="submit">➕ ثبت محصول</button>
        </form>
    </section>

    <section class="panel">
        <div class="panel-head">
            <div class="panel-title">📋 لیست محصولات</div>
        </div>
        <div class="table-wrap">
            <table>
                <thead>
                    <tr>
                        <th>شناسه</th><th>نام</th><th>نوع</th>
                        <th>قیمت Gem</th><th>قیمت تومان</th>
                        <th>وضعیت</th><th>عملیات</th>
                    </tr>
                </thead>
                <tbody>
                    {rows or '<tr><td colspan="7" class="empty">هنوز محصولی ثبت نشده است.</td></tr>'}
                </tbody>
            </table>
        </div>
    </section>
    """

    return layout(content, "products")


@app.post("/products/add")
async def add_product(
    request: Request,
    name: str = Form(...),
    product_type: str = Form(...),
    price_gem: int = Form(0),
    price_toman: int = Form(0),
    description: str = Form("")
):
    if not logged_in(request):
        return RedirectResponse("/login", status_code=303)

    if product_type not in ("vpn", "premium"):
        return RedirectResponse("/products", status_code=303)

    if price_gem < 0 or price_toman < 0 or not name.strip():
        return RedirectResponse("/products", status_code=303)

    async with Session() as s:
        s.add(Product(
            name=name.strip(),
            product_type=product_type,
            price_gem=price_gem,
            price_toman=price_toman,
            description=description.strip(),
            is_active=True
        ))
        await s.commit()

    return RedirectResponse("/products", status_code=303)


@app.post("/products/{product_id}/toggle")
async def toggle_product(request: Request, product_id: int):
    if not logged_in(request):
        return RedirectResponse("/login", status_code=303)

    async with Session() as s:
        p = await s.get(Product, product_id)
        if p:
            p.is_active = not p.is_active
            await s.commit()

    return RedirectResponse("/products", status_code=303)


@app.post("/products/{product_id}/delete")
async def delete_product(request: Request, product_id: int):
    if not logged_in(request):
        return RedirectResponse("/login", status_code=303)

    async with Session() as s:
        p = await s.get(Product, product_id)
        if p:
            await s.delete(p)
            await s.commit()

    return RedirectResponse("/products", status_code=303)


@app.get("/products/{product_id}/edit", response_class=HTMLResponse)
async def edit_product_page(request: Request, product_id: int):
    if not logged_in(request):
        return RedirectResponse("/login", status_code=303)

    async with Session() as s:
        p = await s.get(Product, product_id)

    if not p:
        return RedirectResponse("/products", status_code=303)

    content = f"""
    <section class="panel">
        <div class="panel-title">ویرایش محصول #{p.id}</div>
        <form method="post" action="/products/{p.id}/edit">
            <div class="field">
                <label>نام محصول</label>
                <input class="input" name="name" value="{e(p.name)}" required>
            </div>
            <div class="field">
                <label>نوع محصول</label>
                <select class="input" name="product_type">
                    <option value="vpn" {"selected" if p.product_type == "vpn" else ""}>VPN</option>
                    <option value="premium" {"selected" if p.product_type == "premium" else ""}>تلگرام پرمیوم</option>
                </select>
            </div>
            <div class="form-grid">
                <div class="field">
                    <label>قیمت جم</label>
                    <input class="input" type="number" min="0" name="price_gem" value="{p.price_gem}">
                </div>
                <div class="field">
                    <label>قیمت تومان</label>
                    <input class="input" type="number" min="0" name="price_toman" value="{p.price_toman}">
                </div>
            </div>
            <div class="field">
                <label>توضیحات</label>
                <textarea class="input" name="description">{e(p.description)}</textarea>
            </div>
            <button class="btn">ذخیره تغییرات</button>
            <a class="btn gray" href="/products">بازگشت</a>
        </form>
    </section>
    """

    return layout(content, "products")


@app.post("/products/{product_id}/edit")
async def edit_product(
    request: Request,
    product_id: int,
    name: str = Form(...),
    product_type: str = Form(...),
    price_gem: int = Form(0),
    price_toman: int = Form(0),
    description: str = Form("")
):
    if not logged_in(request):
        return RedirectResponse("/login", status_code=303)

    if product_type not in ("vpn", "premium"):
        return RedirectResponse("/products", status_code=303)

    if price_gem < 0 or price_toman < 0 or not name.strip():
        return RedirectResponse("/products", status_code=303)

    async with Session() as s:
        p = await s.get(Product, product_id)

        if p:
            p.name = name.strip()
            p.product_type = product_type
            p.price_gem = price_gem
            p.price_toman = price_toman
            p.description = description.strip()
            await s.commit()

    return RedirectResponse("/products", status_code=303)


# ---------------- GEM VAULT ----------------

@app.get("/vault", response_class=HTMLResponse)
async def vault_page(request: Request):
    if not logged_in(request):
        return RedirectResponse("/login", status_code=303)

    async with Session() as s:
        vault = await s.get(GemVault, 1)
        balance = vault.balance if vault else 0

        history = (
            await s.execute(
                select(GemLedger)
                .order_by(GemLedger.id.desc())
                .limit(200)
            )
        ).scalars().all()

    trs = "".join(
        f"""
        <tr>
            <td>#{item.id}</td>
            <td>{money(item.amount)} جم</td>
            <td>{e(status_label(item.transaction_type))}</td>
            <td>{money(item.balance_after)} جم</td>
            <td>{e(item.description)}</td>
            <td>{e(item.created_at)}</td>
        </tr>
        """
        for item in history
    ) or '<tr><td colspan="6" class="empty">تراکنشی ثبت نشده است.</td></tr>'

    content = f"""
    <div class="page-header">
        <h1>💎 خزانه جم مدیر</h1>
        <p>مدیریت موجودی جم قابل فروش و مشاهده گردش خزانه</p>
    </div>

    <section class="grid">
        <div class="stat">
            <div class="stat-icon">💰</div>
            <div class="stat-number">{money(balance)}</div>
            <div class="stat-label">موجودی فعلی خزانه</div>
        </div>
    </section>

    <section class="panel">
        <h2>➕ افزایش موجودی خزانه</h2>
        <form method="post" action="/vault/add">
            <div class="field">
                <label>مقدار جم برای اضافه کردن</label>
                <input class="input" type="number"
                       name="amount" min="1" max="1000000000"
                       required placeholder="مثلاً 50000">
            </div>
            <div class="field">
                <label>توضیحات</label>
                <input class="input" name="description"
                       maxlength="500" placeholder="توضیح اختیاری">
            </div>
            <button class="btn" type="submit">افزایش موجودی خزانه</button>
        </form>
    </section>

    <section class="panel">
        <h2>📋 تاریخچه گردش جم</h2>
        <div class="table-wrap">
            <table>
                <thead>
                    <tr>
                        <th>شناسه</th>
                        <th>مقدار</th>
                        <th>نوع تراکنش</th>
                        <th>موجودی پس از تراکنش</th>
                        <th>توضیحات</th>
                        <th>تاریخ</th>
                    </tr>
                </thead>
                <tbody>{trs}</tbody>
            </table>
        </div>
    </section>
    """

    return layout(content, "vault")


@app.post("/vault/add")
async def add_vault_balance(
    request: Request,
    amount: int = Form(...),
    description: str = Form("")
):
    if not logged_in(request):
        return RedirectResponse("/login", status_code=303)

    if amount <= 0 or amount > 1000000000:
        return RedirectResponse("/vault", status_code=303)

    async with Session() as s:
        async with s.begin():
            vault = await s.scalar(
                select(GemVault)
                .where(GemVault.id == 1)
                .with_for_update()
            )

            if vault is None:
                return RedirectResponse("/vault", status_code=303)

            vault.balance += amount

            s.add(GemLedger(
                amount=amount,
                transaction_type="admin_add",
                balance_after=vault.balance,
                description=description.strip() or "افزایش دستی خزانه"
            ))

    return RedirectResponse("/vault", status_code=303)


# ---------------- GEM TOPUPS ----------------

@app.get("/topups", response_class=HTMLResponse)
async def topups_page(request: Request):
    if not logged_in(request):
        return RedirectResponse("/login", status_code=303)

    async with Session() as s:
        rows = (
            await s.execute(
                select(GemTopup).order_by(GemTopup.id.desc()).limit(200)
            )
        ).scalars().all()

        vault = await s.get(GemVault, 1)
        balance = vault.balance if vault else 0

    trs = "".join(
        f"""
        <tr>
            <td>#{r.id}</td>
            <td>{e(r.telegram_id)}</td>
            <td>{money(r.amount_gem)} 💎</td>
            <td>{money(r.amount_toman)} تومان</td>
            <td><span class="badge {e(r.status)}">{e(status_label(r.status))}</span></td>
            <td>
                {'<div class="actions"><form method="post" action="/topups/' + str(r.id) + '/approve"><button class="btn green small">تأیید و شارژ</button></form><form method="post" action="/topups/' + str(r.id) + '/reject"><button class="btn red small">رد</button></form></div>' if r.status == 'pending' else '—'}
            </td>
        </tr>
        """
        for r in rows
    ) or '<tr><td colspan="6" class="empty">شارژی ثبت نشده است.</td></tr>'

    content = f"""
    <section class="grid">
        <div class="stat">
            <div class="stat-icon">💎</div>
            <div class="stat-number">{money(balance)}</div>
            <div class="stat-label">موجودی خزانه مدیر</div>
        </div>
    </section>

    <section class="panel">
        <div class="panel-head">
            <div class="panel-title">درخواست‌های شارژ جم</div>
        </div>
        <div class="table-wrap">
            <table>
                <thead>
                    <tr>
                        <th>شناسه</th><th>کاربر</th><th>مقدار جم</th>
                        <th>مبلغ</th><th>وضعیت</th><th>عملیات</th>
                    </tr>
                </thead>
                <tbody>{trs}</tbody>
            </table>
        </div>
    </section>
    """

    return layout(content, "topups")


@app.post("/topups/{topup_id}/approve")
async def approve_topup(request: Request, topup_id: int):
    if not logged_in(request):
        return RedirectResponse("/login", status_code=303)

    result_status = "ok"

    async with Session() as s:
        async with s.begin():
            topup = await s.scalar(
                select(GemTopup)
                .where(GemTopup.id == topup_id)
                .with_for_update()
            )

            if topup is None or topup.status != "pending":
                result_status = "invalid"
            elif topup.amount_gem <= 0:
                result_status = "invalid"
            else:
                vault = await s.scalar(
                    select(GemVault)
                    .where(GemVault.id == 1)
                    .with_for_update()
                )

                if vault is None or vault.balance < topup.amount_gem:
                    result_status = "insufficient"
                else:
                    user = await s.scalar(
                        select(User)
                        .where(User.telegram_id == topup.telegram_id)
                        .with_for_update()
                    )

                    if user is None:
                        result_status = "no_user"
                    else:
                        vault.balance -= topup.amount_gem
                        user.gem_balance += topup.amount_gem
                        topup.status = "approved"

                        s.add(GemLedger(
                            amount=-topup.amount_gem,
                            transaction_type="customer_topup",
                            balance_after=vault.balance,
                            description=f"تأیید شارژ کاربر {topup.telegram_id}"
                        ))

    if result_status == "insufficient":
        return HTMLResponse(
            "<meta charset='utf-8'><p dir='rtl'>موجودی خزانه کافی نیست. ابتدا خزانه را شارژ کن.</p><a href='/vault'>رفتن به خزانه</a>",
            status_code=409
        )

    if result_status == "no_user":
        return HTMLResponse(
            "<meta charset='utf-8'><p dir='rtl'>کاربر در جدول کاربران پیدا نشد؛ شارژ انجام نشد.</p><a href='/topups'>بازگشت</a>",
            status_code=404
        )

    return RedirectResponse("/topups", status_code=303)


@app.post("/topups/{topup_id}/reject")
async def reject_topup(request: Request, topup_id: int):
    if not logged_in(request):
        return RedirectResponse("/login", status_code=303)

    async with Session() as s:
        topup = await s.get(GemTopup, topup_id)

        if topup and topup.status == "pending":
            topup.status = "rejected"
            await s.commit()

    return RedirectResponse("/topups", status_code=303)


# ---------------- ORDERS ----------------

@app.get("/orders", response_class=HTMLResponse)
async def orders_page(request: Request):
    if not logged_in(request):
        return RedirectResponse("/login", status_code=303)

    async with Session() as s:
        rows = (
            await s.execute(
                select(Order).order_by(Order.id.desc()).limit(200)
            )
        ).scalars().all()

    trs = "".join(
        f"""
        <tr>
            <td>#{r.id}</td>
            <td>{e(r.telegram_id)}</td>
            <td>{e(r.product_type)}</td>
            <td>{e(r.description)[:100]}</td>
            <td>{money(r.amount_gem)} جم</td>
            <td>{money(r.amount_toman)} تومان</td>
            <td><span class="badge {e(r.status)}">{e(status_label(r.status))}</span></td>
            <td>
                <form method="post" action="/orders/{r.id}/update">
                    <select class="input" name="status">
                        <option value="pending" {"selected" if r.status == "pending" else ""}>در انتظار</option>
                        <option value="approved" {"selected" if r.status == "approved" else ""}>تأیید شده</option>
                        <option value="completed" {"selected" if r.status == "completed" else ""}>تکمیل شده</option>
                        <option value="rejected" {"selected" if r.status == "rejected" else ""}>رد شده</option>
                    </select>
                    <textarea class="input" name="description" rows="2" placeholder="توضیحات / کانفیگ جدید">{e(r.description)}</textarea>
                    <button class="btn small">ذخیره</button>
                </form>
            </td>
        </tr>
        """
        for r in rows
    ) or '<tr><td colspan="8" class="empty">سفارشی وجود ندارد.</td></tr>'

    content = f"""
    <section class="panel">
        <div class="panel-head">
            <div class="panel-title">مدیریت سفارش‌ها</div>
        </div>
        <div class="table-wrap">
            <table>
                <thead>
                    <tr>
                        <th>شناسه</th><th>کاربر</th><th>نوع</th>
                        <th>توضیحات</th><th>جم</th><th>تومان</th>
                        <th>وضعیت</th><th>ویرایش</th>
                    </tr>
                </thead>
                <tbody>{trs}</tbody>
            </table>
        </div>
    </section>
    """

    return layout(content, "orders")


@app.post("/orders/{order_id}/update")
async def update_order(
    request: Request,
    order_id: int,
    status: str = Form(...),
    description: str = Form("")
):
    if not logged_in(request):
        return RedirectResponse("/login", status_code=303)

    allowed = {"pending", "approved", "completed", "rejected"}

    if status not in allowed:
        return RedirectResponse("/orders", status_code=303)

    async with Session() as s:
        order = await s.get(Order, order_id)

        if order:
            order.status = status
            order.description = description.strip()
            await s.commit()

    return RedirectResponse("/orders", status_code=303)


# ---------------- USERS ----------------

@app.get("/users", response_class=HTMLResponse)
async def users_page(request: Request, q: str = ""):
    if not logged_in(request):
        return RedirectResponse("/login", status_code=303)

    async with Session() as s:
        query = select(User).order_by(User.id.desc()).limit(200)

        if q.strip() and q.strip().isdigit():
            query = select(User).where(
                User.telegram_id == int(q.strip())
            )

        rows = (await s.execute(query)).scalars().all()

    trs = "".join(
        f"""
        <tr>
            <td>#{u.id}</td>
            <td>{e(u.telegram_id)}</td>
            <td>{'@' + e(u.username) if u.username else '—'}</td>
            <td>{money(u.gem_balance)} 💎</td>
        </tr>
        """
        for u in rows
    ) or '<tr><td colspan="4" class="empty">کاربری پیدا نشد.</td></tr>'

    content = f"""
    <section class="panel">
        <div class="panel-head">
            <div class="panel-title">کاربران فروشگاه</div>
            <form method="get" action="/users">
                <input class="input search" name="q" value="{e(q)}"
                       placeholder="جستجو با شناسه تلگرام">
            </form>
        </div>
        <div class="table-wrap">
            <table>
                <thead>
                    <tr>
                        <th>شناسه</th><th>شناسه تلگرام</th>
                        <th>نام کاربری</th><th>موجودی جم</th>
                    </tr>
                </thead>
                <tbody>{trs}</tbody>
            </table>
        </div>
    </section>
    """

    return layout(content, "users")
