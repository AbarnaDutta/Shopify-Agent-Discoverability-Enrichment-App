
from __future__ import annotations

import datetime as dt
import uuid
from typing import NamedTuple

from sqlalchemy import case, func, or_
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.core.database import (
    ReportRequest,
    ShopPlan,
    Store,
    StoreSettings,
    UsageReservation,
    safe_db,
)



# ---------------------------------------------------------
# PLAN CONFIGURATION
# ---------------------------------------------------------

class Limits(NamedTuple):
    products: int
    monthly: int
    daily: int
    auto_audit: str


PLANS = {
    "free": Limits(10, 30, 10, "monthly"),
    "starter": Limits(100, 300, 100, "monthly"),
    "growth": Limits(500, 1500, 500, "weekly"),
    "pro": Limits(2500, 5000, 1000, "daily"),
}
ALLOWED_AUTO_AUDIT_FREQUENCIES = {
    "free": ("monthly",),
    "starter": ("monthly",),
    "growth": ("monthly", "weekly"),
    "pro": ("monthly", "weekly", "daily"),
}

VALID_PLANS = set(PLANS.keys())

_PERIOD_DAYS = {
    "daily": 1,
    "weekly": 7,
    "monthly": 30,
}


# ---------------------------------------------------------
# EXCEPTIONS
# ---------------------------------------------------------

class PlanLimitError(Exception):
    pass


class PlanCheckUnavailableError(Exception):
    pass


# ---------------------------------------------------------
# VALIDATION
# ---------------------------------------------------------

def validate_plan(plan: str) -> str:
    if not isinstance(plan, str):
        raise ValueError("Plan must be a string")

    normalized = plan.strip().lower()

    if normalized not in VALID_PLANS:
        raise ValueError(f"Unknown plan: {plan}")

    return normalized


def _norm(shop: str) -> str:
    if not isinstance(shop, str):
        raise ValueError("Shop domain must be a string")

    shop = shop.strip().lower()

    if not shop:
        raise ValueError("Shop domain cannot be empty")

    return shop


# ---------------------------------------------------------
# POSTGRESQL CONCURRENCY HELPERS
# ---------------------------------------------------------

def _get_locked_plan_row(db, shop: str) -> ShopPlan:
    """
    Atomically ensure a ShopPlan row exists, then lock it.

    PostgreSQL ON CONFLICT prevents duplicate first-time
    inserts when multiple requests arrive simultaneously.

    SELECT FOR UPDATE serializes operations for this shop.
    """

    insert_stmt = (
        pg_insert(ShopPlan)
        .values(
            shop_domain=shop,
            plan="free",
        )
        .on_conflict_do_nothing(
            index_elements=[ShopPlan.shop_domain]
        )
    )

    db.execute(insert_stmt)

    row = (
        db.query(ShopPlan)
        .filter(ShopPlan.shop_domain == shop)
        .with_for_update()
        .one_or_none()
    )

    if row is None:
        raise PlanCheckUnavailableError(
            f"Could not create or lock the plan row for {shop}."
        )

    return row


# ---------------------------------------------------------
# AUTO-AUDIT FREQUENCY
# ---------------------------------------------------------

def _apply_frequency(db, shop: str, plan_key: str) -> None:
    settings = (
        db.query(StoreSettings)
        .join(Store, Store.id == StoreSettings.store_id)
        .filter(Store.shop_domain == shop)
        .with_for_update()
        .one_or_none()
    )

    if settings is None:
        return

    allowed = ALLOWED_AUTO_AUDIT_FREQUENCIES.get(
        plan_key,
        ("monthly",),
    )

    current = settings.auto_audit_frequency or "monthly"

    if current not in allowed:
        settings.auto_audit_frequency = "monthly"

        if settings.auto_audit_enabled:
            settings.next_auto_audit_at = (
                dt.datetime.now(dt.timezone.utc)
                + dt.timedelta(days=30)
            )
# ---------------------------------------------------------
# SET SHOP PLAN
# ---------------------------------------------------------

def set_plan(shop: str, plan: str) -> bool:
    """
    Save a shop's plan and synchronize its auto-audit frequency.
    """

    shop = _norm(shop)
    plan = validate_plan(plan)

    with safe_db("set_plan", reraise=True) as db:

        if db is None:
            raise PlanCheckUnavailableError(
                "Database unavailable while updating the plan."
            )

        row = _get_locked_plan_row(db, shop)

        row.plan = plan

        _apply_frequency(db, shop, plan)

        db.commit()

    return True


# ---------------------------------------------------------
# USAGE CALCULATION
# ---------------------------------------------------------


def _used_since(db, shop: str, since: dt.datetime) -> int:
    now = dt.datetime.now(dt.timezone.utc)
    total = (
        db.query(func.coalesce(func.sum(case(
            (UsageReservation.status == "reserved", UsageReservation.reserved_analyses),
            (UsageReservation.status == "completed", UsageReservation.actual_analyses),
            else_=0,
        )), 0))
        .filter(
            UsageReservation.shop_domain == shop,
            UsageReservation.created_at >= since,
            UsageReservation.status.in_(["reserved", "completed"]),
            or_(
                UsageReservation.status == "completed",
                UsageReservation.expires_at.is_(None),
                UsageReservation.expires_at > now,
            ),
        )
        .scalar()
    )
    return int(total or 0)
