
from datetime import datetime, timezone

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def utcnow():
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "novix_users"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
    )

    telegram_id: Mapped[int] = mapped_column(
        BigInteger,
        unique=True,
        index=True,
        nullable=False,
    )

    username: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )

    first_name: Mapped[str | None] = mapped_column(
        String(150),
        nullable=True,
    )

    gem_balance: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        nullable=False,
    )


class Product(Base):
    __tablename__ = "novix_products"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
    )

    name: Mapped[str] = mapped_column(
        String(200),
        nullable=False,
    )

    product_type: Mapped[str] = mapped_column(
        String(30),
        index=True,
        nullable=False,
    )

    description: Mapped[str] = mapped_column(
        Text,
        default="",
        nullable=False,
    )

    price_gem: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False,
    )

    price_toman: Mapped[int] = mapped_column(
        BigInteger,
        default=0,
        nullable=False,
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        nullable=False,
    )


class Order(Base):
    __tablename__ = "novix_orders"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
    )

    telegram_id: Mapped[int] = mapped_column(
        BigInteger,
        index=True,
        nullable=False,
    )

    product_id: Mapped[int | None] = mapped_column(
        ForeignKey("novix_products.id"),
        nullable=True,
    )

    product_type: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    product_name: Mapped[str] = mapped_column(
        String(200),
        default="",
        nullable=False,
    )

    description: Mapped[str] = mapped_column(
        Text,
        default="",
        nullable=False,
    )

    amount_toman: Mapped[int] = mapped_column(
        BigInteger,
        default=0,
        nullable=False,
    )

    amount_gem: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False,
    )

    recipient: Mapped[str | None] = mapped_column(
        String(150),
        nullable=True,
    )

    receipt_file_id: Mapped[str | None] = mapped_column(
        String(300),
        nullable=True,
    )

    config_encrypted: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    status: Mapped[str] = mapped_column(
        String(30),
        default="pending",
        index=True,
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        nullable=False,
    )


class GemTopup(Base):
    __tablename__ = "novix_gem_topups"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
    )

    telegram_id: Mapped[int] = mapped_column(
        BigInteger,
        index=True,
        nullable=False,
    )

    amount_gem: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    amount_toman: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
    )

    receipt_file_id: Mapped[str | None] = mapped_column(
        String(300),
        nullable=True,
    )

    status: Mapped[str] = mapped_column(
        String(30),
        default="pending",
        index=True,
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        nullable=False,
    )


class GemLedger(Base):
    __tablename__ = "novix_gem_ledger"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
    )

    telegram_id: Mapped[int | None] = mapped_column(
        BigInteger,
        index=True,
        nullable=True,
    )

    transaction_type: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    amount: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    balance_after: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    description: Mapped[str] = mapped_column(
        Text,
        default="",
        nullable=False,
    )

    reference_id: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        nullable=False,
    )


class GemVault(Base):
    __tablename__ = "novix_gem_vault"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
    )

    balance: Mapped[int] = mapped_column(
        Integer,
        default=100000,
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        nullable=False,
    )
