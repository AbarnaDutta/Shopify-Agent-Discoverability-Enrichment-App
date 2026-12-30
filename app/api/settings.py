#app/api/settings.py
import hmac
import os
import re

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel

from app.services.product_reaudit import handle_product_updated
from app.services.settings_repository import settings_repo
from app.services.shopify_admin_fetcher import _graphql_request, ShopifyAdminAPIError


def _verify_token(shop_domain: str, token: str) -> None:
    try:
        res = _graphql_request(shop_domain, token, "2026-07", "query { shop { myshopifyDomain } }")
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except ShopifyAdminAPIError as error:
        raise HTTPException(status_code=401, detail="Shopify token could not be verified.") from error
    verified = (((res.get("data") or {}).get("shop") or {}).get("myshopifyDomain") or "").lower()
    if verified != shop_domain.lower():
        raise HTTPException(status_code=401, detail="Shopify token does not match this shop.")

router = APIRouter()

SUPPORTED_LANGUAGES = {
    "English", "German", "French", "Spanish", "Japanese",
}
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class SettingsPayload(BaseModel):
    shop_domain: str
    access_token: str
    notifications_enabled: bool
    notification_email: str | None = None
    language: str = "English"
    auto_audit_enabled: bool
    auto_audit_frequency: str = "monthly"
    auto_reaudit_enabled: bool


@router.get("/settings")
def get_settings(shop_domain: str) -> dict:
    if not shop_domain.strip():
        raise HTTPException(status_code=422, detail="Shop domain is required.")
    result = settings_repo.get(shop_domain.strip())
    if result is None:
        raise HTTPException(status_code=503, detail="Database unavailable.")
    return result


@router.put("/settings")
def save_settings(payload: SettingsPayload) -> dict:
    shop_domain = payload.shop_domain.strip()
    if not shop_domain or not payload.access_token.strip():
        raise HTTPException(status_code=422, detail="Shop domain and access token are required.")
    _verify_token(shop_domain, payload.access_token.strip())

    if payload.language not in SUPPORTED_LANGUAGES:
        raise HTTPException(status_code=422, detail="Unsupported language.")

    email = (payload.notification_email or "").strip() or None
    if payload.notifications_enabled and (not email or not _EMAIL_RE.match(email)):
        raise HTTPException(status_code=422, detail="Please enter a valid notification email.")

    try:
        result = settings_repo.save(
            shop_domain,
            payload.access_token.strip(),
            {
                "notifications_enabled": payload.notifications_enabled,
                "notification_email": email if payload.notifications_enabled else None,
                "language": payload.language,
                "auto_audit_enabled": payload.auto_audit_enabled,
                "auto_audit_frequency": payload.auto_audit_frequency,
                "auto_reaudit_enabled": payload.auto_reaudit_enabled,
            },
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    if result is None:
        raise HTTPException(status_code=503, detail="Database unavailable. Settings not saved.")
    return result


class ProductUpdatedPayload(BaseModel):
    shop_domain: str
    product_id: str


@router.post("/webhooks/product-updated")
def product_updated(
    payload: ProductUpdatedPayload,
    x_internal_secret: str = Header(default=""),
) -> dict:
    expected = os.environ.get("INTERNAL_API_SECRET", "")
    if not expected or not hmac.compare_digest(x_internal_secret, expected):
        raise HTTPException(status_code=401, detail="Unauthorized.")
    return {"result": handle_product_updated(payload.shop_domain.strip(), payload.product_id)}

class ShopPayload(BaseModel):
    shop_domain: str


@router.post("/webhooks/app-uninstalled")
def app_uninstalled(
    payload: ShopPayload,
    x_internal_secret: str = Header(default=""),
) -> dict:
    expected = os.environ.get("INTERNAL_API_SECRET", "")
    if not expected or not hmac.compare_digest(x_internal_secret, expected):
        raise HTTPException(status_code=401, detail="Unauthorized.")
    settings_repo.disable_for_shop(payload.shop_domain.strip())
    return {"result": "disabled"}