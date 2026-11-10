"""Reads a tenant's data for the planner and saves results back.

All functions take a `tenant_session(...)` session, so row-level security keeps
every query inside that one business.
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import Session, selectinload

from ..schemas import CustomerPreferences, Order as OrderIn
from .models import Customer, Order, Reply, RoutePlan, RouteStop, Tenant

OPEN_STATUSES = ("new", "questions_sent", "replied", "needs_followup", "scheduled")


def tenant_config(session: Session, base_cfg: dict) -> dict:
    """config.yaml defaults, overridden by this tenant's saved settings."""
    tenant = session.query(Tenant).one()  # RLS: only the current tenant is visible
    return {**base_cfg, **(tenant.settings or {}), "tenant_slug": tenant.slug}


def open_orders(session: Session) -> list[Order]:
    return (session.query(Order)
            .options(selectinload(Order.customer), selectinload(Order.replies))
            .filter(Order.status.in_(OPEN_STATUSES))
            .order_by(Order.order_ref).all())


def load_planning_data(session: Session):
    """Returns (orders for the planner, {order_ref: latest reply text}, {address: (lat, lng)})."""
    orders, replies, coords = [], {}, {}
    for o in open_orders(session):
        orders.append(OrderIn(order_id=o.order_ref, customer_name=o.customer.name,
                              email=o.customer.email, address=o.delivery_address))
        if o.replies:
            replies[o.order_ref] = o.replies[-1].body
        c = o.customer
        if c.lat is not None and c.lng is not None and c.address == o.delivery_address:
            coords[o.delivery_address] = (c.lat, c.lng)
    return orders, replies, coords


class DbPreferenceCache:
    """Stores Gemini's answers on the reply row, so each reply is read only once."""

    def __init__(self, session: Session):
        self.session = session

    def _latest_reply(self, order_ref: str) -> Reply | None:
        return (self.session.query(Reply).join(Order).filter(Order.order_ref == order_ref)
                .order_by(Reply.received_at.desc()).first())

    def get(self, order_ref: str, reply_text: str) -> CustomerPreferences | None:
        r = self._latest_reply(order_ref)
        if r is not None and r.body.strip() == reply_text.strip() and r.preferences:
            return CustomerPreferences(**r.preferences)
        return None

    def put(self, order_ref: str, reply_text: str, prefs: CustomerPreferences, model: str) -> None:
        r = self._latest_reply(order_ref)
        if r is None or r.body.strip() != reply_text.strip():
            return
        r.preferences = prefs.model_dump()
        r.extracted_model = model
        r.extracted_at = datetime.now(timezone.utc)
        r.order.status = "needs_followup" if prefs.needs_clarification else "replied"


def save_coordinates(session: Session, coords: dict[str, tuple[float, float]]) -> None:
    """Remember geocoded addresses on the customer rows (saves Maps calls next time)."""
    for o in open_orders(session):
        c = o.customer
        if o.delivery_address in coords and c.address == o.delivery_address and c.lat is None:
            c.lat, c.lng = coords[o.delivery_address]


def save_plan(session: Session, result, cfg: dict) -> RoutePlan:
    """Saves the plan and marks its orders as scheduled."""
    tenant_id = session.query(Tenant.id).scalar()
    by_ref = {o.order_ref: o for o in session.query(Order).all()}
    plan = RoutePlan(
        tenant_id=tenant_id, week_start=cfg["week_start"], total_km=result.plan.total_km,
        total_minutes=result.plan.total_travel_minutes, dropped=dict(result.plan.dropped),
        settings={k: cfg.get(k) for k in ("num_drivers", "max_orders_per_route",
                                          "max_km_per_route", "shift_start", "shift_end")},
    )
    session.add(plan)
    for route in result.plan.routes:
        for seq, stop in enumerate(route.stops, start=1):
            order = by_ref[stop.order_id]
            plan.stops.append(RouteStop(
                tenant_id=tenant_id, order_id=order.id, day=route.day, driver_no=route.driver,
                seq=seq, arrival_min=stop.arrival, leg_km=stop.travel_km))
            if order.status != "needs_followup":
                order.status = "scheduled"
    session.flush()
    return plan


def counts(session: Session) -> dict[str, int]:
    from .models import Driver
    return {
        "customers": session.query(Customer).count(),
        "orders": session.query(Order).count(),
        "replies": session.query(Reply).count(),
        "drivers": session.query(Driver).count(),
        "plans": session.query(RoutePlan).count(),
    }


def as_uuid(value) -> uuid.UUID:
    return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))
