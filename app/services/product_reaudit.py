import logging
import threading
import time

from app.core.config import get_app_settings
from app.services.audit_engine import audit_products
from app.services.audit_repository import audit_repo
from app.services.settings_repository import settings_repo
from app.services.shopify_admin_fetcher import (
    ShopifyAuthError,
    fetch_products_admin,
    fetch_store_context_admin,
)

logger = logging.getLogger(__name__)

API_VERSION = "2026-07"

_lock = threading.Lock()
_recent_fixes: dict[str, float] = {}
_last_reaudit: dict[str, float] = {}

OWN_FIX_WINDOW = 90      # seconds: ignore webhooks caused by our own fixes
DEBOUNCE_WINDOW = 120    # seconds: collapse bursts of edits


def _gid(product_id: str) -> str:
    product_id = str(product_id).strip()
    return product_id if product_id.startswith("gid://") else f"gid://shopify/Product/{product_id}"


def mark_recent_fix(shop_domain: str, product_id: str) -> None:
    with _lock:
        _recent_fixes[f"{shop_domain}:{_gid(product_id)}"] = time.time()


def reaudit_product(shop_domain: str, product_id: str, access_token: str, language: str) -> None:
    from app.services.jobs import job_queue  # local import avoids a circular import

    numeric_id = product_id.rsplit("/", 1)[-1]

    products = fetch_products_admin(
        shop_domain=shop_domain,
        access_token=access_token,
        max_products=1,
        api_version=API_VERSION,
        search=f"id:{numeric_id}",
    )
    if not products:
        logger.info("Re-audit skipped: %s is not an active product of %s", product_id, shop_domain)
        return

    try:
        store_context = fetch_store_context_admin(shop_domain, access_token, API_VERSION)
    except ShopifyAuthError:
        raise
    except Exception as error:
        logger.warning("Store context fetch failed during re-audit: %s", error)
        store_context = {}

    settings = get_app_settings()
    model = settings["model"]
    adapter, _, provider = job_queue._pick_provider(settings["provider"], model)
    try:
        result = audit_products(
            raw_products=products,
            store_context=store_context,
            store_url=f"https://{shop_domain}",
            provider=provider,
            model=model,
            language=language,
            analyzer=adapter,
        )
    finally:
        job_queue._release_provider(provider)

    report = result.report
    entries = report.get("products") or []
    entry = next((p for p in entries if str(p.get("product_id")) == product_id), None) or (
        entries[0] if len(entries) == 1 else None
    )
    if entry is None:
        logger.warning("Re-audit returned no entry for %s", product_id)
        return

    stored_pid = str(entry.get("product_id"))
    issues = [
        i for i in ((report.get("issues") or {}).get("products") or [])
        if str(i.get("product_id")) == stored_pid
    ]

    if audit_repo.replace_product_audit(shop_domain, stored_pid, entry, issues):
        logger.info("Re-audited %s (%s): %d enrichments", product_id, shop_domain,
                    len(entry.get("missing_enrichments") or []))
    else:
        logger.warning("Re-audit result for %s could not be saved", product_id)


def _safe_run(*args) -> None:
    try:
        reaudit_product(*args)
    except ShopifyAuthError:
        logger.warning("Re-audit: stale token for %s", args[0])
        settings_repo.clear_token(args[0], only_if_token=args[2])
    except Exception:
        logger.exception("Product re-audit failed")


def handle_product_updated(shop_domain: str, product_id: str) -> str:
    pid = _gid(product_id)
    key = f"{shop_domain}:{pid}"

    settings = settings_repo.get(shop_domain)
    if not settings or not settings["auto_reaudit_enabled"]:
        return "disabled"

    token = settings_repo.get_token(shop_domain)
    if not token:
        return "no_token"

    if not audit_repo.product_exists(shop_domain, pid):
        return "not_audited"

    now = time.time()
    with _lock:
        if now - _recent_fixes.get(key, 0) < OWN_FIX_WINDOW:
            return "skipped_own_fix"
        if now - _last_reaudit.get(key, 0) < DEBOUNCE_WINDOW:
            return "debounced"
        _last_reaudit[key] = now

    threading.Thread(
        target=_safe_run,
        args=(shop_domain, pid, token, settings["language"]),
        daemon=True,
    ).start()
    return "queued"