
import os

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


def normalize_db_url(url: str) -> str:
    if url.startswith("postgres://"):
        return url.replace("postgres://", "postgresql+asyncpg://", 1)

    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+asyncpg://", 1)

    return url


DATABASE_URL = os.environ["DATABASE_URL"]

engine = create_async_engine(
    normalize_db_url(DATABASE_URL),
    pool_pre_ping=True,
)

Session = async_sessionmaker(
    engine,
    expire_on_commit=False,
)


async def init_db():
    from app import models  # noqa: F401

    async with engine.begin() as conn:
        # ساخت جدول‌هایی که وجود ندارند
        await conn.run_sync(Base.metadata.create_all)

        # افزودن ستون‌های تاریخ به جدول سفارش‌های قدیمی
        # این دستور اطلاعات قبلی را حذف یا بازنویسی نمی‌کند.
        await conn.execute(text("""
            ALTER TABLE novix_orders
            ADD COLUMN IF NOT EXISTS service_started_at TIMESTAMPTZ
        """))

        await conn.execute(text("""
            ALTER TABLE novix_orders
            ADD COLUMN IF NOT EXISTS service_expires_at TIMESTAMPTZ
        """))
