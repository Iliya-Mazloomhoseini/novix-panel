import asyncio
import json
import mimetypes
import urllib.error
import urllib.request

from app.config import settings

MAX_FILE_BYTES = 20 * 1024 * 1024


class TelegramError(Exception):
    pass


def _scrub(text: str) -> str:
    token = settings.bot_token

    if token:
        text = text.replace(token, "***")

    return text


def _call(method: str, payload: dict):
    if not settings.bot_token:
        raise TelegramError("BOT_TOKEN در تنظیمات پنل ثبت نشده است.")

    request = urllib.request.Request(
        f"https://api.telegram.org/bot{settings.bot_token}/{method}",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=25) as response:
            result = json.loads(response.read().decode("utf-8"))

    except urllib.error.HTTPError as exc:
        try:
            body = json.loads(exc.read().decode("utf-8"))
            detail = body.get("description", str(exc))
        except Exception:
            detail = str(exc)

        raise TelegramError(_scrub(detail)) from None

    except Exception as exc:
        raise TelegramError(
            _scrub(f"ارتباط با تلگرام برقرار نشد: {exc}")
        ) from None

    if not result.get("ok"):
        raise TelegramError(
            _scrub(result.get("description", "خطای ناشناخته‌ی تلگرام"))
        )

    return result.get("result")


async def send_message(chat_id: int, text: str):
    await asyncio.to_thread(
        _call,
        "sendMessage",
        {
            "chat_id": int(chat_id),
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        },
    )


async def clear_admin_buttons(message_id):
    """Remove the buttons from the receipt message in the admin chat."""
    if not settings.admin_id or not message_id:
        return

    try:
        await asyncio.to_thread(
            _call,
            "editMessageReplyMarkup",
            {
                "chat_id": settings.admin_id,
                "message_id": int(message_id),
                "reply_markup": {"inline_keyboard": []},
            },
        )
    except TelegramError:
        pass


def _download(file_id: str):
    info = _call("getFile", {"file_id": file_id})
    path = (info or {}).get("file_path")

    if not path:
        raise TelegramError("تلگرام مسیر فایل را برنگرداند.")

    url = f"https://api.telegram.org/file/bot{settings.bot_token}/{path}"

    try:
        with urllib.request.urlopen(url, timeout=40) as response:
            data = response.read(MAX_FILE_BYTES + 1)
    except Exception as exc:
        raise TelegramError(
            _scrub(f"دانلود فیش ناموفق بود: {exc}")
        ) from None

    if len(data) > MAX_FILE_BYTES:
        raise TelegramError("حجم فایل بیش از حد مجاز است.")

    content_type = mimetypes.guess_type(path)[0] or "image/jpeg"

    if not content_type.startswith("image/"):
        content_type = "application/octet-stream"

    return data, content_type


async def download_file(file_id: str):
    return await asyncio.to_thread(_download, file_id)