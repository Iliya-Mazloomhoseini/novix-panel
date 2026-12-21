from urllib.parse import urlencode

from fastapi.responses import HTMLResponse

from app.config import settings
from app.utils import esc

STATUS_LABELS = {
    "awaiting_receipt": "⏳ منتظر رسید",
    "pending": "🔎 در انتظار بررسی",
    "pending_delivery": "🔎 در انتظار تحویل",
    "completed": "✅ تکمیل‌شده",
    "approved": "✅ تأییدشده",
    "rejected": "❌ ردشده",
    "cancelled": "🚫 لغوشده",
}

TYPE_LABELS = {
    "vpn": "🚀 VPN",
    "national": "🇮🇷 نت ملی",
    "stars": "⭐ استارز",
    "premium": "👑 پرمیوم",
}

NAV = [
    ("/", "dashboard", "داشبورد", "🏠"),
    ("/orders", "orders", "سفارش‌ها", "🧾"),
    ("/products", "products", "محصولات", "📦"),
    ("/users", "users", "کاربران", "👥"),
]

CSS = """
:root{--text:#f3f4ff;--muted:#a6abcb;--glass:rgba(255,255,255,.07);
--line:rgba(255,255,255,.14);--p:#8b5cf6;--k:#ec4899;--g:#22c55e;--r:#ef4444;--y:#f59e0b}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
html{-webkit-text-size-adjust:100%}
body{margin:0;min-height:100vh;color:var(--text);background:#0a0b1a;overflow-x:hidden;
font:14px/1.75 'Vazirmatn',Tahoma,sans-serif}
a{color:inherit;text-decoration:none}
.orb{position:fixed;border-radius:50%;filter:blur(90px);z-index:0;pointer-events:none}
.o1{width:480px;height:480px;background:#7c3aed;top:-140px;right:-120px;opacity:.55}
.o2{width:420px;height:420px;background:#db2777;bottom:-140px;left:-100px;opacity:.4}
.o3{width:340px;height:340px;background:#0891b2;top:38%;left:30%;opacity:.28}
.glass{background:var(--glass);-webkit-backdrop-filter:blur(22px) saturate(150%);
backdrop-filter:blur(22px) saturate(150%);border:1px solid var(--line);
box-shadow:0 10px 40px rgba(0,0,0,.35),inset 0 1px 0 rgba(255,255,255,.1)}
@supports not (backdrop-filter:blur(1px)){.glass{background:rgba(24,26,50,.93)}}
.sidebar{position:fixed;top:14px;bottom:14px;right:14px;width:232px;border-radius:24px;
padding:20px 14px;z-index:20;display:flex;flex-direction:column;gap:4px}
.brand{display:flex;align-items:center;gap:12px;padding:6px 8px 20px;font-size:20px;font-weight:800}
.logo{width:42px;height:42px;border-radius:14px;display:grid;place-items:center;
background:linear-gradient(135deg,var(--p),var(--k));box-shadow:0 6px 20px rgba(139,92,246,.5)}
.nav-link{display:flex;align-items:center;gap:12px;padding:12px 14px;border-radius:14px;
color:var(--muted);transition:.15s;position:relative}
.nav-link:hover,.nav-link.active{color:#fff;background:linear-gradient(110deg,rgba(139,92,246,.3),rgba(236,72,153,.16));
box-shadow:inset 0 0 0 1px rgba(255,255,255,.1)}
.nav-link .ic{font-size:18px}
.pill{background:var(--k);color:#fff;border-radius:99px;font-size:11px;padding:0 8px;margin-right:auto;min-width:22px;text-align:center}
.spacer{flex:1}
.main{margin-right:260px;padding:22px 26px;position:relative;z-index:1;min-width:0}
.topbar{margin-bottom:20px}
.topbar h1{margin:0;font-size:24px}
.muted,.sub{color:var(--muted);font-size:12px}
.sub.warn{color:#fcd34d}
.panel{border-radius:22px;padding:20px;margin-bottom:18px}
.panel h2{margin:0 0 14px;font-size:16px}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:14px;margin-bottom:18px}
.stat{border-radius:20px;padding:18px}
.stat .ic{font-size:24px}
.stat .num{font-size:22px;font-weight:800;margin:4px 0}
.stat .lbl{color:var(--muted);font-size:12px}
.table-wrap{overflow-x:auto}
table{width:100%;border-collapse:collapse}
th,td{padding:12px 10px;text-align:right;border-bottom:1px solid var(--line);font-size:13px;vertical-align:middle}
th{color:var(--muted);font-weight:500;white-space:nowrap}
tr:last-child td{border-bottom:0}
.btn{border:0;border-radius:12px;padding:10px 16px;color:#fff;font:inherit;font-weight:600;cursor:pointer;
background:linear-gradient(120deg,var(--p),var(--k));display:inline-flex;align-items:center;justify-content:center;
gap:6px;box-shadow:0 6px 18px rgba(139,92,246,.35);transition:.15s;white-space:nowrap}
.btn:hover{filter:brightness(1.12);transform:translateY(-1px)}
.btn:disabled{opacity:.45;cursor:not-allowed;transform:none}
.btn.sm{padding:6px 12px;font-size:12px;border-radius:10px}
.btn.green{background:linear-gradient(120deg,#15803d,var(--g));box-shadow:0 6px 18px rgba(34,197,94,.3)}
.btn.red{background:linear-gradient(120deg,#b91c1c,var(--r));box-shadow:0 6px 18px rgba(239,68,68,.3)}
.btn.yellow{background:linear-gradient(120deg,#b45309,var(--y));box-shadow:none}
.btn.gray{background:rgba(255,255,255,.1);box-shadow:none;border:1px solid var(--line)}
.actions{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.actions form{margin:0}
input,select,textarea{width:100%;background:rgba(8,10,28,.55);border:1px solid var(--line);color:#fff;
border-radius:12px;padding:11px 13px;font:inherit;outline:none;margin:6px 0 14px}
input[type=checkbox]{width:18px;height:18px;margin:0;accent-color:var(--p)}
select option{background:#14162e}
textarea{resize:vertical;line-height:1.9}
input:focus,select:focus,textarea:focus{border-color:var(--p);box-shadow:0 0 0 3px rgba(139,92,246,.2)}
label{color:#cfd2ea;font-size:13px}
.code{direction:ltr;text-align:left;font-family:Consolas,monospace;min-height:130px}
.row2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:0 14px}
.filters{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:0 12px;align-items:end}
.filters input,.filters select{margin-bottom:0}
.bulkbar{display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-bottom:12px}
.bulkbar input[type=text]{width:220px;margin:0}
.badge,.tag{display:inline-block;border-radius:99px;padding:2px 11px;font-size:12px;
border:1px solid var(--line);background:rgba(255,255,255,.08);white-space:nowrap}
.st-pending,.st-pending_delivery{color:#fcd34d;background:rgba(245,158,11,.15);border-color:rgba(245,158,11,.35)}
.st-completed,.st-approved{color:#86efac;background:rgba(34,197,94,.15);border-color:rgba(34,197,94,.35)}
.st-rejected,.st-cancelled{color:#fca5a5;background:rgba(239,68,68,.15);border-color:rgba(239,68,68,.35)}
.toast{padding:12px 16px;border-radius:14px;margin-bottom:12px;border:1px solid var(--line);
-webkit-backdrop-filter:blur(18px);backdrop-filter:blur(18px);overflow-wrap:anywhere}
.toast.ok{background:rgba(34,197,94,.16);border-color:rgba(34,197,94,.4);color:#bbf7d0}
.toast.err{background:rgba(239,68,68,.16);border-color:rgba(239,68,68,.4);color:#fecaca}
.toast.warn{background:rgba(245,158,11,.16);border-color:rgba(245,158,11,.4);color:#fde68a}
.empty{text-align:center;padding:34px;color:var(--muted)}
.grid2{display:grid;grid-template-columns:minmax(0,1.1fr) minmax(0,1fr);gap:18px;align-items:start}
.kv{display:flex;justify-content:space-between;gap:14px;padding:9px 0;border-bottom:1px dashed var(--line)}
.kv:last-child{border-bottom:0}
.kv .k{color:var(--muted)}
.kv .v{text-align:left;overflow-wrap:anywhere}
.receipt img{width:100%;max-height:72vh;object-fit:contain;border-radius:16px;background:rgba(0,0,0,.35);display:block}
.pager{display:flex;gap:6px;flex-wrap:wrap;justify-content:center;margin-top:14px}
.pg{padding:7px 13px;border-radius:10px;border:1px solid var(--line);background:rgba(255,255,255,.07)}
.pg.on{background:linear-gradient(120deg,var(--p),var(--k));border-color:transparent}
details summary{cursor:pointer;color:var(--muted);margin-bottom:10px}
.bottombar{display:none}
.login-wrap{min-height:100vh;display:grid;place-items:center;padding:20px;position:relative;z-index:1}
.login-card{width:100%;max-width:400px;padding:30px;border-radius:28px}
@media(max-width:900px){
.sidebar{display:none}
.bottombar{display:flex;position:fixed;bottom:10px;right:10px;left:10px;z-index:30;border-radius:22px;
padding:6px;justify-content:space-around;padding-bottom:calc(6px + env(safe-area-inset-bottom))}
.bottombar .nav-link{flex-direction:column;gap:0;padding:6px 10px;font-size:11px;line-height:1.5;align-items:center}
.bottombar .pill{position:absolute;top:0;left:2px;margin:0}
.main{margin:0;padding:16px 12px 100px}
.topbar h1{font-size:19px}
.grid2{grid-template-columns:1fr}
.row2{grid-template-columns:1fr}
}
@media(max-width:760px){
.panel{padding:15px;border-radius:18px}
.table-wrap{overflow:visible}
.rtable thead{display:none}
.rtable,.rtable tbody,.rtable tr,.rtable td{display:block;width:100%}
.rtable tr{background:rgba(255,255,255,.05);border:1px solid var(--line);border-radius:16px;margin-bottom:12px;padding:6px 14px}
.rtable td{display:flex;justify-content:space-between;align-items:center;gap:14px;border:0;padding:8px 0}
.rtable td::before{content:attr(data-label);color:var(--muted);font-size:12px;flex-shrink:0}
.rtable td[data-label=""]::before{display:none}
.bulkbar input[type=text]{width:100%}
.btn{padding:11px 14px}
}
"""

