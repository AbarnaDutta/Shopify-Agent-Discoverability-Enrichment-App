# app/services/audit_repository.py
from __future__ import annotations

import uuid
import datetime as dt
from typing import Any

from sqlalchemy.orm import selectinload

from app.core.database import (
    safe_db,
    Store,
    Audit,
    AuditProduct,
    AuditStoreRecommendation,
    AuditAgentDiscovery,
    AuditIssue,
)
from app.services.fix_engine import FixEngine

def _new_id() -> str:
    return str(uuid.uuid4())

def _issue_row(issue: dict[str, Any], audit_id: str, store_id: str) -> AuditIssue:
    return AuditIssue(
        id=_new_id(),
        audit_id=audit_id,
        store_id=store_id,
        check_id=issue["check_id"],
        issue_type=issue["issue_type"],
        status=issue["status"],
        description=issue["description"],
        product_id=issue.get("product_id"),
        variant_id=issue.get("variant_id"),
        field=issue.get("field"),
        affected_product_ids=issue.get("affected_product_ids") or [],
        affected_variant_ids=issue.get("affected_variant_ids") or [],
        affected_option_ids=issue.get("affected_option_ids") or [],
        affected_variants=issue.get("affected_variants") or [],
        affected_options=issue.get("affected_options") or [],
        affected_images=issue.get("affected_images") or [],
        targets=issue.get("targets") or [],
        product_title=issue.get("product_title"),
        product_image_url=issue.get("product_image_url"),
        scope=issue.get("scope"),
        fix_mode=issue.get("fix_mode", "unclassified"),
        fix_action=issue.get("fix_action"),
    )


def _serialize_issue(issue: AuditIssue) -> dict[str, Any]:
    return {
        "id": issue.id,
        "check_id": issue.check_id,
        "issue_type": issue.issue_type,
        "status": issue.status,
        "description": issue.description,
        "product_id": issue.product_id,
        "product_title": issue.product_title,
        "product_image_url": issue.product_image_url,
        "variant_id": issue.variant_id,
        "field": issue.field,
        "affected_product_ids": issue.affected_product_ids or [],
        "affected_variant_ids": issue.affected_variant_ids or [],
        "affected_option_ids": issue.affected_option_ids or [],
        "affected_variants": issue.affected_variants or [],
        "affected_options": issue.affected_options or [],
        "affected_images": issue.affected_images or [],
        "targets": issue.targets or [],
        "scope": issue.scope,
        "fix_mode": issue.fix_mode,
        "fix_action": issue.fix_action,
        "fix_status": issue.fix_status,
    }

