# app/api/bulk_fix.py
"""Bulk product-fix import: template, preview, background job, progress."""
from __future__ import annotations

import base64
import csv
import datetime as dt
import hashlib
import hmac
import io
import json
import os
import re
import threading
import time
import uuid
import zlib
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel

from app.core.database import AuditIssue, safe_db
from app.services.audit_repository import audit_repo
from app.services.fix_engine import FixEngine, _is_valid_gtin
from app.services.issue_registry import get_issue_definition
from app.services.shopify_admin_fetcher import ShopifyAdminAPIError
from app.services.product_reaudit import mark_recent_fix

router = APIRouter(prefix="/bulk-fix", tags=["bulk-fix"])

# ---------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------

JOB_DIR = Path(os.getenv("BULK_FIX_JOB_DIR", "/tmp/bulk_fix_jobs"))
REF_SECRET = os.getenv("BULK_FIX_SECRET", "bulk-fix").encode()
STALE_AFTER_SECONDS = 180
KEEP_JOBS_PER_SHOP = 20
MAX_CSV_BYTES = 5 * 1024 * 1024
MAX_ROWS = 20000
MAX_TASKS = 5000
MAX_STORED_RESULTS = 2000
ACTIVE_STATUSES = {"queued", "running"}

_SHOP_RE = re.compile(r"^[a-z0-9][a-z0-9-]*\.myshopify\.com$")
_PRODUCT_GID_RE = re.compile(r"^gid://shopify/Product/[0-9]+$")
_HANDLE_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_HTTPS_RE = re.compile(r"^https://\S+$", re.I)

# action -> (label shown in reports, hint shown in the template)
FIXES = {
    "update_product_handle": ("Product URL", "new URL handle: lowercase letters, numbers, hyphens"),
    "set_metafield": ("Attributes", "fill attribute_name, attribute_type and new_value"),
    "set_product_type": ("Product type", "a specific category"),
    "update_product_type": ("Product type", "a specific category"),
    "update_product_description": ("Description", "COMPLETE new description, replaces the current one"),
    "review_product_claim": ("Product claim", "COMPLETE reviewed description, replaces the current one"),
    "update_product_title": ("Title", "new product title"),
    "rename_product_option": ("Option name", "what the values describe, e.g. Size"),
    "generate_sku": ("SKU", "unique SKU for this variant"),
    "update_sku": ("SKU", "new unique SKU for this variant"),
    "set_gtin": ("GTIN", "8, 12, 13 or 14 digits"),
    "set_mpn": ("MPN", "manufacturer part number"),
    "fix_variant_options": ("Option values", "real value for this option"),
    "set_variant_price": ("Price", "greater than 0, e.g. 499.00"),
    "set_product_image": ("Product image", "fill the URL row and the alt text row"),
    "set_product_image_alt": ("Image alt text", "describe what the image shows"),
    "set_guardrail_metafield": ("Age and warning details", "fill the age and/or warning row"),
}

VARIANT_OPTIONS_SOLVABLE = {
    "incomplete_selected_options",
    "inconsistent_variant_options",
    "inconsistent_option_values",
    "generic_option_value",
}

# What the user sees. "ref" is one opaque column that carries every technical id.
COLUMNS = [
    "product_title", "fix", "item", "current_value", "new_value",
    "attribute_name", "attribute_type", "ref",
]

SINGLE_FIELD = {
    "update_product_handle": "handle",
    "set_product_type": "product_type",
    "update_product_type": "product_type",
    "update_product_title": "title",
    "update_product_description": "description_html",
    "review_product_claim": "description_html",
}


class RowError(Exception):
    pass


# ---------------------------------------------------------------------
# Signed row reference (hides product/variant/option/image/issue ids)
# ---------------------------------------------------------------------

def _sign(raw: bytes) -> bytes:
    return hmac.new(REF_SECRET, raw, hashlib.sha256).digest()[:16]