JS = """
(function(){
var meta=document.querySelector('meta[name=csrf]');
if(meta){document.querySelectorAll('form').forEach(function(f){
if((f.method||'').toLowerCase()==='post'){var i=document.createElement('input');
i.type='hidden';i.name='csrf';i.value=meta.content;f.appendChild(i);}});}
document.querySelectorAll('form[data-confirm]').forEach(function(f){
f.addEventListener('submit',function(e){if(!confirm(f.dataset.confirm))e.preventDefault();});});
document.addEventListener('submit',function(e){if(e.defaultPrevented)return;var f=e.target;
setTimeout(function(){f.querySelectorAll('button').forEach(function(b){b.disabled=true;});},0);});
window.addEventListener('pageshow',function(){document.querySelectorAll('button').forEach(function(b){b.disabled=false;});});
var sa=document.getElementById('selall');
if(sa){sa.addEventListener('change',function(){document.querySelectorAll('.chk').forEach(function(c){c.checked=sa.checked;});});}
document.querySelectorAll('[data-copy]').forEach(function(b){b.addEventListener('click',function(){
if(navigator.clipboard){navigator.clipboard.writeText(b.dataset.copy);}b.textContent='✓ کپی شد';});});
function poll(){fetch('/api/pending',{credentials:'same-origin'}).then(function(r){return r.ok?r.json():null;})
.then(function(d){if(!d)return;document.querySelectorAll('[data-pending]').forEach(function(e){
e.textContent=d.count;e.style.display=d.count?'inline-block':'none';});}).catch(function(){});}
if(meta){poll();setInterval(poll,20000);}
})();
"""

