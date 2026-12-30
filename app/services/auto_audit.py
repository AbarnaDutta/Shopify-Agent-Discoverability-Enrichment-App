#app/services/auto_audit.py
import asyncio
import datetime as dt
import logging

from app.services.jobs import job_queue
from app.services.shopify_tokens import fresh_token
from app.services.settings_repository import settings_repo

logger = logging.getLogger(__name__)

CHECK_INTERVAL_SECONDS = 3600


def run_due_audits() -> int:
    now = dt.datetime.now(dt.timezone.utc)
    started = 0

    for item in settings_repo.claim_due_audits(now):
        try:
            email = item["notification_email"] or item["store_email"] or ""
            send_report = bool(item["notifications_enabled"] and email)
            token = fresh_token(item["shop_domain"])
            job_queue.submit(
                email=email if send_report else "",
                store_url=f"https://{item['shop_domain']}",
                language=item["language"] or "English",
                source="shopify_app",
                shop_domain=item["shop_domain"],
                access_token=token,
                is_auto=True,
                send_report=send_report,
            )
            started += 1
        except Exception:
            logger.exception("Auto audit failed to start for %s", item["shop_domain"])
            settings_repo.retry_tomorrow(item["shop_domain"])

    return started


async def auto_audit_loop() -> None:
    while True:
        try:
            await asyncio.to_thread(run_due_audits)
        except Exception:
            logger.exception("Auto audit loop error")
        await asyncio.sleep(CHECK_INTERVAL_SECONDS)