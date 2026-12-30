# app/core/database.py(new)
from __future__ import annotations

import logging
import os
import datetime as dt
from contextlib import contextmanager

from sqlalchemy import (
    create_engine,
    Column,
    String,
    DateTime,
    Text,
    JSON,
    Boolean,
    Index,
    CheckConstraint,
)
from sqlalchemy.exc import OperationalError, SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy import ForeignKey, Integer
from sqlalchemy.orm import relationship

log = logging.getLogger(__name__)


class Base(DeclarativeBase):
    pass


class ReportRequest(Base):
    __tablename__ = "report_requests"

    job_id     = Column(String(36),  primary_key=True)
    email      = Column(String(320), nullable=False, index=True)
    store_url  = Column(String(512), nullable=False)
    language   = Column(String(64),  nullable=False, server_default="English")
    status     = Column(String(32),  nullable=False, default="queued", index=True)
    error      = Column(Text,        nullable=True)
    error_type = Column(String(64),  nullable=True)
    report     = Column(JSON,        nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False,
                        default=lambda: dt.datetime.now(dt.timezone.utc))
    updated_at = Column(DateTime(timezone=True), nullable=False,
                        default=lambda: dt.datetime.now(dt.timezone.utc),
                        onupdate=lambda: dt.datetime.now(dt.timezone.utc))


class Store(Base):
    __tablename__ = "stores"

    id            = Column(String(36),  primary_key=True)
    shop_domain   = Column(String(255), nullable=False, unique=True, index=True)
    email         = Column(String(320), nullable=True)
    installed_at  = Column(DateTime(timezone=True), nullable=False,
                           default=lambda: dt.datetime.now(dt.timezone.utc))
    last_audit_at = Column(DateTime(timezone=True), nullable=True)
    created_at    = Column(DateTime(timezone=True), nullable=False,
                           default=lambda: dt.datetime.now(dt.timezone.utc))
    updated_at    = Column(DateTime(timezone=True), nullable=False,
                           default=lambda: dt.datetime.now(dt.timezone.utc),
                           onupdate=lambda: dt.datetime.now(dt.timezone.utc))

    audits = relationship(
        "Audit",
        back_populates="store",
        cascade="all, delete-orphan",
        order_by="Audit.created_at.desc()",
    )


class StoreSettings(Base):
    __tablename__ = "store_settings"

    id                    = Column(String(36), primary_key=True)
    store_id              = Column(String(36), ForeignKey("stores.id", ondelete="CASCADE"),
                                   unique=True, nullable=False, index=True)
    notifications_enabled = Column(Boolean, nullable=False, default=True)
    notification_email    = Column(String(320), nullable=True)
    language              = Column(String(64), nullable=False, default="English")
    auto_audit_enabled    = Column(Boolean, nullable=False, default=False)
    auto_audit_frequency  = Column(String(16), nullable=False, default="monthly")
    auto_reaudit_enabled  = Column(Boolean, nullable=False, default=False)
    access_token_enc      = Column(Text, nullable=True)
    next_auto_audit_at    = Column(DateTime(timezone=True), nullable=True, index=True)
    last_auto_audit_at    = Column(DateTime(timezone=True), nullable=True)
    updated_at            = Column(DateTime(timezone=True), nullable=False,
                                   default=lambda: dt.datetime.now(dt.timezone.utc),
                                   onupdate=lambda: dt.datetime.now(dt.timezone.utc))

class ShopPlan(Base):
    __tablename__ = "shop_plans"

    shop_domain = Column(String(255), primary_key=True)
    plan = Column(String(16), nullable=False, default="free")
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: dt.datetime.now(dt.timezone.utc),
        onupdate=lambda: dt.datetime.now(dt.timezone.utc),
    )