def _make_ref(shop: str, product_id: str, issue: dict[str, Any], action: str,
              sub: str = "", sub2: str = "") -> str:
    payload = [
        shop, product_id, issue.get("check_id") or "", issue.get("issue_type") or "",
        str(issue.get("id") or ""), action, sub or "", sub2 or "",
    ]
    raw = zlib.compress(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    token = base64.urlsafe_b64encode(_sign(raw) + raw).decode().rstrip("=")
    return "r1." + token


def _read_ref(ref: str, shop: str) -> list[str]:
    bad = RowError("The ref column is missing or was changed. Do not edit it, and use the downloaded template.")
    if not ref.startswith("r1."):
        raise bad
    try:
        token = ref[3:]
        data = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4))
        sig, raw = data[:16], data[16:]
        if not hmac.compare_digest(sig, _sign(raw)):
            raise bad
        payload = json.loads(zlib.decompress(raw).decode("utf-8"))
        if not isinstance(payload, list) or len(payload) != 8:
            raise bad
    except RowError:
        raise
    except Exception:
        raise bad from None
    if payload[0] != shop:
        raise RowError("This row belongs to a different store. Download the template from this store.")
    return [str(p) for p in payload[1:]]


# ---------------------------------------------------------------------
# Template
# ---------------------------------------------------------------------

def _variant_label(v: dict[str, Any]) -> str:
    label = v.get("title") or " / ".join(
        str(o.get("value", "")) for o in v.get("selected_options") or []
    ) or "Variant"
    return f"{label} · {v['sku']}" if v.get("sku") else label


def _fixable_issues(product: dict[str, Any]):
    seen: set[tuple[Any, str]] = set()
    for issue in product.get("issues") or []:
        if issue.get("fix_mode") == "unsupported":
            continue
        action = issue.get("fix_action")
        if action not in FIXES:
            continue
        if action == "fix_variant_options" and issue.get("issue_type") not in VARIANT_OPTIONS_SOLVABLE:
            continue
        key = (issue.get("check_id"), action)
        if key in seen:
            continue
        seen.add(key)
        yield issue


def _rows_for_product(product: dict[str, Any], shop: str) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    pid = product.get("product_id") or ""
    title = product.get("title") or ""

    for issue in _fixable_issues(product):
        action = issue["fix_action"]
        label, hint = FIXES[action]

        def add(item: str = "", current: Any = "", sub: str = "", sub2: str = "") -> None:
            rows.append({
                "product_title": title,
                "fix": f"{label} - {hint}",
                "item": item,
                "current_value": "" if current is None else str(current),
                "new_value": "",
                "attribute_name": "",
                "attribute_type": "",
                "ref": _make_ref(shop, pid, issue, action, sub, sub2),
            })

        if action == "update_product_handle":
            add()
        elif action == "update_product_title":
            add(current=product.get("title"))
        elif action in ("set_product_type", "update_product_type"):
            add(current=product.get("product_type"))
        elif action in ("update_product_description", "review_product_claim"):
            add()
        elif action == "set_metafield":
            for n in range(1, 6):
                add(item=f"Attribute {n} (copy a row for more)")
        elif action == "set_guardrail_metafield":
            add(item="Minimum age (0-120)", sub="age")
            add(item="Warning text", sub="warning")
        elif action == "set_product_image":
            add(item="Image URL (https)", sub="url")
            add(item="Image alt text", sub="alt")
        elif action == "rename_product_option":
            for o in issue.get("affected_options") or []:
                add(item="Values: " + ", ".join(map(str, o.get("values") or [])),
                    current=o.get("name"), sub=o.get("id"))
        elif action in ("generate_sku", "update_sku"):
            for v in issue.get("affected_variants") or []:
                add(item=_variant_label(v), current=v.get("sku"), sub=v.get("id"))
        elif action == "set_variant_price":
            for v in issue.get("affected_variants") or []:
                try:
                    cur = str(v.get("price")) if Decimal(str(v.get("price"))) > 0 else ""
                except (InvalidOperation, ValueError):
                    cur = ""
                add(item=_variant_label(v), current=cur, sub=v.get("id"))
        elif action in ("set_gtin", "set_mpn"):
            for v in issue.get("affected_variants") or []:
                add(item=_variant_label(v), sub=v.get("id"))
        elif action == "set_product_image_alt":
            for img in issue.get("affected_images") or []:
                if (img.get("alt") or "").strip():
                    continue
                add(item=img.get("url") or "Image", sub=img.get("id"))
        elif action == "fix_variant_options":
            for v in issue.get("affected_variants") or []:
                for o in v.get("selected_options") or []:
                    add(item=f"{_variant_label(v)} · {o.get('name')}",
                        current=o.get("value"), sub=v.get("id"), sub2=o.get("name"))
    return rows


