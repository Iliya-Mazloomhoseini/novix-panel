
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

    sidebar = """
    <aside class="sidebar">
        <div class="brand">
            <div class="brand-logo">N</div>
            <div>
                <div class="brand-name">NO-VIX</div>
                <div class="brand-sub">ADMIN CONTROL PANEL</div>
            </div>
        </div>

        <div class="nav-title">مدیریت اصلی</div>
        <a href="/" class="nav-link"><span>▦</span> داشبورد</a>
        <a href="/products" class="nav-link"><span>◈</span> مدیریت محصولات</a>
        <a href="/vault" class="nav-link"><span>◆</span> خزانه جم</a>
        <a href="/topups" class="nav-link"><span>◇</span> شارژهای جم</a>
        <a href="/orders" class="nav-link"><span>▤</span> سفارش‌ها</a>
        <a href="/users" class="nav-link"><span>♙</span> کاربران</a>

        <div class="sidebar-bottom">
            <div class="admin-status">
                <span class="online-dot"></span>
                سیستم فعال است
            </div>
            <a href="/logout" class="nav-link logout">
                <span>↪</span> خروج از پنل
            </a>
        </div>
    </aside>
    """ if logged_in else ""

    return f"""
    <!DOCTYPE html>
    <html lang="fa" dir="rtl">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1">
        <title>{e(title)} | NO-VIX</title>

        <link rel="preconnect" href="https://fonts.googleapis.com">
        <link href="https://fonts.googleapis.com/css2?family=Vazirmatn:wght@300;400;500;600;700;800;900&display=swap" rel="stylesheet">

        <style>
            :root {{
                --bg: #090812;
                --panel: #151322;
                --panel2: #1d1930;
                --border: #302844;
                --purple: #9561ff;
                --pink: #f45bb5;
                --text: #f8f5ff;
                --muted: #a49ab8;
                --green: #39d6a0;
                --red: #ff6685;
            }}

            * {{ box-sizing: border-box; }}

            body {{
                margin: 0;
                min-height: 100vh;
                background:
                    radial-gradient(ellipse at 5% 5%, #48206a55, transparent 35%),
                    radial-gradient(ellipse at 95% 95%, #591b5140, transparent 35%),
                    var(--bg);
                color: var(--text);
                font-family: 'Vazirmatn', sans-serif;
                font-size: 14px;
                line-height: 1.9;
            }}

            a {{ color: inherit; text-decoration: none; }}

            .sidebar {{
                position: fixed;
                right: 0;
                top: 0;
                bottom: 0;
                width: 265px;
                padding: 27px 18px;
                background: #100e1bf5;
                border-left: 1px solid var(--border);
                display: flex;
                flex-direction: column;
                z-index: 20;
                box-shadow: -15px 0 50px #0004;
            }}

            .brand {{
                display: flex;
                align-items: center;
                gap: 13px;
                padding: 5px 8px 27px;
                border-bottom: 1px solid var(--border);
                margin-bottom: 27px;
            }}

            .brand-logo {{
                width: 49px;
                height: 49px;
                display: grid;
                place-items: center;
                border-radius: 15px;
                background: linear-gradient(135deg, var(--purple), var(--pink));
                color: white;
                font-size: 26px;
                font-weight: 900;
                box-shadow: 0 0 25px #a34dca55;
            }}

            .brand-name {{
                font-size: 22px;
                font-weight: 900;
                letter-spacing: 1px;
                background: linear-gradient(90deg, #b995ff, #ff80ce);
                -webkit-background-clip: text;
                background-clip: text;
                color: transparent;
            }}

            .brand-sub {{
                font-size: 9px;
                color: var(--muted);
                letter-spacing: 1.5px;
            }}

            .nav-title {{
                color: #766b8d;
                font-size: 11px;
                padding: 0 13px 12px;
            }}

            .nav-link {{
                display: flex;
                align-items: center;
                gap: 13px;
                padding: 13px 14px;
                margin: 4px 0;
                border: 1px solid transparent;
                border-radius: 12px;
                color: #c5bad6;
                font-size: 13px;
                transition: .2s;
            }}

            .nav-link span {{
                width: 23px;
                text-align: center;
                color: #b18bff;
                font-size: 19px;
            }}

            .nav-link:hover {{
                color: white;
                background: linear-gradient(90deg, #925cff2b, #f45bb51c);
                border-color: #925cff55;
                transform: translateX(-3px);
            }}

            .sidebar-bottom {{ margin-top: auto; }}

            .admin-status {{
                padding: 12px;
                background: #1c1929;
                border: 1px solid var(--border);
                border-radius: 12px;
                color: #c7bdd6;
                font-size: 11px;
                margin-bottom: 10px;
            }}

            .online-dot {{
                display: inline-block;
                width: 8px;
                height: 8px;
                border-radius: 50%;
                background: var(--green);
                margin-left: 8px;
                box-shadow: 0 0 12px var(--green);
            }}

            .logout, .logout span {{ color: #ff829e; }}

            .main {{
                margin-right: 265px;
                padding: 38px;
                max-width: 1700px;
                min-height: 100vh;
            }}

            h1 {{
                font-size: 27px;
                font-weight: 900;
                margin: 0 0 28px;
                padding-bottom: 17px;
                border-bottom: 1px solid var(--border);
            }}

            h2 {{
                font-size: 18px;
                font-weight: 800;
                margin: 0 0 20px;
                color: #d9c4ff;
            }}

            h3 {{
                font-size: 15px;
                color: #d7c7f0;
            }}

            p {{
                color: #c9c0d8;
                line-height: 2;
                margin: 10px 0;
            }}

            strong {{ color: #fff; }}

            .muted {{
                color: var(--muted);
                font-size: 12px;
            }}

            .card {{
                background: linear-gradient(145deg, #1d1930, #141221);
                border: 1px solid var(--border);
                border-radius: 18px;
                padding: 25px;
                margin: 0 0 22px;
                box-shadow: 0 15px 40px #0003;
            }}

            .grid {{
                display: grid;
                grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
                gap: 18px;
                margin-bottom: 25px;
            }}

            .grid .card {{
                margin: 0;
                position: relative;
                overflow: hidden;
            }}

            .stat {{
                font-size: 29px;
                font-weight: 900;
                color: #c39aff;
                margin-top: 10px;
            }}

            label {{
                display: block;
                color: #d6c9e8;
                font-weight: 700;
                font-size: 13px;
                margin: 14px 0 5px;
            }}

            input, select, textarea {{
                display: block;
                width: 100%;
                background: #0e0c18;
                color: white;
                border: 1px solid #403353;
                border-radius: 11px;
                padding: 13px 15px;
                margin: 7px 0 18px;
                outline: none;
                font-family: inherit;
                font-size: 13px;
                transition: .2s;
            }}

            input:focus, select:focus, textarea:focus {{
                border-color: var(--purple);
                box-shadow: 0 0 0 3px #9561ff25;
            }}

            textarea {{
                min-height: 150px;
                resize: vertical;
            }}

            select option {{
                background: #171326;
                color: white;
            }}

            .btn, button {{
                display: inline-block;
                border: 0;
                border-radius: 10px;
                padding: 12px 19px;
                background: linear-gradient(110deg, #8752f5, #dc50ad);
                color: white;
                font-family: inherit;
                font-size: 12px;
                font-weight: 800;
                cursor: pointer;
                margin: 5px 3px;
                transition: .2s;
                box-shadow: 0 5px 18px #925cff30;
            }}

            .btn:hover, button:hover {{
                transform: translateY(-2px);
                filter: brightness(1.13);
            }}

            .btn.secondary {{
                background: #342b47;
                box-shadow: none;
            }}

            .btn.danger {{
                background: linear-gradient(110deg, #a93655, #e34f75);
            }}

            .btn.success {{
                background: linear-gradient(110deg, #168b70, #30c99a);
            }}

            table {{
                width: 100%;
                border-collapse: collapse;
                min-width: 650px;
            }}

            th, td {{
                padding: 14px 13px;
                border-bottom: 1px solid #302844;
                text-align: right;
                font-size: 12px;
            }}

            th {{
                background: #29213b;
                color: #d0aaff;
                font-weight: 800;
            }}

            td {{ color: #ded6e9; }}

            tr:hover td {{ background: #ffffff07; }}

            .table-wrap {{
                width: 100%;
                overflow-x: auto;
                border: 1px solid var(--border);
                border-radius: 13px;
            }}

            .tag {{
                display: inline-block;
                padding: 5px 11px;
                border-radius: 8px;
                background: #925cff20;
                border: 1px solid #925cff55;
                color: #d4b8ff;
                font-size: 11px;
            }}

            .notice {{
                padding: 16px 19px;
                background: #925cff16;
                border: 1px solid #925cff55;
                border-radius: 13px;
                margin-bottom: 20px;
                color: #e0d0f7;
            }}

            .form-grid {{
                display: grid;
                grid-template-columns: repeat(2, minmax(0, 1fr));
                gap: 15px;
            }}

            form {{ margin: 0; }}

            hr {{
                border: 0;
                border-top: 1px solid var(--border);
                margin: 22px 0;
            }}

            @media(max-width: 850px) {{
                .sidebar {{
                    position: relative;
                    width: 100%;
                    height: auto;
                    padding: 15px;
                }}

                .brand {{
                    margin-bottom: 13px;
                    padding-bottom: 15px;
                }}

                .nav-title {{ display: none; }}

                .nav-link {{
                    display: inline-flex;
                    padding: 9px 10px;
                    margin: 3px;
                    font-size: 11px;
                }}

                .sidebar-bottom {{ margin-top: 12px; }}

                .main {{
                    margin: 0;
                    padding: 22px 14px;
                }}

                h1 {{ font-size: 22px; }}

                .form-grid {{ grid-template-columns: 1fr; }}
            }}

            @media(max-width: 480px) {{
                .card {{ padding: 17px; }}
                .grid {{ grid-template-columns: 1fr; }}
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

    logged_in = request.session.get("logged_in") is True

    if logged_in:
        sidebar = """
        <aside class="sidebar">
            <div class="brand">
                <div class="brand-logo">N</div>
                <div>
                    <div class="brand-name">NO-VIX</div>
                    <div class="brand-sub">ADMIN CONTROL PANEL</div>
                </div>
            </div>

            <div class="nav-title">مدیریت اصلی</div>
            <a href="/" class="nav-link">
                <span>▦</span> داشبورد
            </a>
            <a href="/products" class="nav-link">
                <span>◈</span> مدیریت محصولات
            </a>
            <a href="/vault" class="nav-link">
                <span>◆</span> خزانه جم
            </a>
            <a href="/topups" class="nav-link">
                <span>◇</span> شارژهای جم
            </a>
            <a href="/orders" class="nav-link">
                <span>▤</span> سفارش‌ها
            </a>
            <a href="/users" class="nav-link">
                <span>♙</span> کاربران
            </a>

            <div class="sidebar-bottom">
                <div class="admin-status">
                    <span class="online-dot"></span>
                    سیستم فعال است
                </div>
                <a href="/logout" class="nav-link logout">
                    <span>↪</span> خروج از پنل
                </a>
            </div>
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
        <link href="https://fonts.googleapis.com/css2?family=Vazirmatn:wght@300;400;500;600;700;800;900&display=swap" rel="stylesheet">

        <style>
            :root {{
                --bg: #0b0913;
                --panel: #151121;
                --panel2: #1b1629;
                --border: #30243f;
                --purple: #925cff;
                --pink: #f45bb5;
                --text: #f7f2ff;
                --muted: #9c91b1;
                --green: #39d6a0;
                --red: #ff6685;
            }}

            * {{
                box-sizing: border-box;
            }}

            body {{
                margin: 0;
                min-height: 100vh;
                background:
                    radial-gradient(ellipse at 10% 0%, #27163b 0%, transparent 35%),
                    radial-gradient(ellipse at 90% 100%, #24122e 0%, transparent 35%),
                    var(--bg);
                color: var(--text);
                font-family: Vazirmatn, sans-serif;
            }}

            a {{
                color: inherit;
                text-decoration: none;
            }}

            button, input, select, textarea {{
                font-family: inherit;
            }}

            .sidebar {{
                position: fixed;
                right: 0;
                top: 0;
                bottom: 0;
                width: 255px;
                padding: 28px 18px;
                background: rgba(18, 14, 29, .96);
                border-left: 1px solid var(--border);
                display: flex;
                flex-direction: column;
                z-index: 10;
                backdrop-filter: blur(20px);
            }}

            .brand {{
                display: flex;
                align-items: center;
                gap: 13px;
                padding: 5px 8px 30px;
                border-bottom: 1px solid var(--border);
                margin-bottom: 28px;
            }}

            .brand-logo {{
                width: 46px;
                height: 46px;
                display: grid;
                place-items: center;
                border-radius: 15px;
                background: linear-gradient(135deg, var(--purple), var(--pink));
                color: white;
                font-size: 25px;
                font-weight: 900;
                box-shadow: 0 0 25px #a34dca55;
            }}

            .brand-name {{
                font-size: 21px;
                font-weight: 900;
                letter-spacing: 1px;
                background: linear-gradient(90deg, #b48aff, #ff75c7);
                -webkit-background-clip: text;
                background-clip: text;
                color: transparent;
            }}

            .brand-sub {{
                font-size: 9px;
                color: var(--muted);
                letter-spacing: 1.5px;
                margin-top: 2px;
            }}

            .nav-title {{
                font-size: 11px;
                color: #716583;
                padding: 0 13px 12px;
            }}

            .nav-link {{
                display: flex;
                align-items: center;
                gap: 13px;
                padding: 13px 15px;
                margin: 4px 0;
                border-radius: 12px;
                color: #bdb1d0;
                font-size: 13px;
                transition: .2s ease;
                border: 1px solid transparent;
            }}

            .nav-link span {{
                font-size: 19px;
                width: 22px;
                text-align: center;
                color: #a88bce;
            }}

            .nav-link:hover {{
                color: white;
                background: linear-gradient(90deg, #925cff22, #f45bb511);
                border-color: #925cff33;
                transform: translateX(-3px);
            }}

            .sidebar-bottom {{
                margin-top: auto;
            }}

            .admin-status {{
                padding: 13px;
                background: #1c1829;
                border: 1px solid var(--border);
                border-radius: 12px;
                color: #bdb1d0;
                font-size: 11px;
                margin-bottom: 12px;
            }}

            .online-dot {{
                display: inline-block;
                width: 7px;
                height: 7px;
                border-radius: 50%;
                background: var(--green);
                margin-left: 7px;
                box-shadow: 0 0 10px var(--green);
            }}

            .logout {{
                color: #ff829e;
            }}

            .logout span {{
                color: #ff829e;
            }}

            .main {{
                margin-right: 255px;
                padding: 35px;
                max-width: 1650px;
            }}

            h1 {{
                font-size: 27px;
                font-weight: 800;
                margin: 0 0 27px;
                letter-spacing: -.5px;
            }}

            h2 {{
                font-size: 17px;
                font-weight: 700;
                margin: 0 0 20px;
            }}

            p {{
                line-height: 1.9;
            }}

            .muted {{
                color: var(--muted);
                font-size: 13px;
            }}

            .grid {{
                display: grid;
                grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
                gap: 18px;
                margin-bottom: 27px;
            }}

            .card {{
                position: relative;
                background: linear-gradient(145deg, #1d172c, #151120);
                border: 1px solid var(--border);
                border-radius: 19px;
                padding: 23px;
                margin-bottom: 20px;
                box-shadow: 0 12px 35px #00000020;
                overflow: hidden;
            }}

            .grid .card::after {{
                content: "";
                position: absolute;
                width: 100px;
                height: 100px;
                left: -40px;
                top: -40px;
                background: #a45bff15;
                filter: blur(25px);
                border-radius: 50%;
            }}

            .stat {{
                font-size: 29px;
                font-weight: 900;
                margin-top: 12px;
                background: linear-gradient(90deg, #b78aff, #ff7bc5);
                -webkit-background-clip: text;
                background-clip: text;
                color: transparent;
            }}

            .btn {{
                display: inline-block;
                border: 0;
                border-radius: 10px;
                padding: 11px 17px;
                background: linear-gradient(110deg, #925cff, #d94eae);
                color: white;
                font-size: 12px;
                font-weight: 700;
                cursor: pointer;
                margin: 3px;
                transition: .2s;
                box-shadow: 0 5px 15px #925cff22;
            }}

            .btn:hover {{
                transform: translateY(-2px);
                box-shadow: 0 8px 20px #925cff44;
                filter: brightness(1.1);
            }}

            .btn.secondary {{
                background: #332744;
                color: #e2d4f5;
                box-shadow: none;
            }}

            .btn.danger {{
                background: linear-gradient(110deg, #a93655, #e34f75);
                box-shadow: none;
            }}

            .btn.success {{
                background: linear-gradient(110deg, #168b70, #30c99a);
                box-shadow: none;
            }}

            input, select, textarea {{
                width: 100%;
                background: #100d1b;
                color: white;
                border: 1px solid #3a2d4e;
                border-radius: 11px;
                padding: 13px 14px;
                margin: 8px 0 18px;
                outline: none;
                font-size: 13px;
                transition: .2s;
            }}

            input:focus, select:focus, textarea:focus {{
                border-color: var(--purple);
                box-shadow: 0 0 0 3px #925cff20;
            }}

            input::placeholder, textarea::placeholder {{
                color: #766b88;
            }}

            textarea {{
                min-height: 130px;
                resize: vertical;
            }}

            label {{
                display: block;
                color: #c9bddb;
                font-size: 12px;
                font-weight: 600;
            }}

            table {{
                width: 100%;
                border-collapse: collapse;
                min-width: 650px;
            }}

            th, td {{
                padding: 15px 12px;
                border-bottom: 1px solid #30243f;
                text-align: right;
                font-size: 12px;
            }}

            th {{
                color: #c18bff;
                font-weight: 700;
                background: #211a30;
            }}

            tr:last-child td {{
                border-bottom: 0;
            }}

            tbody tr:hover, table tr:not(:first-child):hover {{
                background: #ffffff05;
            }}

            .table-wrap {{
                overflow-x: auto;
                border-radius: 12px;
            }}

            .tag {{
                display: inline-block;
                padding: 6px 11px;
                border-radius: 8px;
                background: #925cff20;
                border: 1px solid #925cff35;
                color: #d3b5ff;
                font-size: 11px;
            }}

            .notice {{
                padding: 15px 18px;
                background: #925cff12;
                border: 1px solid #925cff44;
                border-radius: 12px;
                margin-bottom: 18px;
                color: #d9c8f2;
                font-size: 13px;
                line-height: 2;
            }}

            .form-grid {{
                display: grid;
                grid-template-columns: repeat(2, minmax(0, 1fr));
                gap: 14px;
            }}

            form {{
                margin: 0;
            }}

            @media(max-width: 850px) {{
                .sidebar {{
                    position: relative;
                    width: 100%;
                    height: auto;
                    padding: 15px;
                    display: block;
                }}

                .brand {{
                    margin-bottom: 15px;
                    padding-bottom: 15px;
                }}

                .nav-title {{
                    display: none;
                }}

                .sidebar a {{
                    display: inline-flex;
                    padding: 9px 11px;
                    margin: 3px;
                    font-size: 11px;
                }}

                .sidebar-bottom {{
                    margin-top: 12px;
                }}

                .admin-status {{
                    display: inline-block;
                }}

                .main {{
                    margin: 0;
                    padding: 20px 14px;
                }}

                h1 {{
                    font-size: 22px;
                }}

                .form-grid {{
                    grid-template-columns: 1fr;
                }}

                .grid {{
                    grid-template-columns: repeat(2, minmax(0, 1fr));
                    gap: 10px;
                }}

                .card {{
                    padding: 16px;
                }}

                .stat {{
                    font-size: 23px;
                }}
            }}

            @media(max-width: 420px) {{
                .grid {{
                    grid-template-columns: 1fr;
                }}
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

    status_names = {
        "pending": "در انتظار",
        "pending_delivery": "در انتظار تحویل",
        "awaiting_service": "در انتظار سرویس",
        "approved": "تأیید شده",
        "completed": "تکمیل شده",
        "rejected": "رد شده",
        "cancelled": "لغو شده",
    }

    status_colors = {
        "pending": "yellow",
        "pending_delivery": "purple",
        "awaiting_service": "blue",
        "approved": "green",
        "completed": "green",
        "rejected": "red",
        "cancelled": "red",
    }

    status_name = status_names.get(order.status, order.status)
    status_color = status_colors.get(order.status, "purple")

    receipt = (
        f'<a class="od-receipt" href="/receipts/order/{order.id}">'
        '↗ مشاهده فیش پرداخت</a>'
        if order.receipt_file_id
        else '<span class="od-no-receipt">فیشی برای این سفارش ثبت نشده است</span>'
    )

    content = f"""
    <style>
        .order-page {{
            max-width: 1200px;
            margin: auto;
        }}

        .order-heading {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            gap: 15px;
            flex-wrap: wrap;
            margin-bottom: 25px;
        }}

        .order-heading h1 {{
            margin: 0;
            padding: 0;
            border: 0;
            font-size: 27px;
        }}

        .order-subtitle {{
            color: #9489a9;
            font-size: 12px;
            margin-top: 5px;
        }}

        .od-status {{
            display: inline-flex;
            align-items: center;
            gap: 8px;
            padding: 9px 16px;
            border-radius: 30px;
            font-size: 12px;
            font-weight: 800;
            border: 1px solid;
        }}

        .od-status.green {{
            color: #50e0ae;
            background: #39d6a015;
            border-color: #39d6a044;
        }}

        .od-status.red {{
            color: #ff829c;
            background: #ff668515;
            border-color: #ff668544;
        }}

        .od-status.yellow {{
            color: #f5ca6b;
            background: #f5ca6b15;
            border-color: #f5ca6b44;
        }}

        .od-status.purple {{
            color: #c3a0ff;
            background: #9561ff18;
            border-color: #9561ff55;
        }}

        .od-status.blue {{
            color: #83c8ff;
            background: #399fff15;
            border-color: #399fff44;
        }}

        .od-panel {{
            background: linear-gradient(145deg, #1d1930, #141221);
            border: 1px solid #342944;
            border-radius: 21px;
            padding: 25px;
            margin-bottom: 22px;
            box-shadow: 0 15px 40px #0003;
        }}

        .od-panel-title {{
            display: flex;
            align-items: center;
            gap: 12px;
            margin-bottom: 23px;
        }}

        .od-panel-icon {{
            width: 43px;
            height: 43px;
            display: grid;
            place-items: center;
            border-radius: 13px;
            background: linear-gradient(135deg, #9561ff33, #f45bb522);
            border: 1px solid #9561ff44;
            font-size: 19px;
        }}

        .od-panel-title h2 {{
            margin: 0;
            font-size: 16px;
            color: #f3eaff;
        }}

        .od-panel-title small {{
            color: #9286a7;
            font-size: 11px;
        }}

        .od-grid {{
            display: grid;
            grid-template-columns: repeat(4, minmax(0, 1fr));
            gap: 13px;
        }}

        .od-info {{
            background: #100e1c;
            border: 1px solid #302642;
            border-radius: 15px;
            padding: 17px;
            min-width: 0;
            transition: .2s;
        }}

        .od-info:hover {{
            border-color: #9561ff88;
            transform: translateY(-2px);
        }}

        .od-info-label {{
            color: #9488a9;
            font-size: 11px;
            margin-bottom: 8px;
        }}

        .od-info-value {{
            color: #f7f2ff;
            font-size: 14px;
            font-weight: 800;
            overflow-wrap: anywhere;
        }}

        .od-info-value.price {{
            color: #c4a0ff;
            font-size: 19px;
        }}

        .od-extra {{
            display: grid;
            grid-template-columns: 1fr 1fr;
            gap: 13px;
            margin-top: 13px;
        }}

        .od-receipt {{
            display: inline-flex;
            padding: 10px 15px;
            border-radius: 10px;
            color: #d3b5ff;
            background: #9561ff18;
            border: 1px solid #9561ff55;
            font-size: 12px;
            font-weight: 700;
        }}

        .od-no-receipt {{
            color: #a69ab8;
            font-size: 12px;
        }}

        .od-delivery-note {{
            background: #9561ff12;
            border: 1px solid #9561ff33;
            border-radius: 13px;
            padding: 14px 17px;
            color: #c8b7e5;
            font-size: 12px;
            line-height: 2;
            margin-bottom: 22px;
        }}

        .od-field-label {{
            display: block;
            color: #e2d5f5;
            font-size: 13px;
            font-weight: 700;
            margin: 15px 0 8px;
        }}

        .od-textarea {{
            width: 100%;
            min-height: 190px;
            background: #0c0a16;
            color: #f7f2ff;
            border: 1px solid #403252;
            border-radius: 14px;
            padding: 17px;
            font-family: inherit;
            font-size: 13px;
            line-height: 2;
            resize: vertical;
            outline: none;
            transition: .2s;
        }}

        .od-textarea:focus {{
            border-color: #a477ff;
            box-shadow: 0 0 0 3px #9561ff20;
        }}

        .od-select {{
            width: 100%;
            background: #0c0a16;
            color: white;
            border: 1px solid #403252;
            border-radius: 13px;
            padding: 14px;
            font-family: inherit;
            font-size: 13px;
            margin-top: 7px;
            outline: none;
        }}

        .od-actions {{
            display: flex;
            gap: 12px;
            flex-wrap: wrap;
            margin-top: 22px;
        }}

        .od-save {{
            border: 0;
            border-radius: 12px;
            padding: 13px 25px;
            background: linear-gradient(110deg, #8955f5, #dc50ad);
            color: white;
            font-family: inherit;
            font-weight: 800;
            font-size: 13px;
            cursor: pointer;
            box-shadow: 0 7px 22px #925cff35;
        }}

        .od-back {{
            display: inline-flex;
            align-items: center;
            justify-content: center;
            padding: 12px 22px;
            border-radius: 12px;
            background: #30263f;
            color: #e5d9f5;
            font-size: 12px;
            font-weight: 700;
        }}

        @media(max-width: 950px) {{
            .od-grid {{
                grid-template-columns: repeat(2, minmax(0, 1fr));
            }}
        }}

        @media(max-width: 520px) {{
            .od-panel {{
                padding: 17px;
            }}

            .od-grid, .od-extra {{
                grid-template-columns: 1fr 1fr;
                gap: 9px;
            }}

            .od-info {{
                padding: 13px;
            }}

            .od-info-value {{
                font-size: 12px;
            }}

            .order-heading h1 {{
                font-size: 21px;
            }}

            .od-actions > * {{
                flex: 1;
                text-align: center;
            }}
        }}
    </style>

    <div class="order-page">

        <div class="order-heading">
            <div>
                <h1>سفارش #{order.id}</h1>
                <div class="order-subtitle">
                    مدیریت و بررسی جزئیات سفارش مشتری
                </div>
            </div>

            <div class="od-status {status_color}">
                ● {e(status_name)}
            </div>
        </div>

        <section class="od-panel">
            <div class="od-panel-title">
                <div class="od-panel-icon">◈</div>
                <div>
                    <h2>اطلاعات سفارش</h2>
                    <small>مشخصات و جزئیات خرید مشتری</small>
                </div>
            </div>

            <div class="od-grid">
                <div class="od-info">
                    <div class="od-info-label">شناسه تلگرام</div>
                    <div class="od-info-value">{e(order.telegram_id)}</div>
                </div>

                <div class="od-info">
                    <div class="od-info-label">محصول خریداری‌شده</div>
                    <div class="od-info-value">{e(order.product_name)}</div>
                </div>

                <div class="od-info">
                    <div class="od-info-label">نوع محصول</div>
                    <div class="od-info-value">{e(order.product_type)}</div>
                </div>

                <div class="od-info">
                    <div class="od-info-label">مبلغ پرداختی</div>
                    <div class="od-info-value price">{e(gems(order.amount_gem))}</div>
                </div>
            </div>

            <div class="od-extra">
                <div class="od-info">
                    <div class="od-info-label">مبلغ تومانی</div>
                    <div class="od-info-value">{e(money(order.amount_toman))}</div>
                </div>

                <div class="od-info">
                    <div class="od-info-label">گیرنده</div>
                    <div class="od-info-value">{e(order.recipient or '-')}</div>
                </div>

                <div class="od-info">
                    <div class="od-info-label">تاریخ ثبت سفارش</div>
                    <div class="od-info-value">{e(order.created_at)}</div>
                </div>

                <div class="od-info">
                    <div class="od-info-label">مدرک پرداخت</div>
                    <div class="od-info-value">{receipt}</div>
                </div>
            </div>
        </section>

        <section class="od-panel">
            <div class="od-panel-title">
                <div class="od-panel-icon">✦</div>
                <div>
                    <h2>تحویل محصول</h2>
                    <small>ارسال اطلاعات خرید برای مشتری</small>
                </div>
            </div>

            <div class="od-delivery-note">
                اطلاعات VPN یا توضیحات فعال‌سازی تلگرام پرمیوم را وارد کن.
                اطلاعات تحویل با کلید رمزنگاری پنل ذخیره می‌شوند.
                پس از تکمیل سفارش، پیام تحویل برای مشتری ارسال خواهد شد.
            </div>

            <form method="post" action="/orders/{order.id}/update">

                <label class="od-field-label">
                    لینک یا کانفیگ VPN / پیام تحویل به مشتری
                </label>

                <textarea
                    class="od-textarea"
                    name="delivery"
                    placeholder="اطلاعات تحویل مشتری را اینجا وارد کن..."
                >{e(delivery)}</textarea>

                <label class="od-field-label">
                    وضعیت سفارش
                </label>

                <select class="od-select" name="status">
                    <option value="pending" {'selected' if order.status == 'pending' else ''}>در انتظار</option>
                    <option value="pending_delivery" {'selected' if order.status == 'pending_delivery' else ''}>در انتظار تحویل</option>
                    <option value="awaiting_service" {'selected' if order.status == 'awaiting_service' else ''}>در انتظار سرویس</option>
                    <option value="approved" {'selected' if order.status == 'approved' else ''}>تأیید شده</option>
                    <option value="completed" {'selected' if order.status == 'completed' else ''}>تکمیل شده</option>
                    <option value="rejected" {'selected' if order.status == 'rejected' else ''}>رد شده</option>
                    <option value="cancelled" {'selected' if order.status == 'cancelled' else ''}>لغو شده</option>
                </select>

                <div class="od-actions">
                    <button type="submit" class="od-save">
                        ✓ ذخیره و اعمال تغییرات
                    </button>

                    <a href="/orders" class="od-back">
                        بازگشت به سفارش‌ها
                    </a>
                </div>
            </form>
        </section>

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
