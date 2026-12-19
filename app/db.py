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

            if column.server_default is not None:
                default_value = str(column.server_default.arg)
                ddl += f" DEFAULT {default_value}"

            if not column.nullable:
                ddl += " NOT NULL"

            logger.info("Schema update: %s", ddl)
            conn.execute(text(ddl))


async def init_db():
    from app import models  # noqa: F401

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.run_sync(_update_schema)


async def close_db():
    await engine.dispose()