@router.get("/template")
def download_template(shop_domain: str) -> Response:
    shop = _shop(shop_domain)
    listing = audit_repo.get_all_unique_products(shop)

    out: list[dict[str, str]] = []
    for item in listing.get("products") or []:
        pid = item.get("product_id")
        if not pid:
            continue
        full = item if item.get("issues") else audit_repo.get_unique_product(
            shop_domain=shop, product_id=pid
        )
        if full:
            out.extend(_rows_for_product(full, shop))

    if not out:
        raise HTTPException(status_code=404, detail="No fixable issues found. Run an audit first.")

    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=COLUMNS)
    writer.writeheader()
    writer.writerows(out)
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d-%H%M")
    return Response(
        content="\ufeff" + buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="propero-bulk-fix-template-{stamp}.csv"',
            "X-Row-Count": str(len(out)),
        },
    )


# ---------------------------------------------------------------------
# Parsing -> tasks
# ---------------------------------------------------------------------

def _normalize_gtin(raw: str) -> str:
    v = raw.replace(" ", "").replace("-", "")
    if "." in v or re.search(r"[eE][+-]?\d", v):
        raise RowError(
            "GTIN looks converted by Excel (scientific notation/decimal). "
            "Format the column as Text and re-enter it."
        )
    if not v.isdigit():
        raise RowError("GTIN must contain digits only.")
    if _is_valid_gtin(v):
        return v
    for n in (8, 12, 13, 14):  # Excel drops leading zeros
        if len(v) < n and _is_valid_gtin(v.zfill(n)):
            return v.zfill(n)
    raise RowError("Not a valid GTIN (8, 12, 13 or 14 digits with a valid check digit).")


