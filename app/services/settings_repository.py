from __future__ import annotations

import datetime as dt
import os
import uuid
from typing import Any

from cryptography.fernet import Fernet

from app.core.database import Store, StoreSettings, ShopPlan, safe_db
from app.services.audit_repository import audit_repo

from app.services.plan_service import ALLOWED_AUTO_AUDIT_FREQUENCIES as AUTO_AUDIT_OPTIONS

AUTO_AUDIT_INTERVALS = {
    "monthly": dt.timedelta(days=30),
    "weekly": dt.timedelta(days=7),
    "daily": dt.timedelta(days=1),
}


def _get_plan_key(db, shop_domain: str) -> str:
    plan_row = db.get(ShopPlan, shop_domain)
    plan_key = (plan_row.plan if plan_row else "free").strip().lower()

    if plan_key not in AUTO_AUDIT_OPTIONS:
        return "free"

    return plan_key


def _allowed_frequencies(plan_key: str) -> tuple[str, ...]:
    return AUTO_AUDIT_OPTIONS.get(plan_key, ("monthly",))


def _next_audit_time(now: dt.datetime, frequency: str) -> dt.datetime:
    return now + AUTO_AUDIT_INTERVALS[frequency]

def _fernet() -> Fernet:
    return Fernet(os.environ["TOKEN_ENC_KEY"].encode())


def _encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def _decrypt(value: str) -> str:
    return _fernet().decrypt(value.encode()).decode()


def _iso(value: dt.datetime | None) -> str | None:
    return value.isoformat() if value else None


def _serialize(row: StoreSettings | None) -> dict[str, Any]:
    if row is None:
        return {
            "notifications_enabled": True,
            "notification_email": None,
            "language": "English",
            "auto_audit_enabled": False,
            "auto_audit_frequency": "monthly",
            "auto_reaudit_enabled": False,
            "next_auto_audit_at": None,
            "last_auto_audit_at": None,
        }
    return {
        "notifications_enabled": row.notifications_enabled,
        "notification_email": row.notification_email,
        "language": row.language,
        "auto_audit_enabled": row.auto_audit_enabled,
        "auto_audit_frequency": row.auto_audit_frequency,
        "auto_reaudit_enabled": row.auto_reaudit_enabled,
        "next_auto_audit_at": _iso(row.next_auto_audit_at),
        "last_auto_audit_at": _iso(row.last_auto_audit_at),
    }


