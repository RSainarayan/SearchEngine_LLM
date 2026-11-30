"""Database tables (SQLAlchemy). Multi-tenant: every business row has a tenant_id.

tenants          one row per delivery business (organisation) + its settings
customers        people/businesses receiving deliveries (unique email per tenant)
drivers          the tenant's drivers
orders           one delivery; links to a customer; tracks status + Gmail thread
gmail_accounts   the business's connected Gmail (encrypted OAuth token)
replies          customer replies to the questions email + Gemini's extracted answers
import_batches   history of spreadsheet uploads (what was imported, row errors)
route_plans      a saved weekly plan; route_stops = its stops in order
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint, func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

JsonType = JSON().with_variant(JSONB(), "postgresql")

ORDER_STATUSES = (
    "new",               # imported, questions not sent yet
    "questions_sent",    # questions email sent (Gmail thread saved)
    "replied",           # customer replied, answers read
    "needs_followup",    # reply unclear / questions unanswered
    "scheduled",         # in a saved route plan
    "delivered",
    "cancelled",
)


def _uuid() -> uuid.UUID:
    return uuid.uuid4()


class Base(DeclarativeBase):
    pass


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class TenantOwned:
    """Adds tenant_id. Row-level security policies are created for every such table."""
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), index=True)


class Tenant(TimestampMixin, Base):
    __tablename__ = "tenants"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(200))
    slug: Mapped[str] = mapped_column(String(60), unique=True)  # short id, e.g. "jennys-deliveries"
    # Overrides for config.yaml: depot_address, shift hours, drivers, limits...
    settings: Mapped[dict] = mapped_column(JsonType, default=dict)


class Customer(TimestampMixin, TenantOwned, Base):
    __tablename__ = "customers"
    __table_args__ = (UniqueConstraint("tenant_id", "email"),)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str] = mapped_column(String(320))
    phone: Mapped[str | None] = mapped_column(String(50))
    address: Mapped[str] = mapped_column(Text)
    lat: Mapped[float | None] = mapped_column(Float)
    lng: Mapped[float | None] = mapped_column(Float)
    orders: Mapped[list["Order"]] = relationship(back_populates="customer")


class Driver(TimestampMixin, TenantOwned, Base):
    __tablename__ = "drivers"
    __table_args__ = (UniqueConstraint("tenant_id", "email"),)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str] = mapped_column(String(320))
    phone: Mapped[str | None] = mapped_column(String(50))
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Order(TimestampMixin, TenantOwned, Base):
    __tablename__ = "orders"
    __table_args__ = (UniqueConstraint("tenant_id", "order_ref"),)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    order_ref: Mapped[str] = mapped_column(String(100))  # the business's own order number
    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id", ondelete="CASCADE"))
    delivery_address: Mapped[str] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(30), default="new")
    # Filled in by the Gmail step: replies arrive in this thread.
    gmail_thread_id: Mapped[str | None] = mapped_column(String(100), index=True)
    gmail_question_message_id: Mapped[str | None] = mapped_column(String(100))
    questions_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    customer: Mapped[Customer] = relationship(back_populates="orders")
    replies: Mapped[list["Reply"]] = relationship(
        back_populates="order", order_by="Reply.received_at")


class Reply(TimestampMixin, TenantOwned, Base):
    __tablename__ = "replies"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("orders.id", ondelete="CASCADE"), index=True)
    body: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(20), default="upload")  # upload | gmail | manual
    gmail_message_id: Mapped[str | None] = mapped_column(String(100), unique=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Gemini's answer (CustomerPreferences as JSON), saved so it is only extracted once.
    preferences: Mapped[dict | None] = mapped_column(JsonType)
    extracted_model: Mapped[str | None] = mapped_column(String(100))
    extracted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    order: Mapped[Order] = relationship(back_populates="replies")


class GmailAccount(TimestampMixin, TenantOwned, Base):
    """The business's connected Gmail. The OAuth token is stored encrypted."""
    __tablename__ = "gmail_accounts"
    __table_args__ = (UniqueConstraint("tenant_id"),)  # one mailbox per business for now
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    email: Mapped[str] = mapped_column(String(320))
    token_encrypted: Mapped[str] = mapped_column(Text)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ImportBatch(TimestampMixin, TenantOwned, Base):
    __tablename__ = "import_batches"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    filename: Mapped[str] = mapped_column(String(300))
    kind: Mapped[str] = mapped_column(String(20))  # orders | drivers
    rows_total: Mapped[int] = mapped_column(Integer, default=0)
    rows_ok: Mapped[int] = mapped_column(Integer, default=0)
    rows_failed: Mapped[int] = mapped_column(Integer, default=0)
    errors: Mapped[list] = mapped_column(JsonType, default=list)


class RoutePlan(TimestampMixin, TenantOwned, Base):
    __tablename__ = "route_plans"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    week_start: Mapped[str] = mapped_column(String(10))
    total_km: Mapped[float] = mapped_column(Float, default=0)
    total_minutes: Mapped[int] = mapped_column(Integer, default=0)
    settings: Mapped[dict] = mapped_column(JsonType, default=dict)
    dropped: Mapped[dict] = mapped_column(JsonType, default=dict)  # order_ref -> reason
    stops: Mapped[list["RouteStop"]] = relationship(
        back_populates="plan", cascade="all, delete-orphan",
        order_by="(RouteStop.day, RouteStop.driver_no, RouteStop.seq)")


class RouteStop(TenantOwned, Base):
    __tablename__ = "route_stops"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    plan_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("route_plans.id", ondelete="CASCADE"), index=True)
    order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("orders.id", ondelete="CASCADE"))
    day: Mapped[int] = mapped_column(Integer)  # 0 = Monday
    driver_no: Mapped[int] = mapped_column(Integer)
    seq: Mapped[int] = mapped_column(Integer)
    arrival_min: Mapped[int] = mapped_column(Integer)  # absolute minutes from Monday 00:00
    leg_km: Mapped[float] = mapped_column(Float, default=0)
    plan: Mapped[RoutePlan] = relationship(back_populates="stops")


TENANT_TABLES = [t.__tablename__ for t in
                 (Customer, Driver, Order, Reply, GmailAccount, ImportBatch, RoutePlan,
                  RouteStop)]