class AuditRepository:

    def get_or_create_store(self, shop_domain: str, email: str | None = None) -> str | None:

        with safe_db("get_or_create_store") as db:
            if db is None:
                return None

            store = db.query(Store).filter(Store.shop_domain == shop_domain).one_or_none()
            if store:
                if email and not store.email:
                    store.email = email
                    db.commit()
                return store.id

            store = Store(id=_new_id(), shop_domain=shop_domain, email=email)
            db.add(store)
            db.commit()
            return store.id

    
    
    def record_audit(
        self,
        shop_domain: str,
        report: dict[str, Any],
        job_id: str | None = None,
        provider: str | None = None,
        model: str | None = None,
        email: str | None = None,
    ) -> str | None:
        
        with safe_db("record_audit") as db:
            if db is None:
                return None

            store = db.query(Store).filter(Store.shop_domain == shop_domain).one_or_none()
            if store is None:
                store = Store(id=_new_id(), shop_domain=shop_domain, email=email)
                db.add(store)
            elif email and not store.email:
                store.email = email

            scores = report.get("readiness_scores") or {}
            products = report.get("products") or []
            store_recs = report.get("store_level_recommendations") or []
            agent_discovery = report.get("agent_discovery")

            issues = report.get("issues") or {}
            store_issues = issues.get("store") or []
            product_issues = issues.get("products") or []

            issues_found = (
                sum(len(p.get("missing_enrichments") or []) for p in products)
                + len(store_recs)
            )

            audit = Audit(
                id=_new_id(),
                job_id=job_id,
                status="completed",
                overall_score=scores.get("overall"),
                dimension_scores=scores,
                products_scanned=len(products),
                issues_found=issues_found,
                provider=report.get("provider", provider),
                model=report.get("model", model),
            )
            for issue in store_issues + product_issues:
                audit.issues.append(_issue_row(issue, audit.id, store.id))

            for p in products:
                enrichments = p.get("missing_enrichments") or []
                audit.products.append(AuditProduct(
                    id=_new_id(),
                    product_id=str(p.get("product_id") or p.get("id") or ""),
                    title=p.get("title"),
                    image_url=p.get("image_url"),
                    score=p.get("score"),
                    issue_count=len(enrichments),
                    high_priority_count=sum(1 for r in enrichments if r.get("priority") == "high"),
                    missing_enrichments=enrichments,
                ))

            for r in store_recs:
                audit.store_recommendations.append(
                    AuditStoreRecommendation(
                        id=_new_id(),
                        check_id=r.get("check_id"),
                        enrichment=r.get("enrichment"),
                        priority=r.get("priority"),
                        why_it_matters_for_agents=r.get("why_it_matters_for_agents"),
                        example=r.get("example"),
                        affected_product_ids=r.get("affected_product_ids") or [],
                    )
                )

            if agent_discovery:
                audit.agent_discovery = AuditAgentDiscovery(
                    summary=agent_discovery.get("summary"),
                    templates_customized=agent_discovery.get("templates_customized"),
                    templates_total=agent_discovery.get("templates_total"),
                    files=agent_discovery.get("files"),
                    recommendations=agent_discovery.get("recommendations"),
                )

            store.audits.append(audit)  
            store.last_audit_at = dt.datetime.now(dt.timezone.utc)

            db.add(store)
            db.commit()
            return audit.id


    def get_latest_audit(self, shop_domain: str) -> dict[str, Any] | None:

        with safe_db("get_latest_audit") as db:
            if db is None:
                return None
            store = db.query(Store).filter(Store.shop_domain == shop_domain).one_or_none()
            if store is None:
                return None
            audit = (
                db.query(Audit)
                .options(
                    selectinload(Audit.products),
                    selectinload(Audit.store_recommendations),
                    selectinload(Audit.agent_discovery),
                    selectinload(Audit.issues),
                )
                .filter(Audit.store_id == store.id)
                .order_by(Audit.created_at.desc())
                .first()
            )
            return self._serialize_audit(audit, include_children=True) if audit else None

    def list_audits(
        self,
        shop_domain: str,
        page: int = 1,
        page_size: int = 5,
    ) -> dict[str, Any]:

        with safe_db("list_audits") as db:
            if db is None:
                return {
                    "items": [],
                    "page": page,
                    "page_size": page_size,
                    "total": 0,
                    "total_pages": 0,
                }

            store = (
                db.query(Store)
                .filter(Store.shop_domain == shop_domain)
                .one_or_none()
            )

            if store is None:
                return {
                    "items": [],
                    "page": page,
                    "page_size": page_size,
                    "total": 0,
                    "total_pages": 0,
                }
            query = (
                db.query(Audit)
                .filter(Audit.store_id == store.id)
                .order_by(Audit.created_at.desc())
            )

            total = query.count()

            total_pages = (
                (total + page_size - 1) // page_size
                if total > 0
                else 0
            )

            page_size = min(page_size, 50)
            total_pages = (total + page_size - 1) // page_size
            audits = []
            if page <= total_pages:
                audits = query.offset((total_pages - page) * page_size).limit(page_size).all()

            return {
                "items": [
                    {
                        "id": audit.id,
                        "created_at": audit.created_at.isoformat(),
                        "overall_score": audit.overall_score,
                        "products_scanned": audit.products_scanned,
                        "issues_found": audit.issues_found,
                    }
                    for audit in audits
                ],
                "page": page,
                "page_size": page_size,
                "total": total,
                "total_pages": total_pages,
            }
        
    def get_audit_products(self, audit_id: str, shop_domain: str) -> list[dict[str, Any]]:
        with safe_db("get_audit_products") as db:
            if db is None:
                return []
            audit = (
                db.query(Audit)
                .join(Store, Audit.store_id == Store.id)
                .options(selectinload(Audit.products))
                .filter(Audit.id == audit_id, Store.shop_domain == shop_domain)
                .one_or_none()
            )
            if audit is None:
                return []
            return [self._serialize_product(p) for p in audit.products]

    def get_audit_product(self, audit_id: str, product_id: str) -> dict[str, Any] | None:
        with safe_db("get_audit_product") as db:
            if db is None:
                return None
            row = (
                db.query(AuditProduct)
                .filter(AuditProduct.audit_id == audit_id, AuditProduct.product_id == product_id)
                .one_or_none()
            )
            return self._serialize_product(row) if row else None

    def get_all_unique_products(self, shop_domain: str) -> dict[str, Any]:
        with safe_db("get_all_unique_products") as db:
            if db is None:
                return {
                    "products": [],
                    "audit_count": 0,
                }

            store = (
                db.query(Store)
                .filter(Store.shop_domain == shop_domain)
                .one_or_none()
            )

            if store is None:
                return {
                    "products": [],
                    "audit_count": 0,
                }

            audits = (
                db.query(Audit)
                .filter(
                    Audit.store_id == store.id,
                    Audit.status == "completed",
                )
                .order_by(Audit.created_at.desc())
                .all()
            )

            rows = []

            for audit in audits:
                rows.extend(audit.products)

            unique_products: dict[str, AuditProduct] = {}

            for product in rows:
                product_id = str(product.product_id or "").strip()

                if not product_id:
                    continue

                if product_id not in unique_products:
                    unique_products[product_id] = product

            return {
                "products": [
                    self._serialize_product(product)
                    for product in unique_products.values()
                ],
                "audit_count": len(audits),
            }

    def get_unique_product(
        self,
        shop_domain: str,
        product_id: str,
    ) -> dict[str, Any] | None:
        with safe_db("get_unique_product") as db:
            if db is None:
                return None

            store = (
                db.query(Store)
                .filter(Store.shop_domain == shop_domain)
                .one_or_none()
            )

            if store is None:
                return None
            row = (
                db.query(AuditProduct)
                .join(Audit, AuditProduct.audit_id == Audit.id)
                .filter(
                    Audit.store_id == store.id,
                    AuditProduct.product_id == str(product_id),
                    Audit.status == "completed",
                )
                .order_by(Audit.created_at.desc())
                .first()
            )
            if row is None:
                return None

            issues = (
                db.query(AuditIssue)
                .filter(
                    AuditIssue.audit_id == row.audit_id,
                    AuditIssue.product_id == str(product_id),
                )
                .all()
            )

            product = self._serialize_product(row)

            fix_engine = FixEngine()

            product["issues"] = []

            for issue in issues:
                issue_data = _serialize_issue(issue)

                if issue.fix_action == "update_product_handle":
                    suggestion = fix_engine.suggest_product_handle(
                        product_title=row.title or "",
                    )
                    issue_data["suggested_handle"] = suggestion["suggested_handle"]

                elif issue.fix_action == "generate_sku":
                    for variant in issue_data.get("affected_variants") or []:
                        suggestion = fix_engine.suggest_sku(
                            product_title=row.title or "",
                            selected_options=variant.get("selected_options") or [],
                        )
                        variant["suggested_sku"] = suggestion["suggested_sku"]

                product["issues"].append(issue_data)

            return product
    def get_audit_issues(self, audit_id: str) -> list[dict[str, Any]]:
        with safe_db("get_audit_issues") as db:
            if db is None:
                return []

            audit = (
                db.query(Audit)
                .options(selectinload(Audit.issues))
                .filter(Audit.id == audit_id)
                .one_or_none()
            )

            if audit is None:
                return []

            return [_serialize_issue(i) for i in audit.issues]

    def _serialize_audit(self, audit: Audit, include_children: bool = False) -> dict[str, Any]:
        data = {
            "id": audit.id,
            "status": audit.status,
            "overall_score": audit.overall_score,
            "dimension_scores": audit.dimension_scores,
            "products_scanned": audit.products_scanned,
            "issues_found": audit.issues_found,
            "provider": audit.provider,
            "model": audit.model,
            "created_at": audit.created_at.isoformat(),
        }
        if include_children:
            data["issues"] = [_serialize_issue(i) for i in audit.issues]

            data["products"] = [self._serialize_product(p) for p in audit.products]
            data["store_level_recommendations"] = [
                {
                    "check_id": r.check_id,
                    "enrichment": r.enrichment,
                    "priority": r.priority,
                    "why_it_matters_for_agents": r.why_it_matters_for_agents,
                    "example": r.example,
                    "affected_product_ids": r.affected_product_ids or [],
                }
                for r in audit.store_recommendations
            ]
            if audit.agent_discovery:
                data["agent_discovery"] = {
                    "summary": audit.agent_discovery.summary,
                    "checked_at": audit.created_at.isoformat(),
                    "templates_customized": audit.agent_discovery.templates_customized,
                    "templates_total": audit.agent_discovery.templates_total,
                    "files": audit.agent_discovery.files,
                    "recommendations": audit.agent_discovery.recommendations,
                }
        return data

    def _serialize_product(self, p: AuditProduct) -> dict[str, Any]:
        return {
            "product_id": p.product_id,
            "title": p.title,
            "image_url": p.image_url,
            "score": p.score,
            "issue_count": p.issue_count,
            "high_priority_count": p.high_priority_count,
            "missing_enrichments": p.missing_enrichments,
        }

    def product_exists(self, shop_domain: str, product_id: str) -> bool:
        with safe_db("product_exists") as db:
            if db is None:
                return False
            return (
                db.query(AuditProduct.id)
                .join(Audit, AuditProduct.audit_id == Audit.id)
                .join(Store, Audit.store_id == Store.id)
                .filter(
                    Store.shop_domain == shop_domain,
                    AuditProduct.product_id == str(product_id),
                    Audit.status == "completed",
                )
                .first()
                is not None
            )

    def replace_product_audit(
        self,
        shop_domain: str,
        product_id: str,
        product_entry: dict[str, Any],
        issues: list[dict[str, Any]],
    ) -> bool:
        """Overwrite one product's audit result inside the latest audit that contains it."""
        with safe_db("replace_product_audit") as db:
            if db is None:
                return False

            row = (
                db.query(AuditProduct)
                .join(Audit, AuditProduct.audit_id == Audit.id)
                .join(Store, Audit.store_id == Store.id)
                .filter(
                    Store.shop_domain == shop_domain,
                    AuditProduct.product_id == str(product_id),
                    Audit.status == "completed",
                )
                .order_by(Audit.created_at.desc())
                .first()
            )
            if row is None:
                return False

            audit = db.query(Audit).filter(Audit.id == row.audit_id).one()
            old_count = row.issue_count or 0
            enrichments = product_entry.get("missing_enrichments") or []

            row.title = product_entry.get("title") or row.title
            row.image_url = product_entry.get("image_url") or row.image_url
            row.score = product_entry.get("score")
            row.issue_count = len(enrichments)
            row.high_priority_count = sum(1 for r in enrichments if r.get("priority") == "high")
            row.missing_enrichments = enrichments

            (
                db.query(AuditIssue)
                .filter(
                    AuditIssue.audit_id == audit.id,
                    AuditIssue.product_id == str(product_id),
                )
                .delete(synchronize_session=False)
            )
            for issue in issues:
                db.add(_issue_row(issue, audit.id, audit.store_id))

            audit.issues_found = max(0, (audit.issues_found or 0) - old_count + len(enrichments))
            db.commit()
            return True


audit_repo = AuditRepository()