# ---------------------------------------------------------
# RESERVE USAGE
# ---------------------------------------------------------

def reserve(shop: str) -> tuple[str, int]:
    """Reserve ONE audit. Returns (usage_id, max_products_for_this_audit)."""
    shop = _norm(shop)
    with safe_db("reserve_usage", reraise=True) as db:
        row = _get_locked_plan_row(db, shop)
        try:
            limits = PLANS[validate_plan(row.plan)]
        except ValueError as exc:
            raise PlanCheckUnavailableError(f"Invalid plan stored for {shop}") from exc

        now = dt.datetime.now(dt.timezone.utc)
        day = now.replace(hour=0, minute=0, second=0, microsecond=0)

        if _used_since(db, shop, day) >= limits.daily:
            raise PlanLimitError(f"Daily audit limit reached for {shop}.")
        if _used_since(db, shop, day.replace(day=1)) >= limits.monthly:
            raise PlanLimitError(f"Monthly audit limit reached for {shop}.")

        usage_id = str(uuid.uuid4())
        db.add(UsageReservation(
            id=usage_id, shop_domain=shop, reserved_analyses=1,
            actual_analyses=0, status="reserved", created_at=now,
            expires_at=now + dt.timedelta(hours=12),
        ))
        db.commit()
    return usage_id, limits.products

# ---------------------------------------------------------
# UPDATE / REFUND USAGE
# ---------------------------------------------------------


def set_used(
    usage_id: str,
    analyses: int,
) -> None:
    """
    Finalize a reservation using the actual number of analyses processed.

    analyses = 0:
        Release the reservation and refund all reserved quota.

    analyses > 0:
        Mark the reservation completed and charge actual usage.

    A reservation can only be finalized once.
    """

    if not isinstance(usage_id, str) or not usage_id.strip():
        raise ValueError("Usage ID must be a non-empty string.")

    if (
        not isinstance(analyses, int)
        or isinstance(analyses, bool)
        or analyses < 0
    ):
        raise ValueError(
            "Analyses must be a non-negative integer."
        )

    usage_id = usage_id.strip()

    with safe_db("set_usage", reraise=True) as db:

        if db is None:
            raise PlanCheckUnavailableError(
                "Database unavailable while updating usage."
            )

        # Read the reservation to identify its shop.
        initial_row = db.get(UsageReservation, usage_id)

        if initial_row is None:
            raise ValueError(
                f"Usage reservation not found: {usage_id}"
            )

        shop = initial_row.shop_domain

        # Follow the same lock order as reserve():
        # ShopPlan first, UsageReservation second.
        plan_row = (
            db.query(ShopPlan)
            .filter(ShopPlan.shop_domain == shop)
            .with_for_update()
            .one_or_none()
        )

        if plan_row is None:
            raise PlanCheckUnavailableError(
                f"Plan row not found for shop {shop}."
            )

        row = (
            db.query(UsageReservation)
            .filter(UsageReservation.id == usage_id)
            .with_for_update()
            .one_or_none()
        )

        if row is None:
            raise ValueError(
                f"Usage reservation not found: {usage_id}"
            )

        if row.status != "reserved":
            raise ValueError(
                f"Reservation {usage_id} has already been finalized "
                f"(status={row.status})."
            )

        if analyses > row.reserved_analyses:
            raise ValueError(
                "Actual usage cannot exceed the reserved amount."
            )

        now = dt.datetime.now(dt.timezone.utc)

        if analyses == 0:
            row.actual_analyses = 0
            row.status = "released"
        else:
            row.actual_analyses = analyses
            row.status = "completed"

        row.completed_at = now

        db.commit()


# ---------------------------------------------------------
# DELETE SHOP DATA
# ---------------------------------------------------------


def delete_shop_data(shop: str) -> bool:
    """
    Delete a shop's application data.

    Acquires the ShopPlan lock first so that reservations and
    plan updates cannot race with shop deletion.
    """

    shop = _norm(shop)

    with safe_db("delete_shop_data", reraise=True) as db:

        if db is None:
            raise PlanCheckUnavailableError(
                "Database unavailable while deleting shop data."
            )

        # Lock the existing plan row before deleting anything.
        plan_row = (
            db.query(ShopPlan)
            .filter(ShopPlan.shop_domain == shop)
            .with_for_update()
            .one_or_none()
        )

        # Find the store.
        store = (
            db.query(Store)
            .filter(Store.shop_domain == shop)
            .one_or_none()
        )

        # Delete associated settings and store data.
        if store is not None:

            db.query(StoreSettings).filter(
                StoreSettings.store_id == store.id
            ).delete(synchronize_session=False)

            db.delete(store)
            db.flush()

        # Delete associated report requests.
        db.query(ReportRequest).filter(
            ReportRequest.store_url == f"https://{shop}"
        ).delete(synchronize_session=False)

        # Delete usage reservations.
        db.query(UsageReservation).filter(
            UsageReservation.shop_domain == shop
        ).delete(synchronize_session=False)

        # Delete the plan row last.
        if plan_row is not None:
            db.delete(plan_row)

        db.commit()

    return True
