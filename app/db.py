import logging

from sqlalchemy import inspect, text
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.config import settings

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    pass


def normalize_db_url(url: str) -> str:
    if url.startswith("postgres://"):
        return url.replace("postgres://", "postgresql+asyncpg://", 1)

    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+asyncpg://", 1)

    return url


engine = create_async_engine(
    normalize_db_url(settings.database_url),
    pool_pre_ping=True,
    pool_recycle=1800,
)

Session = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
)

# Compatibility for obsolete columns left in databases from older releases.
# Defaults prevent those unused columns from breaking current INSERT statements.
LEGACY_UNUSED_COLUMNS = (
    ("novix_users", "gem_balance"),
    ("novix_products", "price_gem"),
    ("novix_orders", "amount_gem"),
)


def _update_schema(conn):
    inspector = inspect(conn)
    dialect = conn.dialect
    quote = dialect.identifier_preparer.quote
    existing = set(inspector.get_table_names())

    # Add columns that the models have but the database does not.
    for table in Base.metadata.sorted_tables:
        if table.name not in existing:
            continue

        present = {c["name"] for c in inspector.get_columns(table.name)}

        for column in table.columns:
            if column.name in present:
                continue

            ddl = (
                f"ALTER TABLE {quote(table.name)} "
                f"ADD COLUMN {quote(column.name)} "
                f"{column.type.compile(dialect=dialect)}"
            )
            logger.info("Schema update: %s", ddl)
            conn.execute(text(ddl))

    if dialect.name in ("postgresql", "mysql", "mariadb"):
        for table_name, column_name in LEGACY_UNUSED_COLUMNS:
            if table_name not in existing:
                continue

            names = {c["name"] for c in inspector.get_columns(table_name)}

            if column_name in names:
                conn.execute(
                    text(
                        f"ALTER TABLE {quote(table_name)} "
                        f"ALTER COLUMN {quote(column_name)} SET DEFAULT 0"
                    )
                )


async def init_db():
    from app import models  # noqa: F401

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.run_sync(_update_schema)


async def close_db():
    await engine.dispose()