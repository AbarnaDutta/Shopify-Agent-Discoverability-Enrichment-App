
# migrate.py

import os
import logging

from dotenv import load_dotenv
from sqlalchemy import inspect, text

load_dotenv()

logging.basicConfig(level=logging.INFO)
log = logging.getLogger(__name__)

DATABASE_URL = os.getenv("DATABASE_URL")

if not DATABASE_URL:
    raise SystemExit("ERROR: DATABASE_URL not set in .env")


# Import the current ORM models.
# This ensures all current tables are registered in Base.metadata.
from app.core.database import Base, get_engine


engine = get_engine()

if engine is None:
    raise SystemExit("ERROR: Could not create database engine. Check DATABASE_URL.")


# ---------------------------------------------------------
# STEP 1: Create missing tables and their ORM-defined indexes
# ---------------------------------------------------------

try:
    Base.metadata.create_all(bind=engine)

    log.info("ORM table creation completed.")

except Exception:
    log.exception("Failed to create database tables.")
    raise SystemExit("Migration stopped: table creation failed.")


# ---------------------------------------------------------
# STEP 2: Legacy column migrations
# ---------------------------------------------------------

migrations = [

    # report_requests

    """
    ALTER TABLE report_requests
    ADD COLUMN IF NOT EXISTS language
    VARCHAR(64) NOT NULL DEFAULT 'English';
    """,

    """
    ALTER TABLE report_requests
    ADD COLUMN IF NOT EXISTS error_type VARCHAR(64);
    """,

    # audit_store_recommendations

    """
    ALTER TABLE audit_store_recommendations
    ADD COLUMN IF NOT EXISTS check_id VARCHAR(128);
    """,

    """
    ALTER TABLE audit_store_recommendations
    ADD COLUMN IF NOT EXISTS affected_product_ids
    JSON NOT NULL DEFAULT '[]'::json;
    """,

    # audit_issues

    """
    ALTER TABLE audit_issues
    ADD COLUMN IF NOT EXISTS field VARCHAR(255);
    """,

    """
    ALTER TABLE audit_issues
    ADD COLUMN IF NOT EXISTS affected_product_ids
    JSON NOT NULL DEFAULT '[]'::json;
    """,

    """
    ALTER TABLE audit_issues
    ADD COLUMN IF NOT EXISTS fix_status
    VARCHAR(32) NOT NULL DEFAULT 'not_fixed';
    """,

    """
    ALTER TABLE audit_issues
    ADD COLUMN IF NOT EXISTS fixed_at TIMESTAMPTZ;
    """,

    """
    ALTER TABLE audit_issues
    ADD COLUMN IF NOT EXISTS affected_variant_ids
    JSON NOT NULL DEFAULT '[]'::json;
    """,

    """
    ALTER TABLE audit_issues
    ADD COLUMN IF NOT EXISTS affected_option_ids
    JSON NOT NULL DEFAULT '[]'::json;
    """,

    """
    ALTER TABLE audit_issues
    ADD COLUMN IF NOT EXISTS affected_images
    JSON NOT NULL DEFAULT '[]'::json;
    """,

    """
    ALTER TABLE audit_issues
    ADD COLUMN IF NOT EXISTS targets
    JSON NOT NULL DEFAULT '[]'::json;
    """,

    """
    ALTER TABLE audit_issues
    ADD COLUMN IF NOT EXISTS product_title VARCHAR(512);
    """,

    """
    ALTER TABLE audit_issues
    ADD COLUMN IF NOT EXISTS product_image_url VARCHAR(2048);
    """,

    # audit_products

    """
    ALTER TABLE audit_products
    ADD COLUMN IF NOT EXISTS image_url VARCHAR(2048);
    """,
]


# ---------------------------------------------------------
# STEP 3: Execute legacy migrations transactionally
# ---------------------------------------------------------

try:
    with engine.begin() as connection:

        for index, sql in enumerate(migrations, start=1):

            connection.execute(text(sql))

            log.info(
                "Migration %s/%s completed.",
                index,
                len(migrations),
            )

except Exception:
    log.exception("Legacy column migration failed.")
    raise SystemExit(
        "Migration stopped: a legacy SQL migration failed. "
        "Check the database before retrying."
    )


# ---------------------------------------------------------
# STEP 4: Verify required tables
# ---------------------------------------------------------

required_tables = {
    "report_requests",
    "stores",
    "store_settings",
    "shop_plans",
    "usage_reservations",
    "audits",
    "audit_products",
    "audit_store_recommendations",
    "audit_agent_discovery",
    "audit_issues",
}

try:
    inspector = inspect(engine)

    existing_tables = set(inspector.get_table_names())

    missing_tables = required_tables - existing_tables

    if missing_tables:
        raise RuntimeError(
            f"Missing required tables: {sorted(missing_tables)}"
        )

    log.info("All required tables exist.")

    # Verify new plan and reservation columns.
    for table_name in ("shop_plans", "usage_reservations"):

        columns = {
            column["name"]
            for column in inspector.get_columns(table_name)
        }

        log.info(
            "%s columns: %s",
            table_name,
            sorted(columns),
        )

    # Verify reservation indexes.
    reservation_indexes = inspector.get_indexes(
        "usage_reservations"
    )

    log.info(
        "Usage reservation indexes: %s",
        [
            index["name"]
            for index in reservation_indexes
        ],
    )

except Exception:
    log.exception("Database verification failed.")
    raise SystemExit("Migration stopped: verification failed.")

finally:
    engine.dispose()


print("\nMigration completed successfully.")
print("Required tables verified:")
for table in sorted(required_tables):
    print(f"  - {table}")