def _consume(row: dict[str, str], line: int, tasks: dict[tuple, dict[str, Any]], shop: str) -> bool:
    """Add one row to its task. Returns False when the row is intentionally skipped."""
    product_id, check_id, issue_type, action, issue_id, sub, sub2 = _read_ref(row.get("ref", ""), shop)

    if action not in FIXES:
        raise RowError("Unknown fix in ref. Do not edit the ref column.")
    if not _PRODUCT_GID_RE.fullmatch(product_id):
        raise RowError("Invalid product reference. Do not edit the ref column.")
    definition = get_issue_definition(check_id, issue_type)
    if (
        not definition
        or definition.get("fix_action") != action
        or definition.get("scope") == "store"
        or definition.get("fix_mode") == "unsupported"
    ):
        raise RowError("This row no longer matches a supported fix. Download a fresh template.")

    value = row.get("new_value", "")
    if not (value or row.get("attribute_name")):
        return False

    base = (product_id, check_id, issue_type, action)

    def task(extra: tuple = ()) -> dict[str, Any]:
        key = base + extra
        t = tasks.get(key)
        if t is None:
            t = tasks[key] = {
                "action": action, "label": FIXES[action][0],
                "check_id": check_id, "issue_type": issue_type,
                "issue_id": issue_id, "product_id": product_id,
                "product_title": row.get("product_title", ""),
                "kwargs": {}, "rows": [],
            }
        t["rows"].append(line)
        return t

    existing = tasks.get(base)

    if action in SINGLE_FIELD:
        if existing:
            raise RowError("Only one row per product is allowed for this fix.")
        if action == "update_product_handle":
            value = value.lower()
            if not _HANDLE_RE.fullmatch(value):
                raise RowError("Handle: lowercase letters, numbers and single hyphens only.")
        task()["kwargs"][SINGLE_FIELD[action]] = value

    elif action in ("generate_sku", "update_sku"):
        variants = existing["kwargs"]["variants"] if existing else []
        if any(v["id"] == sub for v in variants):
            raise RowError("This variant appears more than once.")
        if value.lower() in {v["sku"].lower() for v in variants}:
            raise RowError("The same SKU is used twice for this product.")
        task()["kwargs"].setdefault("variants", []).append({"id": sub, "sku": value})

    elif action == "set_variant_price":
        variants = existing["kwargs"]["variants"] if existing else []
        if any(v["id"] == sub for v in variants):
            raise RowError("This variant appears more than once.")
        try:
            price = Decimal(value)
        except InvalidOperation:
            raise RowError("Price must be a plain number like 499.00 (no commas or symbols).") from None
        if not price.is_finite() or price <= 0:
            raise RowError("Price must be greater than zero.")
        task()["kwargs"].setdefault("variants", []).append({"id": sub, "price": format(price, "f")})

    elif action in ("set_gtin", "set_mpn"):
        if base + (sub,) in tasks:
            raise RowError("This variant appears more than once.")
        if action == "set_gtin":
            task((sub,))["kwargs"].update(variant_id=sub, gtin=_normalize_gtin(value))
        else:
            task((sub,))["kwargs"].update(variant_id=sub, mpn=value)

    elif action == "fix_variant_options":
        if row.get("current_value") and value == row["current_value"]:
            return False
        mapping = existing["kwargs"].get("variant_option_values", {}) if existing else {}
        if sub2 in mapping.get(sub, {}):
            raise RowError("This variant/option appears more than once.")
        task()["kwargs"].setdefault("variant_option_values", {}).setdefault(sub, {})[sub2] = value

    elif action == "set_product_image_alt":
        alts = existing["kwargs"].get("image_alts", {}) if existing else {}
        if sub in alts:
            raise RowError("This image appears more than once.")
        task()["kwargs"].setdefault("image_alts", {})[sub] = value

    elif action == "set_metafield":
        key = row.get("attribute_name", "")
        mtype = row.get("attribute_type", "")
        if not key:
            raise RowError("attribute_name is required when new_value is filled.")
        if not value:
            raise RowError("new_value is required when attribute_name is filled.")
        if not mtype:
            raise RowError("attribute_type is required (e.g. single_line_text_field).")
        attrs = existing["kwargs"].get("attributes", []) if existing else []
        if any(a["key"] == key for a in attrs):
            raise RowError(f"'{key}' appears more than once for this product.")
        if len(attrs) >= 25:
            raise RowError("At most 25 attributes per product per import.")
        task()["kwargs"].setdefault("attributes", []).append(
            {"namespace": "details", "key": key, "type": mtype, "value": value}
        )

    elif action == "set_guardrail_metafield":
        kwargs = existing["kwargs"] if existing else {}
        if sub == "age":
            if "minimum_age" in kwargs:
                raise RowError("Minimum age appears more than once for this product.")
            try:
                d = Decimal(value)
            except InvalidOperation:
                raise RowError("Minimum age must be a whole number from 0 to 120.") from None
            if not d.is_finite() or d != d.to_integral_value() or not 0 <= d <= 120:
                raise RowError("Minimum age must be a whole number from 0 to 120.")
            task()["kwargs"]["minimum_age"] = int(d)
        else:
            if "warning_text" in kwargs:
                raise RowError("Warning text appears more than once for this product.")
            task()["kwargs"]["warning_text"] = value

    elif action == "rename_product_option":
        if row.get("current_value") and value == row["current_value"]:
            return False
        if base + (sub,) in tasks:
            raise RowError("This option appears more than once.")
        task((sub,))["kwargs"].update(option_id=sub, new_name=value)

    elif action == "set_product_image":
        kwargs = existing["kwargs"] if existing else {}
        if sub == "url":
            if "image_url" in kwargs:
                raise RowError("Image URL appears more than once for this product.")
            if not _HTTPS_RE.fullmatch(value):
                raise RowError("Image URL must be a public https:// link.")
            task()["kwargs"]["image_url"] = value
        else:
            if "alt_text" in kwargs:
                raise RowError("Image alt text appears more than once for this product.")
            task()["kwargs"]["alt_text"] = value

    return True


