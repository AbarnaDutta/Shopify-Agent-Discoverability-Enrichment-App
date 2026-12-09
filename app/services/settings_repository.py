from __future__ import annotations

import datetime as dt
import os
import uuid
from typing import Any

from cryptography.fernet import Fernet

from app.core.database import Store, StoreSettings, safe_db
from app.services.audit_repository import audit_repo

AUTO_AUDIT_INTERVAL = dt.timedelta(days=30)  # "monthly"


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
        """Returns defaults if nothing saved yet; None if DB unavailable."""
        with safe_db("get_settings") as db:
            if db is None:
                return None
            row = (
                db.query(StoreSettings)
                .join(Store, Store.id == StoreSettings.store_id)
                .filter(Store.shop_domain == shop_domain)
                .one_or_none()
            )
            return _serialize(row)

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

        with safe_db("save_settings") as db:
            if db is None:
                return None

            row = (
                db.query(StoreSettings)
                .filter(StoreSettings.store_id == store_id)
                .one_or_none()
            )
            if row is None:
                row = StoreSettings(id=str(uuid.uuid4()), store_id=store_id)
                db.add(row)

            was_auto_enabled = bool(row.auto_audit_enabled)

            row.notifications_enabled = data["notifications_enabled"]
            row.notification_email = data["notification_email"]
            row.language = data["language"]
            row.auto_audit_enabled = data["auto_audit_enabled"]
            row.auto_audit_frequency = "monthly"
            row.auto_reaudit_enabled = data["auto_reaudit_enabled"]
            row.access_token_enc = _encrypt(access_token)

            if row.auto_audit_enabled:
                if not was_auto_enabled or row.next_auto_audit_at is None:
                    row.next_auto_audit_at = now + AUTO_AUDIT_INTERVAL
            else:
                row.next_auto_audit_at = None

            db.commit()
            db.refresh(row)
            return _serialize(row)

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
                            "next_auto_audit_at": now + AUTO_AUDIT_INTERVAL,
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
        with safe_db("disable_settings_for_shop") as db:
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