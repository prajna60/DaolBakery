from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger, Boolean, CheckConstraint, Date, DateTime, ForeignKey, Index, Integer,
    Numeric, String, Text, UniqueConstraint, text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from daol_mes.db import Base


def _in(col: str, values: tuple[str, ...]) -> str:
    return f"{col} IN ({', '.join(repr(v) for v in values)})"


def _check(col: str, values: tuple[str, ...], name: str) -> CheckConstraint:
    return CheckConstraint(_in(col, values), name=name)


TS = DateTime(timezone=True)
G = Numeric(8, 1)


class User(Base):
    __tablename__ = "users"
    __table_args__ = (_check("role", ("admin", "operator"), "ck_users_role"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    login_id: Mapped[str] = mapped_column(String(50), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    name: Mapped[str] = mapped_column(String(100))
    role: Mapped[str] = mapped_column(String(20))
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))


class Partner(Base):
    __tablename__ = "partners"
    __table_args__ = (_check("partner_type", ("purchase", "sales", "both"), "ck_partners_partner_type"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(50), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    partner_type: Mapped[str] = mapped_column(String(20))
    biz_no: Mapped[str | None] = mapped_column(String(20))
    ceo: Mapped[str | None] = mapped_column(String(100))
    phone: Mapped[str | None] = mapped_column(String(50))
    address: Mapped[str | None] = mapped_column(String(300))
    contact: Mapped[str | None] = mapped_column(String(100))
    contact_phone: Mapped[str | None] = mapped_column(String(50))
    contact_email: Mapped[str | None] = mapped_column(String(200))
    memo: Mapped[str | None] = mapped_column(Text)
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))


class Item(Base):
    __tablename__ = "items"
    __table_args__ = (_check("item_type", ("product", "semi", "raw", "sub"), "ck_items_item_type"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(50), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    item_type: Mapped[str] = mapped_column(String(20))
    unit: Mapped[str] = mapped_column(String(20))
    spec: Mapped[str | None] = mapped_column(String(100))
    plc_product_no: Mapped[int | None] = mapped_column(Integer, unique=True)
    pieces_per_cycle: Mapped[int] = mapped_column(Integer, default=1, server_default=text("1"))
    std_weight_g: Mapped[Decimal | None] = mapped_column(G)
    tol_lower_g: Mapped[Decimal | None] = mapped_column(G)
    tol_upper_g: Mapped[Decimal | None] = mapped_column(G)
    supplier_id: Mapped[int | None] = mapped_column(ForeignKey("partners.id"))
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    memo: Mapped[str | None] = mapped_column(Text)


class ProductionPlan(Base):
    __tablename__ = "production_plans"
    __table_args__ = (UniqueConstraint("plan_date", "item_id", name="uq_production_plans_date_item"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    plan_date: Mapped[date] = mapped_column(Date)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"))
    plan_qty: Mapped[int] = mapped_column(Integer)
    memo: Mapped[str | None] = mapped_column(Text)


class ProductionRun(Base):
    __tablename__ = "production_runs"
    __table_args__ = (
        _check("status", ("running", "unclosed", "done"), "ck_production_runs_status"),
        _check("source", ("plc", "manual"), "ck_production_runs_source"),
        Index("uq_production_runs_one_running", "status", unique=True,
              postgresql_where=text("status = 'running'")),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int | None] = mapped_column(ForeignKey("items.id"))
    plc_product_no: Mapped[int | None] = mapped_column(Integer)
    work_date: Mapped[date] = mapped_column(Date)
    started_at: Mapped[datetime] = mapped_column(TS)
    ended_at: Mapped[datetime | None] = mapped_column(TS)
    status: Mapped[str] = mapped_column(String(20))
    baseline_count: Mapped[int] = mapped_column(Integer)
    last_count: Mapped[int] = mapped_column(Integer)
    cycles: Mapped[int] = mapped_column(Integer)
    qty: Mapped[int] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String(20))
    hand_modified: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    memo: Mapped[str | None] = mapped_column(Text)


class WeighSession(Base):
    __tablename__ = "weigh_sessions"
    __table_args__ = (
        _check("status", ("open", "closed"), "ck_weigh_sessions_status"),
        Index("uq_weigh_sessions_one_open", "status", unique=True,
              postgresql_where=text("status = 'open'")),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"))
    production_date: Mapped[date] = mapped_column(Date)
    started_at: Mapped[datetime] = mapped_column(TS)
    ended_at: Mapped[datetime | None] = mapped_column(TS)
    status: Mapped[str] = mapped_column(String(20))
    std_weight_g: Mapped[Decimal] = mapped_column(G)
    tol_lower_g: Mapped[Decimal] = mapped_column(G)
    tol_upper_g: Mapped[Decimal] = mapped_column(G)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    memo: Mapped[str | None] = mapped_column(Text)


class WeighSample(Base):
    __tablename__ = "weigh_samples"
    __table_args__ = (
        _check("flag", ("normal", "double", "abnormal"), "ck_weigh_samples_flag"),
        _check("state", ("recorded", "pending", "ignored"), "ck_weigh_samples_state"),
        CheckConstraint("result IS NULL OR " + _in("result", ("pass", "under", "over")),
                        name="ck_weigh_samples_result"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("weigh_sessions.id"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    measured_at: Mapped[datetime] = mapped_column(TS)
    cumulative_g: Mapped[Decimal] = mapped_column(G)
    weight_g: Mapped[Decimal] = mapped_column(G)
    result: Mapped[str | None] = mapped_column(String(20))
    discarded: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    flag: Mapped[str] = mapped_column(String(20), default="normal", server_default="normal")
    state: Mapped[str] = mapped_column(String(20), default="recorded", server_default="recorded")


class DeviceStatus(Base):
    __tablename__ = "device_status"
    __table_args__ = (_check("device", ("plc", "scale"), "ck_device_status_device"),)

    device: Mapped[str] = mapped_column(String(20), primary_key=True)
    connected: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    last_seen_at: Mapped[datetime | None] = mapped_column(TS)
    last_error: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime | None] = mapped_column(TS)


class EventLog(Base):
    __tablename__ = "event_logs"
    __table_args__ = (
        _check("source", ("plc", "scale", "web", "collector"), "ck_event_logs_source"),
        _check("level", ("info", "warning", "error"), "ck_event_logs_level"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(TS, index=True)
    source: Mapped[str] = mapped_column(String(20))
    level: Mapped[str] = mapped_column(String(20))
    message: Mapped[str] = mapped_column(Text)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (_check("action", ("create", "update", "delete"), "ck_audit_logs_action"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(TS, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    table_name: Mapped[str] = mapped_column(String(100))
    row_id: Mapped[int] = mapped_column(BigInteger)
    action: Mapped[str] = mapped_column(String(20))
    before: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    after: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
