import hmac

from cryptography.fernet import Fernet, InvalidToken

from app.config import settings


def _fernet() -> Fernet:
    if not settings.encryption_key:
        raise RuntimeError("ENCRYPTION_KEY در تنظیمات پنل ثبت نشده است.")

    try:
        return Fernet(settings.encryption_key.encode("utf-8"))
    except Exception as exc:
        raise RuntimeError("ENCRYPTION_KEY معتبر نیست.") from exc


def encrypt_config(value: str) -> str:
    if not value or not value.strip():
        raise ValueError("متن خالی قابل ذخیره نیست.")

    return _fernet().encrypt(value.encode("utf-8")).decode("utf-8")


def decrypt_config(value: str) -> str:
    if not value:
        raise ValueError("کانفیگ ذخیره‌شده خالی است.")

    try:
        return _fernet().decrypt(value.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError(
            "رمزگشایی ناموفق بود؛ کلید رمزنگاری پنل با کلید ربات یکی نیست."
        ) from exc


def check_credentials(username: str, password: str) -> bool:
    user_ok = hmac.compare_digest(
        username.encode("utf-8"),
        settings.panel_username.encode("utf-8"),
    )
    pass_ok = hmac.compare_digest(
        password.encode("utf-8"),
        settings.panel_password.encode("utf-8"),
    )
    return user_ok and pass_ok