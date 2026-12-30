# app/services/jobs.py(new)
from __future__ import annotations

import contextlib
import datetime as dt
import os
import queue
import threading
import time
import traceback
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any

from dotenv import load_dotenv

from app.core.config import get_app_settings
from app.core.database import is_db_available
from app.integrations.email_clients.ses_mail import SESMail
from app.services import plan_service
from app.services.audit_engine import audit_products
from app.services.audit_repository import audit_repo
from app.services.email_service import EmailService
from app.services.job_repository import job_repo
from app.services.product_fetcher import (
    EmptyStoreError,
    InvalidStoreURLError,
    NonShopifyStoreError,
    StoreUnreachableError,
    compact_product,
    fetch_products_public,
    normalize_store_url,
)
from app.services.report_builder import (
    LLMAuthError,
    LLMQuotaExceededError,
    LLMRateLimitError,
    LLMResponseError,
    check_agent_discovery_readiness,
    get_bedrock_adapter,
    get_llm_adapter,
)
from app.services.settings_repository import settings_repo
from app.services.shopify_admin_fetcher import (
    ShopifyAuthError,
    fetch_products_admin,
    fetch_store_context_admin,
)

load_dotenv()

PUBLIC_MAX_PRODUCTS = 10
SHOPIFY_API_VERSION = "2026-07"

email_service = EmailService(
    email_client=SESMail(
        sender_email=os.getenv("SENDER_EMAIL"),
        smtp_username=os.getenv("SES_SMTP_USERNAME"),
        smtp_password=os.getenv("SES_SMTP_PASSWORD"),
    )
)


def _now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


@dataclass
class ReportJob:
    job_id: str
    email: str
    store_url: str
    language: str = "English"
    source: str = "website"
    shop_domain: str | None = None
    access_token: str | None = None
    send_report: bool = True
    is_auto: bool = False
    status: str = "queued"
    created_at: str = field(default_factory=lambda: dt.datetime.now(dt.timezone.utc).isoformat() + "Z")
    updated_at: str = field(default_factory=lambda: dt.datetime.now(dt.timezone.utc).isoformat() + "Z")
    error: str | None = None
    error_type: str | None = None
    report: dict[str, Any] | None = None


_ERROR_CATALOGUE: list[tuple[type, str, str]] = [
    (
        plan_service.PlanLimitError,
        "plan_limit",
        "You've used all the audits on your plan for this period.",
    ),
    (
        plan_service.PlanCheckUnavailableError,
        "plan_check_failed",
        "We couldn't check your plan. Please try again.",
    ),
    (
        InvalidStoreURLError,
        "invalid_store_url",
        "The store URL you entered doesn't look valid. Please check it and try again (e.g. https://your-store.myshopify.com).",
    ),
    (
        NonShopifyStoreError,
        "non_shopify_store",
        "We couldn't find a Shopify product catalogue at that URL. Make sure the store is live and built on Shopify.",
    ),
    (
        StoreUnreachableError,
        "store_unreachable",
        "We couldn't reach that store URL. Please check that the address is correct and the store is online.",
    ),
    (
        LLMQuotaExceededError,
        "llm_quota_exceeded",
        "The AI analysis couldn't be completed because the provider's quota or token limit has been reached. Please try again later or contact support.",
    ),
    (
        LLMRateLimitError,
        "llm_rate_limited",
        "The AI provider is currently rate-limiting requests. Please wait a few minutes and try again.",
    ),
    (
        LLMResponseError,
        "llm_response_error",
        "The AI provider returned an unexpected response. Please try again — if the problem persists, contact support.",
    ),
    (
        LLMAuthError,
        "llm_auth_error",
        "There was an authentication issue with the AI provider. Please try again later — this is not an issue with your store URL.",
    ),
    (
        ShopifyAuthError,
        "shopify_auth_error",
        "Shopify rejected the app's access token. Please reopen the app from your Shopify admin to reconnect, then run the audit again.",
    ),
    (
        EmptyStoreError,
        "empty_store",
        "Your store was found but has no publicly visible products. This usually means the catalogue is password-protected, products are set to draft, or the store hasn't launched yet.",
    ),
]


def _classify_exception(error: Exception) -> tuple[str, str]:
    for exc_class, error_type, user_message in _ERROR_CATALOGUE:
        if isinstance(error, exc_class):
            return error_type, user_message
    return "internal_error", (
        "An unexpected error occurred while processing your request. "
        "Our team has been notified. Please try again later."
    )


