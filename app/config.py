import os

from dotenv import load_dotenv

load_dotenv()


def _get(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def _int(name: str, default: int) -> int:
    try:
        return int(_get(name, str(default)))
    except ValueError as exc:
        raise RuntimeError(f"{name} must be an integer") from exc


def _bool(name: str, default: bool) -> bool:
    return _get(name, "1" if default else "0").lower() in (
        "1", "true", "yes", "on",
    )


class Settings:
    panel_username = _get("PANEL_USERNAME", "admin")
    panel_password = _get("PANEL_PASSWORD")
    session_secret = _get("SESSION_SECRET")

    database_url = _get("DATABASE_URL")
    bot_token = _get("BOT_TOKEN") or _get("TELEGRAM_BOT_TOKEN")
    encryption_key = _get("ENCRYPTION_KEY")

    # Optional: lets the panel remove the buttons from the receipt
    # message that the bot sent to the admin.
    admin_id = _int("ADMIN_ID", 0)

    brand = _get("BRAND_NAME", "No-Vix")
    timezone = _get("TIMEZONE", "Asia/Tehran")

    # Set COOKIE_SECURE=0 only for local testing over plain http.
    cookie_secure = _bool("COOKIE_SECURE", True)
    trust_proxy = _bool("TRUST_PROXY", False)
    page_size = max(5, _int("PAGE_SIZE", 25))


settings = Settings()


def validate_settings():
    required = {
        "PANEL_PASSWORD": settings.panel_password,
        "SESSION_SECRET": settings.session_secret,
        "DATABASE_URL": settings.database_url,
        "BOT_TOKEN": settings.bot_token,
        "ENCRYPTION_KEY": settings.encryption_key,
    }
    missing = [name for name, value in required.items() if not value]

    if missing:
        raise RuntimeError(
            "Missing environment settings: " + ", ".join(missing)
        )

    if len(settings.session_secret) < 16:
        raise RuntimeError("SESSION_SECRET must be at least 16 characters")


validate_settings()