def parse_import(csv_text: str, shop: str) -> dict[str, Any]:
    if len(csv_text.encode("utf-8")) > MAX_CSV_BYTES:
        raise ValueError("File is too large (max 5 MB).")
    text = csv_text.lstrip("\ufeff")
    if not text.strip():
        raise ValueError("The file is empty.")

    first = text.splitlines()[0]
    if first.count("\t") > max(first.count(","), first.count(";")):
        delim = "\t"
    else:
        delim = ";" if first.count(";") > first.count(",") else ","

    reader = csv.reader(io.StringIO(text), delimiter=delim)
    header = [h.strip().lower() for h in next(reader)]
    missing = {"ref", "new_value"} - set(header)
    if missing:
        raise ValueError(
            f"Missing column(s): {', '.join(sorted(missing))}. Please use the downloaded template."
        )

    tasks: dict[tuple, dict[str, Any]] = {}
    errors: list[dict[str, Any]] = []
    skipped = rows_read = 0

    for line, cells in enumerate(reader, start=2):  # matches spreadsheet row numbers
        if not any((c or "").strip() for c in cells):
            continue
        rows_read += 1
        if rows_read > MAX_ROWS:
            raise ValueError(f"Too many rows (max {MAX_ROWS}).")
        row = {h: (c or "").strip() for h, c in zip(header, cells)}
        try:
            if not _consume(row, line, tasks, shop):
                skipped += 1
        except RowError as error:
            errors.append({"row": line, "message": str(error)})

    # New product image needs both the URL row and the alt text row.
    for key in [k for k, t in tasks.items() if t["action"] == "set_product_image"]:
        kw = tasks[key]["kwargs"]
        if "image_url" not in kw or "alt_text" not in kw:
            for line in tasks[key]["rows"]:
                errors.append({"row": line, "message": "Fill both the image URL row and the image alt text row."})
            del tasks[key]

    errors.sort(key=lambda e: e["row"])
    if len(tasks) > MAX_TASKS:
        raise ValueError(f"Too many fixes in one import (max {MAX_TASKS}).")
    return {"tasks": list(tasks.values()), "errors": errors, "skipped": skipped, "rows_read": rows_read}


def _parse_or_422(csv_text: str, shop: str) -> dict[str, Any]:
    try:
        return parse_import(csv_text, shop)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except Exception:
        raise HTTPException(status_code=422, detail="Could not read this file. Upload the CSV template.") from None


# ---------------------------------------------------------------------
# Job store (file based, shared across workers; token never persisted)
# ---------------------------------------------------------------------

_start_lock = threading.Lock()


def _now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def _shop(shop_domain: str) -> str:
    shop = (shop_domain or "").strip().lower()
    if not _SHOP_RE.fullmatch(shop):
        raise HTTPException(status_code=422, detail="A valid *.myshopify.com domain is required.")
    return shop


def _job_path(shop: str, job_id: str, suffix: str = ".json") -> Path:
    return JOB_DIR / f"{shop}__{job_id}{suffix}"


def _save(job: dict[str, Any]) -> None:
    JOB_DIR.mkdir(parents=True, exist_ok=True)
    job["heartbeat"] = time.time()
    path = _job_path(job["shop_domain"], job["job_id"])
    tmp = path.with_suffix(f".{uuid.uuid4().hex[:6]}.tmp")
    tmp.write_text(json.dumps(job), encoding="utf-8")
    os.replace(tmp, path)


def _reconcile(job: dict[str, Any]) -> dict[str, Any]:
    if job.get("status") in ACTIVE_STATUSES and time.time() - job.get("heartbeat", 0) > STALE_AFTER_SECONDS:
        job["status"] = "interrupted"
        job["finished_at"] = _now_iso()
        job["current"] = ""
        job["message"] = (
            "The server stopped before this import finished. Fixes already applied are kept. "
            "Upload the file again to apply the rest."
        )
        _save(job)
    return job