class JobQueue:

    def __init__(self) -> None:
        self._queue: queue.Queue[str] = queue.Queue()
        self._jobs: dict[str, ReportJob] = {}
        self._lock = threading.Lock()
        self._started = False
        self._gemini_gate = threading.Semaphore(1)
        self._bedrock_gate = threading.Semaphore(2)
        self._provider_lock = threading.Lock()
        self._active_gemini = 0
        self._active_bedrock = 0

    def start(self) -> None:
        if self._started:
            return
        self._started = True
        num_workers = int(os.getenv("JOB_WORKERS", "3"))
        for i in range(num_workers):
            worker = threading.Thread(target=self._worker_loop, daemon=True, name=f"worker-{i}")
            worker.start()
        print(f"[JobQueue] Started {num_workers} workers")

    def submit(
        self,
        email: str,
        store_url: str,
        language: str = "English",
        source: str = "website",
        shop_domain: str | None = None,
        access_token: str | None = None,
        send_report: bool = True,
        is_auto: bool = False,
    ) -> ReportJob:
        job = ReportJob(
            job_id=str(uuid.uuid4()),
            email=(email or "").strip(),
            store_url=store_url,
            language=language,
            source=source,
            shop_domain=shop_domain,
            access_token=access_token,
            send_report=send_report,
            is_auto=is_auto,
        )
        job_repo.create(job.job_id, job.email, job.store_url, job.language)
        with self._lock:
            self._jobs[job.job_id] = job
        self._queue.put(job.job_id)
        return job

    def get(self, job_id: str) -> ReportJob | None:
        with self._lock:
            cached = self._jobs.get(job_id)
        if cached:
            return cached

        row = job_repo.get(job_id)
        if row is None:
            return None

        return ReportJob(
            job_id=row.job_id,
            email=row.email,
            store_url=row.store_url,
            language=getattr(row, "language", "English"),
            status=row.status,
            created_at=row.created_at.isoformat(),
            updated_at=row.updated_at.isoformat(),
            error=row.error,
            error_type=row.error_type,
            report=row.report,
        )

    def serialize(self, job: ReportJob) -> dict[str, Any]:
        data = asdict(job)
        data.pop("access_token", None)  
        return data

    def _worker_loop(self) -> None:
        while True:
            job_id = self._queue.get()
            try:
                self._process_job(job_id)
            except Exception:
                traceback.print_exc()
            finally:
                self._queue.task_done()

    def _pick_provider(self, default_provider: str, model: str):
        bedrock_enabled = os.getenv("BEDROCK_FALLBACK_ENABLED", "true").lower() == "true"

        if default_provider != "gemini" or not bedrock_enabled:
            adapter = get_llm_adapter(default_provider, model)
            gate = self._gemini_gate if default_provider == "gemini" else contextlib.nullcontext()
            return adapter, gate, default_provider

        with self._provider_lock:
            if self._active_gemini == 0:
                adapter = get_llm_adapter("gemini", model)
                self._active_gemini += 1
                return adapter, None, "gemini"

            adapter = get_bedrock_adapter()
            self._active_bedrock += 1
            return adapter, None, "bedrock"

    def _release_provider(self, provider_label: str) -> None:
        with self._provider_lock:
            if provider_label == "gemini":
                self._active_gemini = max(0, self._active_gemini - 1)
            elif provider_label == "bedrock":
                self._active_bedrock = max(0, self._active_bedrock - 1)

    def _fetch_app_data(self, job: ReportJob, max_products: int):
        """Products and store context for a Shopify app audit."""
        products = fetch_products_admin(
            shop_domain=job.shop_domain,
            access_token=job.access_token,
            max_products=max_products,
            api_version=SHOPIFY_API_VERSION,
        )
        if not products:
            raise EmptyStoreError(
                f"'{job.shop_domain}' has no products available through the Shopify Admin API."
            )
        settings_repo.refresh_token(job.shop_domain, job.access_token)

        try:
            store_context = fetch_store_context_admin(
                shop_domain=job.shop_domain,
                access_token=job.access_token,
                api_version=SHOPIFY_API_VERSION,
            )
            failed_sections = {
                k: v.get("status")
                for k, v in (store_context.get("sections") or {}).items()
                if v.get("status") != "ok"
            }
            print(f"[JOB {job.job_id}] Store context sections not ok: {failed_sections or 'none'}")
        except Exception as ctx_error:
            print(f"[JOB {job.job_id}] Store context fetch failed: {ctx_error}")
            store_context = {}

        return products, store_context

    def _process_job(self, job_id: str) -> None:
        job = self.get(job_id)
        if job is None:
            return

        print(f"[JOB {job_id}] PROCESS START ({job.source})")
        effective_provider = None
        usage_id = None
        used = 0

        try:
            self._update_job(job_id, status="processing", error=None, error_type=None)
            settings = get_app_settings()

            if job.source == "shopify_app":
                if not job.shop_domain:
                    raise ValueError("Shopify shop domain is missing.")
                if not job.access_token:
                    raise ValueError("Shopify access token is missing.")

                usage_id, max_products = plan_service.reserve(job.shop_domain)
                products, store_context = self._fetch_app_data(job, max_products)
                store_url = f"https://{job.shop_domain}"
            else:
                store_url = normalize_store_url(job.store_url)
                raw_products = fetch_products_public(store_url, settings["max_products"])
                if not raw_products:
                    raise EmptyStoreError(f"'{store_url}' has no publicly visible products.")
                products = [
                    compact_product(p, store_url)
                    for p in raw_products[:PUBLIC_MAX_PRODUCTS]
                ]
                store_context = None

            print(f"[JOB {job_id}] Fetched {len(products)} products")

            try:
                agent_discovery = check_agent_discovery_readiness(store_url)
            except Exception as discovery_error:
                print(f"[JOB {job_id}] Agent discovery check failed: {discovery_error}")
                agent_discovery = None

            model = settings["model"]
            adapter, _, effective_provider = self._pick_provider(settings["provider"], model)
            print(f"[JOB {job_id}] Routed to {effective_provider}")

            start_time = time.time()
            result = audit_products(
                raw_products=products,
                store_context=store_context,
                store_url=store_url,
                provider=effective_provider,
                model=model,
                language=job.language,
                analyzer=adapter,
            )
            report = result.report
            print(f"[JOB {job_id}] Analysis done in {time.time() - start_time:.2f}s")

            report.setdefault("provider", effective_provider)
            report.setdefault("model", model)
            report.setdefault("store_url", store_url)
            report["agent_discovery"] = agent_discovery

            self._update_job(job_id, report=report)
            used = 1  

            if job.source == "shopify_app":
                try:
                    audit_id = audit_repo.record_audit(
                        shop_domain=job.shop_domain,
                        report=report,
                        job_id=job_id,
                        provider=report.get("provider", effective_provider),
                        model=report.get("model", model),
                    )
                    print(f"[JOB {job_id}] Audit history: {audit_id or 'skipped (DB unavailable)'}")
                except Exception as audit_error:
                    print(f"[JOB {job_id}] Failed to record audit history: {audit_error}")
                    traceback.print_exc()

            if job.send_report and job.email:
                try:
                    email_service.send_report_email(
                        job.email, report, products, store_url, language=job.language
                    )
                    print(f"[JOB {job_id}] Email sent")
                except Exception as email_error:
                    print(f"[JOB {job_id}] Email failed (report still complete): {email_error}")

            self._update_job(job_id, status="completed")

        except Exception as error:
            print(f"[JOB {job_id}] FAILED: {type(error).__name__}: {error}")
            traceback.print_exc()
            error_type, user_message = _classify_exception(error)
            self._update_job(job_id, status="failed", error=user_message, error_type=error_type)

            if job.is_auto and isinstance(error, plan_service.PlanLimitError):
                settings_repo.retry_tomorrow(job.shop_domain)

            if isinstance(error, ShopifyAuthError) and job.shop_domain:
                try:
                    settings_repo.clear_token(job.shop_domain, only_if_token=job.access_token)
                except Exception as clear_error:
                    print(f"[JOB {job_id}] Could not clear stale token: {clear_error}")

        finally:
            if effective_provider:
                self._release_provider(effective_provider)
            if usage_id:
                try:
                    plan_service.set_used(usage_id, used)  # 0 refunds the audit
                except Exception:
                    traceback.print_exc()
                    
        if is_db_available():
            with self._lock:
                self._jobs.pop(job_id, None)
        print(f"[JOB {job_id}] PROCESS COMPLETED")

    def _update_job(self, job_id: str, **changes: Any) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job:
                for key, value in changes.items():
                    setattr(job, key, value)
                job.updated_at = _now_iso()
        job_repo.update(job_id, **changes)


job_queue = JobQueue()