class UsageReservation(Base):
    __tablename__ = "usage_reservations"
    __table_args__ = (
        Index(
            "ix_usage_reservations_shop_created",
            "shop_domain",
            "created_at",
        ),
        CheckConstraint(
            "reserved_analyses > 0",
            name="ck_usage_reservation_positive_reserved",
        ),
        CheckConstraint(
            "actual_analyses >= 0",
            name="ck_usage_reservation_nonnegative_actual",
        ),
        CheckConstraint(
            "actual_analyses <= reserved_analyses",
            name="ck_usage_reservation_actual_lte_reserved",
        ),
        CheckConstraint(
            "status IN ('reserved', 'completed', 'released', 'expired')",
            name="ck_usage_reservation_valid_status",
        ),
    )

    id = Column(String(36), primary_key=True)

    shop_domain = Column(
        String(255),
        nullable=False,
        index=True,
    )

    reserved_analyses = Column(
        Integer,
        nullable=False,
    )

    actual_analyses = Column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )

    status = Column(
        String(20),
        nullable=False,
        default="reserved",
        server_default="reserved",
        index=True,
    )

    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: dt.datetime.now(dt.timezone.utc),
    )

    completed_at = Column(
        DateTime(timezone=True),
        nullable=True,
    )

    expires_at = Column(
        DateTime(timezone=True),
        nullable=True,
        index=True,
    )

    
class Audit(Base):
    __tablename__ = "audits"

    id                = Column(String(36),  primary_key=True)
    store_id          = Column(String(36),  ForeignKey("stores.id", ondelete="CASCADE"), nullable=False, index=True)
    job_id            = Column(String(36),  ForeignKey("report_requests.job_id"), nullable=True)
    status            = Column(String(32),  nullable=False, default="completed")
    overall_score     = Column(Integer,     nullable=True)
    dimension_scores  = Column(JSON,        nullable=False, default=dict)
    products_scanned  = Column(Integer,     nullable=False, default=0)
    issues_found      = Column(Integer,     nullable=False, default=0)
    provider          = Column(String(64),  nullable=True)
    model             = Column(String(64),  nullable=True)
    created_at        = Column(DateTime(timezone=True), nullable=False, index=True,
                               default=lambda: dt.datetime.now(dt.timezone.utc))

    store = relationship("Store", back_populates="audits")
    report_request = relationship("ReportRequest")  

    products = relationship(
        "AuditProduct",
        back_populates="audit",
        cascade="all, delete-orphan",
        order_by="AuditProduct.score.asc()",
    )
    store_recommendations = relationship(
        "AuditStoreRecommendation",
        back_populates="audit",
        cascade="all, delete-orphan",
    )
    agent_discovery = relationship(
        "AuditAgentDiscovery",
        back_populates="audit",
        uselist=False,  
        cascade="all, delete-orphan",
    )
    issues = relationship(
        "AuditIssue",
        back_populates="audit",
        cascade="all, delete-orphan",
    )


class AuditProduct(Base):
    __tablename__ = "audit_products"

    id                  = Column(String(36),  primary_key=True)
    audit_id            = Column(String(36),  ForeignKey("audits.id", ondelete="CASCADE"), nullable=False, index=True)
    product_id          = Column(String(255), nullable=False, index=True)
    title               = Column(String(512), nullable=True)
    image_url           = Column(String(2048), nullable=True)
    score               = Column(Integer,     nullable=True, index=True)
    issue_count         = Column(Integer,     nullable=False, default=0)
    high_priority_count = Column(Integer,     nullable=False, default=0)
    agent_summary       = Column(Text,        nullable=True)
    missing_enrichments = Column(JSON,        nullable=False, default=list)

    audit = relationship("Audit", back_populates="products")


class AuditStoreRecommendation(Base):
    __tablename__ = "audit_store_recommendations"

    id                        = Column(String(36), primary_key=True)
    audit_id                  = Column(String(36), ForeignKey("audits.id", ondelete="CASCADE"), nullable=False, index=True)
    check_id                  = Column(String(128), nullable=True, index=True)
    enrichment                = Column(Text,       nullable=True)
    priority                  = Column(String(16), nullable=True)
    why_it_matters_for_agents = Column(Text,       nullable=True)
    example                   = Column(Text,       nullable=True)
    affected_product_ids      = Column(JSON,       nullable=False, default=list)

    audit = relationship("Audit", back_populates="store_recommendations")