def _load(shop: str, job_id: str) -> dict[str, Any] | None:
    if not re.fullmatch(r"[0-9a-f]{32}", job_id or ""):
        return None
    try:
        job = json.loads(_job_path(shop, job_id).read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return None
    return _reconcile(job)


def _jobs_for_shop(shop: str) -> list[dict[str, Any]]:
    if not JOB_DIR.exists():
        return []
    jobs = []
    for path in JOB_DIR.glob(f"{shop}__*.json"):
        job = _load(shop, path.stem.split("__", 1)[1])
        if job:
            jobs.append(job)
    return sorted(jobs, key=lambda j: j.get("created_at", ""), reverse=True)


def _active_or_latest(shop: str) -> dict[str, Any] | None:
    jobs = _jobs_for_shop(shop)
    for job in jobs:
        if job["status"] in ACTIVE_STATUSES:
            return job
    return jobs[0] if jobs else None


def _prune(shop: str) -> None:
    for job in _jobs_for_shop(shop)[KEEP_JOBS_PER_SHOP:]:
        for suffix in (".json", ".cancel"):
            _job_path(shop, job["job_id"], suffix).unlink(missing_ok=True)


# ---------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------

def _mark_applied(issue_id: str, product_id: str) -> None:
    if not issue_id:
        return
    with safe_db("bulk_record_fix") as db:
        if db is None:
            return
        issue = (
            db.query(AuditIssue)
            .filter(AuditIssue.id == issue_id, AuditIssue.product_id == product_id)
            .one_or_none()
        )
        if issue is not None:
            issue.fix_status = "applied"
            issue.fixed_at = dt.datetime.now(dt.timezone.utc)
            db.commit()


def _execute(engine: FixEngine, t: dict[str, Any], shop: str, token: str) -> dict[str, Any]:
    for attempt in range(4):
        try:
            return engine.execute(
                check_id=t["check_id"], issue_type=t["issue_type"],
                product_id=t["product_id"], shop_domain=shop, access_token=token,
                merchant_approved=True, **t["kwargs"],
            )
        except ShopifyAdminAPIError as error:
            if "throttl" in str(error).lower() and attempt < 3:
                time.sleep(2 * (attempt + 1))
                continue
            raise
    raise ShopifyAdminAPIError("Shopify kept throttling the request.")


def _run_job(job: dict[str, Any], tasks: list[dict[str, Any]], token: str) -> None:
    shop = job["shop_domain"]
    engine = FixEngine()
    job["status"] = "running"
    job["started_at"] = _now_iso()
    _save(job)
    last_save = time.time()
    cancelled = False

    try:
        for t in tasks:
            if _job_path(shop, job["job_id"], ".cancel").exists():
                cancelled = True
                break

            job["current"] = f'{t["label"]} · {t["product_title"] or t["product_id"]}'
            result = {
                "rows": t["rows"], "product_id": t["product_id"],
                "product_title": t["product_title"], "fix": t["label"],
            }
            try:
                outcome = _execute(engine, t, shop, token)
                if outcome.get("success") is True:
                    result.update(status="success", message=outcome.get("message") or "Saved.")
                    mark_recent_fix(shop, t["product_id"])
                    _mark_applied(t["issue_id"], t["product_id"])
                else:
                    result.update(status="failed", message=outcome.get("message") or "Fix was not applied.")
            except (ShopifyAdminAPIError, ValueError) as error:
                result.update(status="failed", message=str(error))
            except Exception:
                result.update(status="failed", message="Unexpected error while applying this fix.")

            job["processed"] += 1
            job["succeeded" if result["status"] == "success" else "failed"] += 1
            if len(job["results"]) < MAX_STORED_RESULTS:
                job["results"].append(result)

            if time.time() - last_save >= 0.7:
                _save(job)
                last_save = time.time()
    finally:
        job["current"] = ""
        job["finished_at"] = _now_iso()
        if cancelled:
            job["status"] = "cancelled"
        elif job["failed"] == 0:
            job["status"] = "completed"
        elif job["succeeded"] == 0:
            job["status"] = "failed"
        else:
            job["status"] = "completed_with_errors"
        _save(job)
        _job_path(shop, job["job_id"], ".cancel").unlink(missing_ok=True)


# ---------------------------------------------------------------------
# API
# ---------------------------------------------------------------------

class PreviewRequest(BaseModel):
    shop_domain: str
    csv_text: str


class StartRequest(BaseModel):
    shop_domain: str
    access_token: str
    csv_text: str
    filename: str | None = None
    merchant_approved: bool = False


@router.post("/preview")
def preview_import(body: PreviewRequest) -> dict[str, Any]:
    shop = _shop(body.shop_domain)
    parsed = _parse_or_422(body.csv_text, shop)
    tasks = parsed["tasks"]
    return {
        "rows_read": parsed["rows_read"],
        "skipped_rows": parsed["skipped"],
        "tasks": len(tasks),
        "products": len({t["product_id"] for t in tasks}),
        "by_fix": dict(Counter(t["label"] for t in tasks)),
        "error_count": len(parsed["errors"]),
        "errors": parsed["errors"][:100],
    }


@router.post("/jobs", status_code=202)
def start_import(body: StartRequest):
    shop = _shop(body.shop_domain)
    if body.merchant_approved is not True:
        raise HTTPException(status_code=422, detail="Merchant approval is required.")
    if not body.access_token.strip():
        raise HTTPException(status_code=422, detail="Shopify access token is required.")

    parsed = _parse_or_422(body.csv_text, shop)
    tasks, errors = parsed["tasks"], parsed["errors"]
    if not tasks:
        detail = "Nothing to import: no filled rows found."
        if errors:
            detail = f"No valid rows to import. First problem: row {errors[0]['row']}: {errors[0]['message']}"
        raise HTTPException(status_code=422, detail=detail)

    with _start_lock:
        active = next((j for j in _jobs_for_shop(shop) if j["status"] in ACTIVE_STATUSES), None)
        if active:
            return JSONResponse(
                status_code=409,
                content={"detail": "An import is already running for this store.", "job": active},
            )

        job = {
            "job_id": uuid.uuid4().hex,
            "shop_domain": shop,
            "filename": (body.filename or "import.csv")[:200],
            "status": "queued",
            "created_at": _now_iso(),
            "started_at": None,
            "finished_at": None,
            "total": len(tasks) + len(errors),
            "processed": len(errors),
            "succeeded": 0,
            "failed": len(errors),
            "skipped_rows": parsed["skipped"],
            "current": "",
            "message": "",
            "results": [
                {"rows": [e["row"]], "product_id": "", "product_title": "",
                 "fix": f"Row {e['row']}", "status": "failed", "message": e["message"]}
                for e in errors[:500]
            ],
        }
        _save(job)

    threading.Thread(
        target=_run_job, args=(job, tasks, body.access_token.strip()), daemon=True
    ).start()
    _prune(shop)
    return {"job": job}


@router.get("/jobs/active")
def get_active_job(shop_domain: str) -> dict[str, Any]:
    """Running job if any, otherwise the most recent job (or null)."""
    return {"job": _active_or_latest(_shop(shop_domain))}


@router.get("/jobs/{job_id}")
def get_job(job_id: str, shop_domain: str) -> dict[str, Any]:
    job = _load(_shop(shop_domain), job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Import not found.")
    return {"job": job}


@router.post("/jobs/{job_id}/cancel")
def cancel_job(job_id: str, shop_domain: str) -> dict[str, Any]:
    shop = _shop(shop_domain)
    job = _load(shop, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Import not found.")
    if job["status"] in ACTIVE_STATUSES:
        _job_path(shop, job_id, ".cancel").write_text("1")
    return {"job": job}


@router.get("/jobs/{job_id}/report")
def job_report(job_id: str, shop_domain: str) -> Response:
    job = _load(_shop(shop_domain), job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Import not found.")
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["status", "fix", "product_title", "file_rows", "message"])
    for r in job.get("results", []):
        w.writerow([r["status"], r["fix"], r["product_title"],
                    " ".join(map(str, r["rows"])), r["message"]])
    return Response(
        content="\ufeff" + buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="bulk-fix-report-{job_id[:8]}.csv"'},
    )