class SettingsRepository:
    def get(self, shop_domain: str) -> dict[str, Any] | None:
        """Returns settings and plan-specific frequency options."""
        with safe_db("get_settings", reraise=True) as db:
            if db is None:
                return None

            row = (
                db.query(StoreSettings)
                .join(Store, Store.id == StoreSettings.store_id)
                .filter(Store.shop_domain == shop_domain)
                .one_or_none()
            )

            plan_key = _get_plan_key(db, shop_domain)
            settings = _serialize(row)

            allowed = _allowed_frequencies(plan_key)

            if settings["auto_audit_frequency"] not in allowed:
                settings["auto_audit_frequency"] = "monthly"

            settings["app_plan"] = plan_key
            settings["available_auto_audit_frequencies"] = list(allowed)

            return settings

    def get_token(self, shop_domain: str) -> str | None:
        with safe_db("get_settings_token") as db:
            if db is None:
                return None
            row = (
                db.query(StoreSettings)
                .join(Store, Store.id == StoreSettings.store_id)
                .filter(Store.shop_domain == shop_domain)
                .one_or_none()
            )
            if row is None or not row.access_token_enc:
                return None
            try:
                return _decrypt(row.access_token_enc)
            except Exception:
                return None

    def save(
        self,
        shop_domain: str,
        access_token: str,
        data: dict[str, Any],
    ) -> dict[str, Any] | None:
        store_id = audit_repo.get_or_create_store(shop_domain)
        if store_id is None:
            return None

        now = dt.datetime.now(dt.timezone.utc)

        with safe_db("save_settings", reraise=True) as db:
            if db is None:
                raise RuntimeError("Database unavailable.")

            row = (
                db.query(StoreSettings)
                .filter(StoreSettings.store_id == store_id)
                .one_or_none()
            )

            if row is None:
                row = StoreSettings(
                    id=str(uuid.uuid4()),
                    store_id=store_id,
                )
                db.add(row)

            plan_key = _get_plan_key(db, shop_domain)
            allowed_frequencies = _allowed_frequencies(plan_key)

            requested_frequency = (
                data.get("auto_audit_frequency") or "monthly"
            ).strip().lower()

            if requested_frequency not in allowed_frequencies:
                raise ValueError(
                    f"Your {plan_key.capitalize()} plan supports these "
                    f"automatic audit frequencies: "
                    f"{', '.join(allowed_frequencies)}."
                )

            was_auto_enabled = bool(row.auto_audit_enabled)
            old_frequency = row.auto_audit_frequency or "monthly"

            row.notifications_enabled = data["notifications_enabled"]
            row.notification_email = data["notification_email"]
            row.language = data["language"]
            row.auto_audit_enabled = data["auto_audit_enabled"]
            row.auto_audit_frequency = requested_frequency
            row.auto_reaudit_enabled = data["auto_reaudit_enabled"]
            row.access_token_enc = _encrypt(access_token)

            if row.auto_audit_enabled:
                # Schedule a new run when automation is enabled for the first
                # time, has no scheduled run, or its frequency changes.
                if (
                    not was_auto_enabled
                    or row.next_auto_audit_at is None
                    or old_frequency != requested_frequency
                ):
                    row.next_auto_audit_at = _next_audit_time(
                        now,
                        requested_frequency,
                    )
            else:
                row.next_auto_audit_at = None

            db.commit()
            db.refresh(row)

            settings = _serialize(row)
            settings["app_plan"] = plan_key
            settings["available_auto_audit_frequencies"] = list(
                allowed_frequencies
            )

            return settings
    def claim_due_audits(self, now: dt.datetime) -> list[dict[str, Any]]:
        """Atomically claim stores whose monthly audit is due (safe with multiple ECS tasks)."""
        claimed: list[dict[str, Any]] = []

        with safe_db("claim_due_audits") as db:
            if db is None:
                return claimed

            due = (
                db.query(StoreSettings, Store.shop_domain, Store.email)
                .join(Store, Store.id == StoreSettings.store_id)
                .filter(
                    StoreSettings.auto_audit_enabled.is_(True),
                    StoreSettings.next_auto_audit_at.isnot(None),
                    StoreSettings.next_auto_audit_at <= now,
                    StoreSettings.access_token_enc.isnot(None),
                )
                .all()
            )

            candidates = [
                {
                    "id": row.id,
                    "due_at": row.next_auto_audit_at,
                    "shop_domain": shop_domain,
                    "store_email": store_email,
                    "notifications_enabled": row.notifications_enabled,
                    "notification_email": row.notification_email,
                    "language": row.language,
                    "token_enc": row.access_token_enc,
                    "frequency": row.auto_audit_frequency,
                }
                for row, shop_domain, store_email in due
            ]

            for item in candidates:
                updated = (
                    db.query(StoreSettings)
                    .filter(
                        StoreSettings.id == item["id"],
                        StoreSettings.next_auto_audit_at == item["due_at"],
                    )
                    .update(
                        {
                            "next_auto_audit_at": now + AUTO_AUDIT_INTERVALS.get(item["frequency"], AUTO_AUDIT_INTERVALS["monthly"]),
                            "last_auto_audit_at": now,
                        },
                        synchronize_session=False,
                    )
                )
                db.commit()

                if updated == 1:
                    try:
                        item["access_token"] = _decrypt(item.pop("token_enc"))
                    except Exception:
                        continue
                    claimed.append(item)

        return claimed
    
    def retry_tomorrow(self, shop_domain: str) -> None:
        with safe_db("retry_auto_audit") as db:
            if db is None:
                return
            row = self._row_for_shop(db, shop_domain)
            if row and row.auto_audit_enabled:
                row.next_auto_audit_at = dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=1)
                db.commit()

    def _row_for_shop(self, db, shop_domain: str):
        return (
            db.query(StoreSettings)
            .join(Store, Store.id == StoreSettings.store_id)
            .filter(Store.shop_domain == shop_domain)
            .one_or_none()
        )

    def refresh_token(self, shop_domain: str, access_token: str) -> None:
        """Keep the stored token fresh; only touches stores that already saved settings."""
        with safe_db("refresh_settings_token") as db:
            if db is None:
                return
            row = self._row_for_shop(db, shop_domain)
            if row is None:
                return
            row.access_token_enc = _encrypt(access_token)
            db.commit()

    def clear_token(self, shop_domain: str, only_if_token: str | None = None) -> None:
        """Token rejected by Shopify: stop using it, keep the merchant's toggles."""
        with safe_db("clear_settings_token") as db:
            if db is None:
                return
            row = self._row_for_shop(db, shop_domain)
            if row is None:
                return
            if only_if_token is not None:
                if not row.access_token_enc or _decrypt(row.access_token_enc) != only_if_token:
                    return
            row.access_token_enc = None
            db.commit()
            
    def disable_for_shop(self, shop_domain: str) -> None:
        """App uninstalled: drop the token and switch all automation off."""
        with safe_db("disable_settings_for_shop", reraise=True) as db:
            if db is None:
                return
            row = self._row_for_shop(db, shop_domain)
            if row is None:
                return
            row.access_token_enc = None
            row.auto_audit_enabled = False
            row.auto_reaudit_enabled = False
            row.next_auto_audit_at = None
            db.commit()


settings_repo = SettingsRepository()