class AuditAgentDiscovery(Base):
    __tablename__ = "audit_agent_discovery"

    audit_id             = Column(String(36), ForeignKey("audits.id", ondelete="CASCADE"), primary_key=True)
    summary              = Column(Text,    nullable=True)
    templates_customized = Column(Integer, nullable=True)
    templates_total      = Column(Integer, nullable=True)
    files                = Column(JSON,    nullable=True)
    recommendations      = Column(JSON,    nullable=True)

    audit = relationship("Audit", back_populates="agent_discovery")


_engine = None
_SessionLocal = None


def get_engine():
    global _engine, _SessionLocal
    if _engine is None:
        url = os.getenv("DATABASE_URL")
        if url:
            try:
                _engine = create_engine(
                    url,
                    pool_pre_ping=True,
                    pool_size=5,
                    max_overflow=10,
                    echo=False,
                )
                _SessionLocal = sessionmaker(bind=_engine, autoflush=False, autocommit=False)
            except Exception as e:
                log.error("Failed to initialize database engine configuration: %s", e)
                return None
    return _engine

class AuditIssue(Base):
    __tablename__ = "audit_issues"

    id = Column(String(36), primary_key=True)
    audit_id = Column(
        String(36),
        ForeignKey("audits.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    store_id = Column(
        String(36),
        ForeignKey("stores.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    check_id = Column(String(128), nullable=False, index=True)
    issue_type = Column(String(128), nullable=False, index=True)
    status = Column(String(32), nullable=False)
    description = Column(Text, nullable=False)

    product_id = Column(String(255), nullable=True, index=True)
    variant_id = Column(String(255), nullable=True)
    field = Column(String(255), nullable=True)
    affected_product_ids = Column(JSON, nullable=False, default=list)
    affected_variant_ids = Column(JSON, nullable=False, default=list)
    affected_option_ids  = Column(JSON, nullable=False, default=list)
    affected_variants    = Column(JSON, nullable=False, default=list)   # display info
    affected_images = Column(JSON, nullable=False, default=list)
    affected_options     = Column(JSON, nullable=False, default=list)   # display info
    targets              = Column(JSON, nullable=False, default=list)   # consistency issues
    product_title        = Column(String(512), nullable=True)
    product_image_url    = Column(String(2048), nullable=True)

    scope = Column(String(32), nullable=True)
    fix_mode = Column(String(32), nullable=False, default="unclassified")
    fix_action = Column(String(128), nullable=True)
    fix_status = Column(String(32), nullable=False, default="not_fixed")
    fixed_at = Column(DateTime(timezone=True), nullable=True)

    audit = relationship("Audit", back_populates="issues")

def is_db_available() -> bool:
    return get_engine() is not None


def init_db() -> None:
    engine = get_engine()
    if not engine:
        print("No DATABASE_URL set — running without database persistence.")
        return
    try:
        Base.metadata.create_all(bind=engine)
        print("Database initialised.")
    except OperationalError as e:
        log.warning("Database is configured but could not be reached at startup: %s", e)
        print("Warning: database unreachable at startup — running without persistence.")


def get_db() -> Session | None:
    get_engine()  
    if _SessionLocal is None:
        return None
    return _SessionLocal()


@contextmanager
def safe_db(operation: str, reraise: bool = False):
    if not is_db_available():
        if reraise:
            raise RuntimeError(
                f"Database unavailable during operation: {operation}"
            )
        yield None
        return

    db = get_db()

    try:
        yield db

    except Exception as exc:
        log.exception(
            "Database operation failed: %s",
            operation,
        )

        db.rollback()

        if reraise:
            raise

    finally:
        db.close()           