FONT = (
    '<link rel="preconnect" href="https://fonts.googleapis.com">'
    '<link href="https://fonts.googleapis.com/css2?family=Vazirmatn:'
    'wght@400;500;700;800&display=swap" rel="stylesheet">'
)

ORBS = '<div class="orb o1"></div><div class="orb o2"></div><div class="orb o3"></div>'


def badge(status: str) -> str:
    label = STATUS_LABELS.get(status, status)
    return f'<span class="badge st-{esc(status)}">{esc(label)}</span>'


def type_tag(ptype: str) -> str:
    return f'<span class="tag">{esc(TYPE_LABELS.get(ptype, ptype))}</span>'


def table(headers, rows, empty="موردی پیدا نشد."):
    if not rows:
        return f'<div class="empty">{esc(empty)}</div>'

    head = "".join(f"<th>{h}</th>" for h in headers)
    body = ""

    for cells in rows:
        tds = "".join(
            f'<td data-label="{esc(h)}">{c}</td>'
            for h, c in zip(headers, cells)
        )
        body += f"<tr>{tds}</tr>"

    return (
        '<div class="table-wrap"><table class="rtable">'
        f"<thead><tr>{head}</tr></thead><tbody>{body}</tbody>"
        "</table></div>"
    )


def pager(path: str, params: dict, page: int, pages: int) -> str:
    if pages <= 1:
        return ""

    clean = {k: v for k, v in params.items() if v not in ("", None)}

    def link(number, label, cls=""):
        query = urlencode({**clean, "page": number})
        return f'<a class="pg {cls}" href="{path}?{query}">{label}</a>'

    items = []

    if page > 1:
        items.append(link(page - 1, "‹ قبلی"))

    for number in range(max(1, page - 2), min(pages, page + 2) + 1):
        items.append(link(number, str(number), "on" if number == page else ""))

    if page < pages:
        items.append(link(page + 1, "بعدی ›"))

    return '<div class="pager">' + "".join(items) + "</div>"


