import os
from fastapi import FastAPI, Request, Form
from fastapi.responses import HTMLResponse, RedirectResponse
from starlette.middleware.sessions import SessionMiddleware
from sqlalchemy import select, func
from app.db import init_db, Session
from app.models import User, GemTopup, Order

app = FastAPI(title="No-vix Admin")
app.add_middleware(SessionMiddleware, secret_key=os.environ["SESSION_SECRET"], https_only=True)

@app.on_event("startup")
async def startup():
    await init_db()

def page(body: str) -> HTMLResponse:
    return HTMLResponse(f"""<!doctype html><html lang="fa" dir="rtl"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <title>No-vix Admin</title><style>
    body{{font-family:Tahoma,Arial;background:#0b1020;color:#f4f4f5;margin:0;padding:28px}}
    .wrap{{max-width:1000px;margin:auto}}.card{{background:#171d32;border:1px solid #303955;
    border-radius:18px;padding:20px;margin:14px 0}}a{{color:#c4b5fd;margin-left:14px}}
    input,button{{padding:12px;border-radius:10px;border:0;margin:6px}}button{{background:#8b5cf6;color:white}}
    table{{width:100%;border-collapse:collapse}}td,th{{padding:10px;border-bottom:1px solid #303955;text-align:right}}
    </style><div class="wrap"><h1>No-vix | پنل مدیریت</h1>{body}</div></html>""")

def require_login(request: Request):
    return request.session.get("logged_in") is True

@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    if not require_login(request):
        return page('<div class="card"><h2>ورود مدیر</h2><form method="post" action="/login"><input name="username" placeholder="نام کاربری"><input name="password" type="password" placeholder="رمز عبور"><button>ورود</button></form></div>')
    async with Session() as s:
        users = await s.scalar(select(func.count()).select_from(User)) or 0
        topups = await s.scalar(select(func.count()).select_from(GemTopup).where(GemTopup.status=="pending")) or 0
        orders = await s.scalar(select(func.count()).select_from(Order).where(Order.status=="pending")) or 0
    return page(f'<div class="card"><h2>داشبورد</h2><p>کاربران: {users}</p><p>شارژهای جم در انتظار: {topups}</p><p>سفارش‌های در انتظار: {orders}</p><a href="/topups">شارژهای جم</a><a href="/orders">سفارش‌ها</a><a href="/logout">خروج</a></div>')

@app.post("/login")
async def login(request: Request, username: str=Form(...), password: str=Form(...)):
    if username == os.environ["PANEL_USERNAME"] and password == os.environ["PANEL_PASSWORD"]:
        request.session["logged_in"] = True
        return RedirectResponse("/", status_code=303)
    return page('<div class="card">اطلاعات ورود اشتباه است. <a href="/">بازگشت</a></div>')

@app.get("/logout")
async def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/", status_code=303)

@app.get("/topups", response_class=HTMLResponse)
async def topups(request: Request):
    if not require_login(request): return RedirectResponse("/", status_code=303)
    async with Session() as s:
        rows = (await s.execute(select(GemTopup).order_by(GemTopup.id.desc()).limit(100))).scalars().all()
    trs = "".join(f"<tr><td>{r.id}</td><td>{r.telegram_id}</td><td>{r.amount_gem}</td><td>{r.amount_toman:,}</td><td>{r.status}</td></tr>" for r in rows)
    return page(f'<div class="card"><a href="/">داشبورد</a><h2>شارژهای جم</h2><table><tr><th>شناسه</th><th>کاربر</th><th>جم</th><th>تومان</th><th>وضعیت</th></tr>{trs}</table></div>')

@app.get("/orders", response_class=HTMLResponse)
async def orders(request: Request):
    if not require_login(request): return RedirectResponse("/", status_code=303)
    async with Session() as s:
        rows = (await s.execute(select(Order).order_by(Order.id.desc()).limit(100))).scalars().all()
    trs = "".join(f"<tr><td>{r.id}</td><td>{r.telegram_id}</td><td>{r.product_type}</td><td>{r.description}</td><td>{r.status}</td></tr>" for r in rows)
    return page(f'<div class="card"><a href="/">داشبورد</a><h2>سفارش‌ها</h2><table><tr><th>شناسه</th><th>کاربر</th><th>نوع</th><th>توضیحات</th><th>وضعیت</th></tr>{trs}</table></div>')