def _nav(active: str) -> str:
    out = ""

    for href, key, label, icon in NAV:
        cls = "nav-link active" if key == active else "nav-link"
        pill = (
            '<span class="pill" data-pending style="display:none">0</span>'
            if key == "orders"
            else ""
        )
        out += (
            f'<a class="{cls}" href="{href}"><span class="ic">{icon}</span>'
            f'<span class="lb">{label}</span>{pill}</a>'
        )

    return out


def page(request, title: str, active: str, body: str, subtitle: str = ""):
    flashes = request.session.pop("flash", [])
    toasts = "".join(
        f'<div class="toast {esc(kind)}">{esc(message)}</div>'
        for kind, message in flashes
    )
    csrf = esc(request.session.get("csrf", ""))
    brand = esc(settings.brand)
    nav = _nav(active)
    logout = (
        '<a class="nav-link" href="/logout"><span class="ic">🚪</span>'
        '<span class="lb">خروج</span></a>'
    )
    sub = f'<div class="muted">{esc(subtitle)}</div>' if subtitle else ""

    return HTMLResponse(
        f"""<!DOCTYPE html>
<html lang="fa" dir="rtl">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#0a0b1a">
<meta name="csrf" content="{csrf}">
<title>{esc(title)} | {brand}</title>
{FONT}
<style>{CSS}</style>
</head>
<body>
{ORBS}
<aside class="sidebar glass">
<div class="brand"><div class="logo">N</div><span>{brand}</span></div>
{nav}
<div class="spacer"></div>
{logout}
</aside>
<main class="main">
<div class="topbar"><h1>{esc(title)}</h1>{sub}</div>
{toasts}
{body}
</main>
<nav class="bottombar glass">{nav}{logout}</nav>
<script>{JS}</script>
</body>
</html>"""
    )


def login_page(error: str = "", status_code: int = 200):
    brand = esc(settings.brand)
    err = f'<div class="toast err">{esc(error)}</div>' if error else ""

    return HTMLResponse(
        f"""<!DOCTYPE html>
<html lang="fa" dir="rtl">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ورود | {brand}</title>
{FONT}
<style>{CSS}</style>
</head>
<body>
{ORBS}
<div class="login-wrap">
<div class="login-card glass">
<div class="logo" style="margin-bottom:16px;width:54px;height:54px;font-size:24px">N</div>
<h1 style="margin:0 0 4px;font-size:22px">ورود به پنل {brand}</h1>
<p class="muted" style="margin:0 0 18px">اطلاعات مدیر را وارد کن.</p>
{err}
<form method="post" action="/login">
<label>نام کاربری</label>
<input name="username" required autocomplete="username">
<label>رمز عبور</label>
<input name="password" type="password" required autocomplete="current-password">
<button class="btn" style="width:100%" type="submit">ورود</button>
</form>
</div>
</div>
</body>
</html>""",
        status_code=status_code,
    )