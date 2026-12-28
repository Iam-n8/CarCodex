# --------------------------------------------------
# db_migrations.py
#
# Maintain Hub Database Migration System
#
# Purpose:
# - Track database schema changes
# - Apply migrations in a defined order
# - Preserve existing user data
# - Prevent future full database resets
# --------------------------------------------------

import re

from datetime import datetime

from sqlalchemy import (
    inspect,
    text
)

from database import (
    engine
)

from helpers.service_catalog_loader import (
    load_vehicle_service_catalog_rows,
    clean_csv_value,
    csv_int,
    csv_bool
)


# Characters Windows will not allow in a folder name.
# Used by migration 018 when it derives a house folder.

FORBIDDEN_IN_FOLDER = set(
    '<>:"/\\|?*'
)


# --------------------------------------------------
# Migration Tracking Table
# --------------------------------------------------

def ensure_migration_table():
    """
    Create the schema_migrations table if it does
    not already exist.
    """

    statement = text(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            migration_id TEXT PRIMARY KEY,
            migration_name TEXT NOT NULL,
            applied_at TEXT NOT NULL
        )
        """
    )

    with engine.begin() as connection:

        connection.execute(
            statement
        )


# --------------------------------------------------
# Table Inspection
# --------------------------------------------------

def table_exists(
    table_name: str
) -> bool:
    """
    Return True if a database table exists.
    """

    inspector = inspect(
        engine
    )

    return inspector.has_table(
        table_name
    )


# --------------------------------------------------
# Column Inspection
# --------------------------------------------------

def column_exists(
    table_name: str,
    column_name: str
) -> bool:
    """
    Return True if a column exists in a table.
    """

    if not table_exists(
        table_name
    ):

        return False

    inspector = inspect(
        engine
    )

    columns = inspector.get_columns(
        table_name
    )

    for column in columns:

        if column["name"] == column_name:

            return True

    return False


# --------------------------------------------------
# Add Column If Missing
# --------------------------------------------------

def add_column_if_missing(
    connection,
    table_name: str,
    column_name: str,
    column_definition: str
) -> bool:
    """
    Add a column only when the column does not exist.

    Returns True when a column was added.
    Returns False when the column already existed.
    """

    if column_exists(
        table_name,
        column_name
    ):

        print(
            f"Migration check: "
            f"{table_name}.{column_name} already exists"
        )

        return False

    statement = text(
        f"""
        ALTER TABLE {table_name}
        ADD COLUMN {column_name} {column_definition}
        """
    )

    connection.execute(
        statement
    )

    print(
        f"Migration added: "
        f"{table_name}.{column_name}"
    )

    return True


# --------------------------------------------------
# Applied Migration Check
# --------------------------------------------------

def migration_applied(
    migration_id: str
) -> bool:
    """
    Return True if a migration has already been applied.
    """

    ensure_migration_table()

    statement = text(
        """
        SELECT migration_id
        FROM schema_migrations
        WHERE migration_id = :migration_id
        """
    )

    with engine.connect() as connection:

        result = connection.execute(
            statement,
            {
                "migration_id": migration_id
            }
        ).first()

    return result is not None


# --------------------------------------------------
# Record Applied Migration
# --------------------------------------------------

def record_migration(
    connection,
    migration_id: str,
    migration_name: str
):
    """
    Record a successfully applied migration.
    """

    statement = text(
        """
        INSERT INTO schema_migrations (
            migration_id,
            migration_name,
            applied_at
        )
        VALUES (
            :migration_id,
            :migration_name,
            :applied_at
        )
        """
    )

    connection.execute(
        statement,
        {
            "migration_id": migration_id,
            "migration_name": migration_name,
            "applied_at": datetime.now().isoformat(
                timespec="seconds"
            )
        }
    )


# --------------------------------------------------
# Migration 001: Initial Baseline
# --------------------------------------------------

def migration_001_initial_baseline(
    connection
):
    """
    Mark the current Maintain Hub development schema
    as the initial migration baseline.

    No schema changes occur in this migration.
    """

    print(
        "Migration 001: "
        "Current schema accepted as initial baseline"
    )


# --------------------------------------------------
# Migration 002: Service Catalog Fields
# --------------------------------------------------

def migration_002_service_catalog_fields(
    connection
):
    """
    Add proper Service Catalog fields.

    Existing display_order fields remain temporarily
    for backward compatibility and page sorting.
    """

    if not table_exists(
        "service_groups"
    ):

        raise RuntimeError(
            "Migration 002 requires the "
            "service_groups table."
        )

    if not table_exists(
        "service_items"
    ):

        raise RuntimeError(
            "Migration 002 requires the "
            "service_items table."
        )

    # ----------------------------------------------
    # Service Group Fields
    # ----------------------------------------------

    add_column_if_missing(
        connection,
        "service_groups",
        "domain",
        "TEXT"
    )

    add_column_if_missing(
        connection,
        "service_groups",
        "group_code",
        "INTEGER"
    )

    add_column_if_missing(
        connection,
        "service_groups",
        "notes",
        "TEXT"
    )

    # ----------------------------------------------
    # Service Item Fields
    # ----------------------------------------------

    add_column_if_missing(
        connection,
        "service_items",
        "domain",
        "TEXT"
    )

    add_column_if_missing(
        connection,
        "service_items",
        "service_code",
        "INTEGER"
    )

    add_column_if_missing(
        connection,
        "service_items",
        "service_category",
        "TEXT"
    )

    add_column_if_missing(
        connection,
        "service_items",
        "track_for_maintenance_due",
        "BOOLEAN DEFAULT 0"
    )

    add_column_if_missing(
        connection,
        "service_items",
        "default_miles_interval",
        "INTEGER"
    )

    add_column_if_missing(
        connection,
        "service_items",
        "default_period_months",
        "INTEGER"
    )


# --------------------------------------------------
# Migration 003: Populate Service Catalog Fields
# --------------------------------------------------

def migration_003_populate_service_catalog_fields(
    connection
):
    """
    Populate the new Service Catalog database fields
    from the Vehicle domain in ServiceCatalog.csv.

    Existing records are matched using:

    ServiceGroup.display_order = CSV group_code
    ServiceItem.display_order = CSV service_code
    """

    if not table_exists(
        "service_groups"
    ):

        raise RuntimeError(
            "Migration 003 requires the "
            "service_groups table."
        )

    if not table_exists(
        "service_items"
    ):

        raise RuntimeError(
            "Migration 003 requires the "
            "service_items table."
        )

    catalog_rows = load_vehicle_service_catalog_rows()

    group_rows_updated = 0

    item_rows_updated = 0

    processed_group_keys = set()

    for row in catalog_rows:

        domain = clean_csv_value(
            row.get(
                "domain"
            )
        )

        group_code = csv_int(
            row.get(
                "group_code"
            ),
            default=0
        )

        group_name = clean_csv_value(
            row.get(
                "group_name"
            )
        )

        service_code = csv_int(
            row.get(
                "service_code"
            ),
            default=0
        )

        service_item = clean_csv_value(
            row.get(
                "service_item"
            )
        )

        service_category = clean_csv_value(
            row.get(
                "service_category"
            )
        )

        track_for_maintenance_due = csv_bool(
            row.get(
                "track_for_maintenance_due"
            )
        )

        default_miles_interval = csv_int(
            row.get(
                "default_miles_interval"
            ),
            default=0
        )

        default_period_months = csv_int(
            row.get(
                "default_period_months"
            ),
            default=0
        )

        notes = clean_csv_value(
            row.get(
                "notes"
            )
        )

        if (
            not domain
            or not group_name
            or not service_item
            or group_code == 0
            or service_code == 0
        ):

            continue

    # ----------------------------------------------
    # Superseded
    # ----------------------------------------------
    #
    # The body of this migration was lost in an
    # earlier edit: it read the CSV and wrote nothing.
    # Migration 003 is recorded as applied on every
    # existing database, and the catalog is now seeded
    # properly by migration 015, which covers every
    # domain. Do not rewrite this one - 015 is the
    # place that work belongs.
    # ----------------------------------------------

    print(
        "Migration 003: superseded by migration 015 "
        "(catalog seeding lives there)"
    )


# --------------------------------------------------
# Migration 004: Unique Service Catalog Codes
# --------------------------------------------------

def migration_004_unique_service_catalog_codes(
    connection
):
    """
    Add unique indexes for Service Catalog codes.

    Group identity:
    domain + group_code

    Service item identity:
    domain + service_code

    The same numeric code may be reused in another
    domain, but it must be unique within its domain.
    """

    if not table_exists(
        "service_groups"
    ):

        raise RuntimeError(
            "Migration 004 requires the "
            "service_groups table."
        )

    if not table_exists(
        "service_items"
    ):

        raise RuntimeError(
            "Migration 004 requires the "
            "service_items table."
        )

    # ----------------------------------------------
    # Validate Service Group Codes
    # ----------------------------------------------

    missing_group_codes = connection.execute(
        text(
            """
            SELECT COUNT(*)
            FROM service_groups
            WHERE
                domain IS NULL
                OR TRIM(domain) = ''
                OR group_code IS NULL
            """
        )
    ).scalar_one()

    if missing_group_codes > 0:

        raise RuntimeError(
            "Migration 004 cannot create the "
            "Service Group unique index because "
            f"{missing_group_codes} row(s) have a "
            "missing domain or group_code."
        )

    duplicate_group_codes = connection.execute(
        text(
            """
            SELECT
                domain,
                group_code,
                COUNT(*) AS duplicate_count
            FROM service_groups
            GROUP BY
                domain,
                group_code
            HAVING COUNT(*) > 1
            """
        )
    ).fetchall()

    if duplicate_group_codes:

        raise RuntimeError(
            "Migration 004 found duplicate "
            "Service Group codes: "
            f"{duplicate_group_codes}"
        )

    # ----------------------------------------------
    # Validate Service Item Codes
    # ----------------------------------------------

    missing_service_codes = connection.execute(
        text(
            """
            SELECT COUNT(*)
            FROM service_items
            WHERE
                domain IS NULL
                OR TRIM(domain) = ''
                OR service_code IS NULL
            """
        )
    ).scalar_one()

    if missing_service_codes > 0:

        raise RuntimeError(
            "Migration 004 cannot create the "
            "Service Item unique index because "
            f"{missing_service_codes} row(s) have a "
            "missing domain or service_code."
        )

    duplicate_service_codes = connection.execute(
        text(
            """
            SELECT
                domain,
                service_code,
                COUNT(*) AS duplicate_count
            FROM service_items
            GROUP BY
                domain,
                service_code
            HAVING COUNT(*) > 1
            """
        )
    ).fetchall()

    if duplicate_service_codes:

        raise RuntimeError(
            "Migration 004 found duplicate "
            "Service Item codes: "
            f"{duplicate_service_codes}"
        )

    # ----------------------------------------------
    # Create Unique Service Group Index
    # ----------------------------------------------

    connection.execute(
        text(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS
                ux_service_groups_domain_group_code
            ON service_groups (
                domain,
                group_code
            )
            """
        )
    )

    print(
        "Migration 004 created unique index: "
        "service_groups(domain, group_code)"
    )

    # ----------------------------------------------
    # Create Unique Service Item Index
    # ----------------------------------------------

    connection.execute(
        text(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS
                ux_service_items_domain_service_code
            ON service_items (
                domain,
                service_code
            )
            """
        )
    )

    print(
        "Migration 004 created unique index: "
        "service_items(domain, service_code)"
    )


# --------------------------------------------------
# Migration 005: Vehicle Acquisition Baseline
# --------------------------------------------------

def migration_005_vehicle_acquisition_baseline(
    connection
):
    """
    Add the vehicle acquisition baseline fields used
    by Maintenance Due when no matching completed
    service history exists.

    UI meaning:

    date_acquired:
        Date of Sale / In-Service

    mileage_at_acquisition:
        Mileage at Sale / Acquisition

    vehicle_condition:
        New or Used
    """

    if not table_exists(
        "vehicles"
    ):

        raise RuntimeError(
            "Migration 005 requires the "
            "vehicles table."
        )

    add_column_if_missing(
        connection,
        "vehicles",
        "date_acquired",
        "TEXT"
    )

    add_column_if_missing(
        connection,
        "vehicles",
        "mileage_at_acquisition",
        "INTEGER"
    )

    add_column_if_missing(
        connection,
        "vehicles",
        "vehicle_condition",
        "TEXT"
    )
# --------------------------------------------------
# Migration 006: Vehicle Purchase and Sale Prices
# --------------------------------------------------

def migration_006_vehicle_purchase_and_sale_prices(
    connection
):
    """
    Add optional vehicle purchase and sale prices.

    Values are stored as integer cents to avoid
    floating-point currency errors.

    Examples:

    Purchase price:
    $38,500.00 becomes 3850000 cents

    Sold price:
    $42,000.00 becomes 4200000 cents
    """

    if not table_exists(
        "vehicles"
    ):

        raise RuntimeError(
            "Migration 006 requires the "
            "vehicles table."
        )

    add_column_if_missing(
        connection,
        "vehicles",
        "purchase_price_cents",
        "INTEGER"
    )

    add_column_if_missing(
        connection,
        "vehicles",
        "sold_price_cents",
        "INTEGER"
    )

# --------------------------------------------------
# Migration 007: Vendor Details
# --------------------------------------------------

def migration_007_vendor_details(
    connection
):
    """
    Add structured location, domain, and rating fields
    to the Vendor table.

    Existing address_1 remains the street Address
    field for backward compatibility.

    New fields:

    city:
        Vendor city.

    state:
        Vendor state or region.

    zip_code:
        Vendor ZIP or postal code.

    domain:
        Primary Maintain Hub domain served by the
        vendor, such as Vehicle or House.

    rating:
        Optional numeric rating from 1 through 5.
    """

    if not table_exists(
        "vendors"
    ):

        raise RuntimeError(
            "Migration 007 requires the "
            "vendors table."
        )

    add_column_if_missing(
        connection,
        "vendors",
        "city",
        "TEXT"
    )

    add_column_if_missing(
        connection,
        "vendors",
        "state",
        "TEXT"
    )

    add_column_if_missing(
        connection,
        "vendors",
        "zip_code",
        "TEXT"
    )

    add_column_if_missing(
        connection,
        "vendors",
        "domain",
        "TEXT"
    )

    add_column_if_missing(
        connection,
        "vendors",
        "rating",
        "INTEGER"
    )
# --------------------------------------------------
# Migration 008: Maintenance Visit Vendor ID
# --------------------------------------------------

def migration_008_maintenance_visit_vendor_id(
    connection
):
    """
    Add a durable Vendor relationship to maintenance
    visits.

    The existing vendor text field remains as a
    historical vendor-name snapshot.

    vendor_id:
        References the Vendor record used for the
        maintenance visit.

    Existing rows remain valid because vendor_id
    is optional until the backfill migration runs.
    """

    if not table_exists(
        "maintenance_visits"
    ):

        raise RuntimeError(
            "Migration 008 requires the "
            "maintenance_visits table."
        )

    add_column_if_missing(
        connection,
        "maintenance_visits",
        "vendor_id",
        "INTEGER"
    )
# --------------------------------------------------
# Migration 009: Backfill Maintenance Visit Vendor IDs
# --------------------------------------------------

def migration_009_backfill_maintenance_visit_vendor_ids(
    connection
):
    """
    Populate maintenance_visits.vendor_id for older
    visits by matching the saved vendor-name snapshot
    to an existing Vendor record.

    Matching is:
    - Case-insensitive
    - Whitespace-trimmed
    - Exact after normalization

    Visits without a unique matching Vendor remain
    unchanged with vendor_id set to NULL.
    """

    if not table_exists(
        "maintenance_visits"
    ):

        raise RuntimeError(
            "Migration 009 requires the "
            "maintenance_visits table."
        )

    if not table_exists(
        "vendors"
    ):

        raise RuntimeError(
            "Migration 009 requires the "
            "vendors table."
        )

    updated_result = connection.execute(
        text(
            """
            UPDATE maintenance_visits
            SET vendor_id = (
                SELECT vendors.id
                FROM vendors
                WHERE
                    LOWER(TRIM(vendors.name)) =
                    LOWER(TRIM(maintenance_visits.vendor))
                LIMIT 1
            )
            WHERE
                vendor_id IS NULL
                AND vendor IS NOT NULL
                AND TRIM(vendor) != ''
                AND (
                    SELECT COUNT(*)
                    FROM vendors
                    WHERE
                        LOWER(TRIM(vendors.name)) =
                        LOWER(TRIM(maintenance_visits.vendor))
                ) = 1
            """
        )
    )

    updated_count = updated_result.rowcount

    unmatched_count = connection.execute(
        text(
            """
            SELECT COUNT(*)
            FROM maintenance_visits
            WHERE
                vendor_id IS NULL
                AND vendor IS NOT NULL
                AND TRIM(vendor) != ''
            """
        )
    ).scalar_one()

    print(
        "Migration 009 Vendor IDs updated:",
        updated_count
    )

    print(
        "Migration 009 Visits still unmatched:",
        unmatched_count
    )
# --------------------------------------------------
# Migration 010: Vehicle Baseline Preference
# --------------------------------------------------

def migration_010_vehicle_baseline_preference(
    connection
):
    """
    Add a vehicle-level preference controlling whether
    Maintenance Due may use estimated baselines when
    no exact completed service record is available.

    True:
        Use Vehicle Baseline or Odometer Baseline.

    False:
        Use completed service records only.
        Missing service history becomes History Needed.
    """

    if not table_exists(
        "vehicles"
    ):

        raise RuntimeError(
            "Migration 010 requires the "
            "vehicles table."
        )

    add_column_if_missing(
        connection,
        "vehicles",
        "use_maintenance_baseline",
        "BOOLEAN NOT NULL DEFAULT 1"
    )
# --------------------------------------------------
# Migration 011: Maintenance Setup Mode
# --------------------------------------------------

def migration_011_maintenance_setup_mode(
    connection
):
    """
    Add the Maintenance Schedule setup mode selected
    for each vehicle.

    Supported values:

    new_vehicle:
        Use the vehicle's in-service date and starting
        mileage as the initial maintenance baseline.

    purchase_reset:
        Treat the acquisition date and mileage as a
        maintenance reset point.

    as_is:
        Use exact completed service history first.
        Use odometer fallback for mileage-based items
        when exact history is unavailable.

    A NULL value means the vehicle's Maintenance
    Schedule setup has not yet been selected.
    """

    if not table_exists(
        "vehicles"
    ):

        raise RuntimeError(
            "Migration 011 requires the "
            "vehicles table."
        )

    add_column_if_missing(
        connection,
        "vehicles",
        "maintenance_baseline_mode",
        "TEXT"
    )
# --------------------------------------------------
# Migration 012: Document Domain
# --------------------------------------------------

def migration_012_document_domain(
    connection
):
    """
    Add a domain field to documents so Maintain Hub
    can support Vehicle, House, Boat, Pet, and future
    domains while keeping a single Documents table.
    """

    if not table_exists(
        "documents"
    ):

        raise RuntimeError(
            "Migration 012 requires the "
            "documents table."
        )

    add_column_if_missing(
        connection,
        "documents",
        "domain",
        "TEXT"
    )

    connection.execute(
        text(
            """
            UPDATE documents
            SET domain = 'Vehicle'
            WHERE
                domain IS NULL
                OR TRIM(domain) = ''
            """
        )
    )

    print(
        "Migration 012 populated "
        "documents.domain"
    )
    # --------------------------------------------------
# Migration 013: House Table
# --------------------------------------------------

def migration_013_house_table(
    connection
):
    """
    Create the House table.

    House is the primary entity for the House domain.

    Parcel ID is optional because some houses may be
    entered manually without a county lookup.
    """

    connection.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS houses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,

                name TEXT NOT NULL,

                parcel_id TEXT,

                address TEXT NOT NULL,
                city TEXT NOT NULL,
                county TEXT NOT NULL,
                state TEXT NOT NULL,
                zip_code TEXT NOT NULL,

                date_acquired TEXT,

                purchase_price_cents INTEGER,

                archived INTEGER NOT NULL DEFAULT 0
            )
            """
        )
    )

    print(
        "Migration 013 created houses table"
    )


# --------------------------------------------------
# Migration 014: House Property Details
# --------------------------------------------------

def migration_014_house_property_details(
    connection
):
    """
    Add property detail columns to the houses table.

    These are the fields the Add / Edit House forms
    already collect and the templates already render.
    All nullable: a property can be entered by hand
    with none of them known.
    """

    add_column_if_missing(
        connection,
        "houses",
        "property_type",
        "TEXT"
    )

    add_column_if_missing(
        connection,
        "houses",
        "bedrooms",
        "INTEGER"
    )

    add_column_if_missing(
        connection,
        "houses",
        "bathrooms",
        "REAL"
    )

    print(
        "Migration 014 added house property detail columns"
    )


# --------------------------------------------------
# Migration 015: Load Service Catalog
# --------------------------------------------------

# The catalog itself. Embedded rather than read from
# ServiceCatalog.csv so a fresh install can build a
# working catalog with no external file, and so the
# packaged app (onedir) does not depend on where a
# CSV happens to sit on disk.
#
# (domain, group_code, group_name, service_code,
#  service_item, service_type_match, service_category,
#  track_for_maintenance_due, default_miles_interval,
#  default_period_months, notes)

CATALOG_ROWS = [
    ('Vehicle', '100', 'Engine', '110', 'Oil Change', 'Oil Change', 'Maintenance', 'yes', '5000', '6', 'Default oil change interval. Owner may adjust.'),
    ('Vehicle', '100', 'Engine', '120', 'Engine Air Filter', 'Engine Air Filter', 'Maintenance', 'yes', '30000', '24', 'Replace more often in dusty conditions.'),
    ('Vehicle', '100', 'Engine', '130', 'Spark Plugs', 'Spark Plugs', 'Maintenance', 'yes', '100000', '', 'Mileage-based default. Confirm manufacturer interval.'),
    ('Vehicle', '100', 'Engine', '140', 'Coolant Flush', 'Coolant Flush', 'Maintenance', 'yes', '60000', '60', 'Inspect coolant condition and service as needed.'),
    ('Vehicle', '100', 'Engine', '150', 'Fuel Filter', 'Fuel Filter', 'Maintenance', 'yes', '30000', '36', 'May not apply to all vehicles.'),
    ('Vehicle', '100', 'Engine', '160', 'Inspect Evaporative Control System', 'Inspect Evaporative Control System', 'Inspection', 'yes', '30000', '36', 'General emissions-related inspection item.'),
    ('Vehicle', '100', 'Engine', '170', 'Drain and Refill Engine Coolant', 'Drain and Refill Engine Coolant', 'Maintenance', 'yes', '60000', '60', 'Coolant interval varies by vehicle and coolant type.'),
    ('Vehicle', '100', 'Engine', '180', 'Replace Drive Belt', 'Replace Drive Belt', 'Maintenance', 'yes', '60000', '48', 'Inspect serpentine belt accessory belts and related components.'),
    ('Vehicle', '100', 'Engine', '190', 'Other Engine Service', 'Other Engine Service', 'Other', 'no', '', '', 'Catch-all engine service item. Usually not used for Maintenance Due unless customized.'),
    ('Vehicle', '200', 'Tires', '210', 'Tread Depth Inspection', 'Tread Depth Inspection', 'Inspection', 'yes', '5000', '6', 'Inspect tread depth and tire condition.'),
    ('Vehicle', '200', 'Tires', '220', 'Tire Rotation', 'Tire Rotation', 'Maintenance', 'yes', '5000', '6', 'Rotate tires to support even tread wear.'),
    ('Vehicle', '200', 'Tires', '230', 'Tire Balance', 'Tire Balance', 'Maintenance', 'yes', '15000', '12', 'Balance tires when needed or during tire service.'),
    ('Vehicle', '200', 'Tires', '240', 'Alignment', 'Alignment', 'Maintenance', 'yes', '15000', '12', 'Check alignment if tire wear or steering pull is noticed.'),
    ('Vehicle', '200', 'Tires', '250', 'TPMS Sensor Replacement', 'TPMS Sensor Replacement', 'Repair', 'no', '', '', 'Repair or replacement item. Usually not interval-based.'),
    ('Vehicle', '200', 'Tires', '260', 'New Tires', 'New Tires', 'Replacement', 'no', '', '', 'Replacement item based on wear and age.'),
    ('Vehicle', '200', 'Tires', '290', 'Other Tire Service', 'Other Tire Service', 'Other', 'no', '', '', 'Catch-all tire service item.'),
    ('Vehicle', '300', 'Transmission', '310', 'Transmission Fluid Inspection', 'Transmission Fluid Inspection', 'Inspection', 'yes', '30000', '24', 'Inspect transmission fluid condition where applicable.'),
    ('Vehicle', '300', 'Transmission', '320', 'Transmission Fluid Flush', 'Transmission Fluid Flush', 'Maintenance', 'yes', '60000', '60', 'Interval varies by manufacturer and usage.'),
    ('Vehicle', '300', 'Transmission', '330', 'Transmission Filter', 'Transmission Filter', 'Maintenance', 'yes', '60000', '60', 'Only applies to vehicles with serviceable transmission filters.'),
    ('Vehicle', '300', 'Transmission', '340', 'DCT Transmission Canister Filter', 'DCT Transmission Canister Filter', 'Maintenance', 'yes', '36000', '36', 'Only applies to vehicles with this service requirement.'),
    ('Vehicle', '300', 'Transmission', '390', 'Transmission Other', 'Transmission Other', 'Other', 'no', '', '', 'Catch-all transmission service item.'),
    ('Vehicle', '400', 'Brakes', '410', 'Brake Inspection', 'Brake Inspection', 'Inspection', 'yes', '10000', '12', 'Inspect pads rotors calipers and brake lines.'),
    ('Vehicle', '400', 'Brakes', '420', 'Brake Fluid', 'Brake Fluid', 'Maintenance', 'yes', '', '60', 'Time-based default. Manufacturer intervals may vary.'),
    ('Vehicle', '400', 'Brakes', '430', 'Brake Pads', 'Brake Pads', 'Maintenance', 'yes', '30000', '', 'Wear-based item. Mileage interval is only a planning estimate.'),
    ('Vehicle', '400', 'Brakes', '440', 'Brake Rotors', 'Brake Rotors', 'Maintenance', 'yes', '60000', '', 'Wear-based item. Replace only when needed.'),
    ('Vehicle', '400', 'Brakes', '490', 'Other Brake Service', 'Other Brake Service', 'Other', 'no', '', '', 'Catch-all brake service item.'),
    ('Vehicle', '500', 'Suspension', '510', 'Suspension Inspection', 'Suspension Inspection', 'Inspection', 'yes', '15000', '12', 'Inspect suspension components for wear or damage.'),
    ('Vehicle', '500', 'Suspension', '520', 'Shocks', 'Shocks', 'Replacement', 'no', '', '', 'Replace based on wear ride quality or leakage.'),
    ('Vehicle', '500', 'Suspension', '530', 'Struts', 'Struts', 'Replacement', 'no', '', '', 'Replace based on wear ride quality or leakage.'),
    ('Vehicle', '500', 'Suspension', '540', 'Control Arms', 'Control Arms', 'Repair', 'no', '', '', 'Repair or replacement item.'),
    ('Vehicle', '500', 'Suspension', '550', 'Ball Joints', 'Ball Joints', 'Repair', 'no', '', '', 'Repair or replacement item.'),
    ('Vehicle', '500', 'Suspension', '560', 'Tie Rods', 'Tie Rods', 'Repair', 'no', '', '', 'Repair or replacement item.'),
    ('Vehicle', '500', 'Suspension', '570', 'Sway Bar Links', 'Sway Bar Links', 'Repair', 'no', '', '', 'Repair or replacement item.'),
    ('Vehicle', '500', 'Suspension', '580', 'Bushings', 'Bushings', 'Repair', 'no', '', '', 'Repair or replacement item.'),
    ('Vehicle', '500', 'Suspension', '590', 'Other Suspension Service', 'Other Suspension Service', 'Other', 'no', '', '', 'Catch-all suspension service item.'),
    ('Vehicle', '600', 'Exhaust', '610', 'Exhaust Inspection', 'Exhaust Inspection', 'Inspection', 'yes', '30000', '24', 'Inspect exhaust system for leaks corrosion or damage.'),
    ('Vehicle', '600', 'Exhaust', '620', 'Muffler', 'Muffler', 'Repair', 'no', '', '', 'Repair or replacement item.'),
    ('House', '100', 'HVAC', '110', 'HVAC Filter Replacement', 'HVAC Filter Replacement', 'Maintenance', 'yes', '0', '3', 'Replace HVAC air filter.'),
    ('House', '100', 'HVAC', '120', 'HVAC System Inspection', 'HVAC System Inspection', 'Inspection', 'yes', '0', '12', 'Inspect HVAC system operation.'),
    ('House', '100', 'HVAC', '130', 'Condensate Drain Line Flush', 'Condensate Drain Line Flush', 'Maintenance', 'yes', '0', '6', 'Flush the AC condensate drain to prevent clogs and water damage.'),
    ('House', '100', 'HVAC', '140', 'Evaporator and Condenser Coil Cleaning', 'Evaporator and Condenser Coil Cleaning', 'Maintenance', 'yes', '0', '24', 'Clean coils to maintain efficiency.'),
    ('House', '100', 'HVAC', '190', 'Other HVAC Service', 'Other HVAC Service', 'Other', 'no', '0', '', 'Catch-all HVAC service item.'),
    ('House', '200', 'Plumbing', '210', 'Water Heater Flush', 'Water Heater Flush', 'Maintenance', 'yes', '0', '12', 'Flush water heater tank if applicable.'),
    ('House', '200', 'Plumbing', '220', 'Water Heater Anode Rod Replacement', 'Water Heater Anode Rod Replacement', 'Maintenance', 'yes', '0', '48', 'Extends tank life. Not applicable to tankless units.'),
    ('House', '200', 'Plumbing', '230', 'Water Heater Replacement', 'Water Heater Replacement', 'Replacement', 'no', '0', '', 'Replacement item based on age and condition.'),
    ('House', '200', 'Plumbing', '240', 'Plumbing Repair', 'Plumbing Repair', 'Repair', 'no', '0', '', 'Repair item for leaks and fixtures.'),
    ('House', '200', 'Plumbing', '250', 'Plumbing System Inspection', 'Plumbing System Inspection', 'Inspection', 'yes', '0', '12', 'Inspect supply lines, shutoff valves and visible drains.'),
    ('House', '200', 'Plumbing', '260', 'Sump Pump Test', 'Sump Pump Test', 'Maintenance', 'yes', '0', '6', 'Test float and discharge. Test before wet season.'),
    ('House', '200', 'Plumbing', '270', 'Water Softener Service', 'Water Softener Service', 'Maintenance', 'yes', '0', '12', 'Check salt level and regenerate settings.'),
    ('House', '200', 'Plumbing', '290', 'Other Plumbing Service', 'Other Plumbing Service', 'Other', 'no', '0', '', 'Catch-all plumbing service item.'),
    ('House', '300', 'Exterior', '310', 'Gutter Cleaning', 'Gutter Cleaning', 'Maintenance', 'yes', '0', '6', 'Clean gutters and downspouts.'),
    ('House', '300', 'Exterior', '320', 'Roof Inspection', 'Roof Inspection', 'Inspection', 'yes', '0', '12', 'Inspect shingles, flashing and penetrations.'),
    ('House', '300', 'Exterior', '330', 'Roof Repair or Replacement', 'Roof Repair or Replacement', 'Repair', 'no', '0', '', 'Repair or replacement item based on condition.'),
    ('House', '300', 'Exterior', '340', 'Siding and Paint Inspection', 'Siding and Paint Inspection', 'Inspection', 'yes', '0', '24', 'Check for rot, cracking and paint failure.'),
    ('House', '300', 'Exterior', '350', 'Window and Door Seal Check', 'Window and Door Seal Check', 'Inspection', 'yes', '0', '12', 'Check weatherstripping and caulking for air and water leaks.'),
    ('House', '300', 'Exterior', '360', 'Driveway and Walkway Sealing', 'Driveway and Walkway Sealing', 'Maintenance', 'yes', '0', '36', 'Seal asphalt or concrete as needed.'),
    ('House', '300', 'Exterior', '390', 'Other Exterior Service', 'Other Exterior Service', 'Other', 'no', '0', '', 'Catch-all exterior service item.'),
    ('House', '400', 'Appliances', '410', 'Dryer Vent Cleaning', 'Dryer Vent Cleaning', 'Maintenance', 'yes', '0', '12', 'Clean dryer vent ductwork.'),
    ('House', '400', 'Appliances', '420', 'Refrigerator Coil Cleaning', 'Refrigerator Coil Cleaning', 'Maintenance', 'yes', '0', '12', 'Clean coils to maintain efficiency.'),
    ('House', '400', 'Appliances', '430', 'Dishwasher Cleaning and Descale', 'Dishwasher Cleaning and Descale', 'Maintenance', 'yes', '0', '6', 'Run a cleaning cycle and descale.'),
    ('House', '400', 'Appliances', '440', 'Washing Machine Hose Inspection', 'Washing Machine Hose Inspection', 'Inspection', 'yes', '0', '12', 'Inspect supply hoses for bulging or leaks.'),
    ('House', '400', 'Appliances', '450', 'Range Hood Filter Cleaning', 'Range Hood Filter Cleaning', 'Maintenance', 'yes', '0', '6', 'Degrease or replace the hood filter.'),
    ('House', '400', 'Appliances', '490', 'Other Appliance Service', 'Other Appliance Service', 'Other', 'no', '0', '', 'Catch-all appliance service item.'),
    ('House', '500', 'Electrical', '510', 'Electrical Panel Inspection', 'Electrical Panel Inspection', 'Inspection', 'yes', '0', '24', 'Inspect panel for heat, corrosion and double-tapped breakers.'),
    ('House', '500', 'Electrical', '520', 'GFCI and AFCI Test', 'GFCI and AFCI Test', 'Maintenance', 'yes', '0', '6', 'Test and reset ground-fault and arc-fault devices.'),
    ('House', '500', 'Electrical', '530', 'Outlet and Switch Inspection', 'Outlet and Switch Inspection', 'Inspection', 'yes', '0', '24', 'Check for loose devices, heat and missing cover plates.'),
    ('House', '500', 'Electrical', '540', 'Whole-House Surge Protector Check', 'Whole-House Surge Protector Check', 'Inspection', 'yes', '0', '24', 'Verify surge protection status indicator.'),
    ('House', '500', 'Electrical', '590', 'Other Electrical Service', 'Other Electrical Service', 'Other', 'no', '0', '', 'Catch-all electrical service item.'),
    ('House', '600', 'Safety', '610', 'Smoke Detector Test', 'Smoke Detector Test', 'Maintenance', 'yes', '0', '1', 'Press-test all smoke alarms monthly.'),
    ('House', '600', 'Safety', '620', 'Smoke Detector Battery Replacement', 'Smoke Detector Battery Replacement', 'Maintenance', 'yes', '0', '12', 'Replace batteries annually or per manufacturer.'),
    ('House', '600', 'Safety', '630', 'Carbon Monoxide Detector Test', 'Carbon Monoxide Detector Test', 'Maintenance', 'yes', '0', '6', 'Test CO alarms and check sensor end-of-life date.'),
    ('House', '600', 'Safety', '640', 'Fire Extinguisher Check', 'Fire Extinguisher Check', 'Inspection', 'yes', '0', '12', 'Verify pressure gauge and inspection tag.'),
    ('House', '600', 'Safety', '650', 'Radon Test', 'Radon Test', 'Inspection', 'yes', '0', '24', 'Test living areas at the lowest level.'),
    ('House', '600', 'Safety', '690', 'Other Safety Service', 'Other Safety Service', 'Other', 'no', '0', '', 'Catch-all safety service item.'),
    ('House', '700', 'Water and Septic', '710', 'Well Pump Inspection', 'Well Pump Inspection', 'Inspection', 'yes', '0', '12', 'Inspect pressure tank, switch and pump operation.'),
    ('House', '700', 'Water and Septic', '720', 'Whole-House Water Filter Replacement', 'Whole-House Water Filter Replacement', 'Maintenance', 'yes', '0', '6', 'Replace sediment or carbon filter cartridges.'),
    ('House', '700', 'Water and Septic', '730', 'Water Quality Test', 'Water Quality Test', 'Inspection', 'yes', '0', '12', 'Test for hardness, iron and bacteria.'),
    ('House', '700', 'Water and Septic', '740', 'Septic Tank Pumping', 'Septic Tank Pumping', 'Maintenance', 'yes', '0', '36', 'Typical interval is 3 to 5 years depending on household size.'),
    ('House', '700', 'Water and Septic', '790', 'Other Water or Septic Service', 'Other Water or Septic Service', 'Other', 'no', '0', '', 'Catch-all water and septic service item.'),
    ('House', '800', 'Pool and Spa', '810', 'Pool Water Chemistry Test', 'Pool Water Chemistry Test', 'Maintenance', 'yes', '0', '1', 'Test chlorine, pH and alkalinity.'),
    ('House', '800', 'Pool and Spa', '820', 'Pool Filter Cleaning', 'Pool Filter Cleaning', 'Maintenance', 'yes', '0', '3', 'Clean or backwash the filter.'),
    ('House', '800', 'Pool and Spa', '830', 'Pool Pump Inspection', 'Pool Pump Inspection', 'Inspection', 'yes', '0', '6', 'Check for leaks, noise and flow issues.'),
    ('House', '800', 'Pool and Spa', '840', 'Pool Opening and Closing', 'Pool Opening and Closing', 'Maintenance', 'yes', '0', '12', 'Seasonal open and close service.'),
    ('House', '800', 'Pool and Spa', '890', 'Other Pool or Spa Service', 'Other Pool or Spa Service', 'Other', 'no', '0', '', 'Catch-all pool and spa service item.'),
    ('House', '900', 'Grounds and Drainage', '910', 'Grading and Drainage Inspection', 'Grading and Drainage Inspection', 'Inspection', 'yes', '0', '12', 'Check that water drains away from the foundation.'),
    ('House', '900', 'Grounds and Drainage', '920', 'Deck and Fence Inspection', 'Deck and Fence Inspection', 'Inspection', 'yes', '0', '12', 'Inspect for rot, loose fasteners and finish wear.'),
    ('House', '900', 'Grounds and Drainage', '930', 'Tree and Shrub Trimming', 'Tree and Shrub Trimming', 'Maintenance', 'yes', '0', '12', 'Keep vegetation clear of the roof and siding.'),
    ('House', '900', 'Grounds and Drainage', '990', 'Other Grounds Service', 'Other Grounds Service', 'Other', 'no', '0', '', 'Catch-all grounds service item.'),
]


def safe_folder(
    name: str
) -> str:
    """
    A folder component that is safe on Windows.

        11089 Chicory Ridge -> 11089_Chicory_Ridge

    Identical to the app's own helper, so a folder
    name derived here matches one derived at runtime.
    """

    cleaned = "".join(
        "_" if character in FORBIDDEN_IN_FOLDER
        else character
        for character in (name or "").strip()
    )

    cleaned = re.sub(
        r"\s+",
        "_",
        cleaned
    )

    cleaned = re.sub(
        r"_+",
        "_",
        cleaned
    ).strip("_")

    return cleaned or "Unnamed"


def catalog_insert(
    connection,
    table_name: str,
    values: dict
):
    """
    Insert a row using only the columns this database
    actually has.

    The catalog tables have picked up columns over
    time (domain, display_order, inactive). Writing
    through this helper keeps the migration valid on
    both an old database and a new one.
    """

    columns = {
        column["name"]
        for column in inspect(engine).get_columns(
            table_name
        )
    }

    usable = {
        key: value
        for key, value in values.items()
        if key in columns
    }

    if not usable:

        return

    statement = text(
        "INSERT INTO {table} ({names}) "
        "VALUES ({marks})".format(
            table=table_name,
            names=", ".join(usable),
            marks=", ".join(
                ":" + key for key in usable
            )
        )
    )

    connection.execute(
        statement,
        usable
    )


def catalog_int(
    value,
    default=None
):
    """
    A CSV value as an integer, or the default.

    The embedded rows are strings because that is how
    they arrive from the CSV. Empty means "no interval",
    which is a real answer for some catalog items, so it
    becomes NULL rather than 0.
    """

    text_value = (
        "" if value is None else str(value)
    ).strip()

    if not text_value:

        return default

    try:

        return int(
            float(text_value)
        )

    except (
        TypeError,
        ValueError
    ):

        return default


def catalog_bool(
    value
):
    return str(
        value or ""
    ).strip().lower() in (
        "1",
        "yes",
        "true",
        "y"
    )


def migration_015_load_service_catalog(
    connection
):
    """
    Seed the Service Catalog for every domain.

    Adds any group or item that is not already
    present, matched on:

        service_groups (domain, group_code)
        service_items  (domain, service_code)

    INSERT ONLY. An existing row is never changed, so
    this is safe to run against a database that was
    already populated by the old standalone script.
    """

    for table_name in (
        "service_groups",
        "service_items"
    ):

        if not table_exists(
            table_name
        ):

            raise RuntimeError(
                f"Migration 015 requires the "
                f"{table_name} table."
            )

    existing_groups = {

        (
            str(row[0]).strip(),
            str(row[1]).strip()
        )

        for row in connection.execute(
            text(
                "SELECT domain, group_code "
                "FROM service_groups"
            )
        )
    }

    existing_items = {

        (
            str(row[0]).strip(),
            str(row[1]).strip()
        )

        for row in connection.execute(
            text(
                "SELECT domain, service_code "
                "FROM service_items"
            )
        )
    }

    groups_added = 0

    items_added = 0

    for row in CATALOG_ROWS:

        (
            domain,
            group_code,
            group_name,
            service_code,
            service_item,
            service_type_match,
            service_category,
            track_for_maintenance_due,
            default_miles_interval,
            default_period_months,
            notes
        ) = row

        group_key = (
            domain,
            group_code
        )

        if group_key not in existing_groups:

            catalog_insert(
                connection,
                "service_groups",
                {
                    "domain": domain,
                    "group_code": catalog_int(
                        group_code
                    ),
                    "name": group_name,
                    "inactive": 0,
                    "display_order": catalog_int(
                        group_code,
                        default=0
                    )
                }
            )

            existing_groups.add(
                group_key
            )

            groups_added += 1

        item_key = (
            domain,
            service_code
        )

        if item_key in existing_items:

            continue

        catalog_insert(
            connection,
            "service_items",
            {
                "domain": domain,
                "group_code": catalog_int(
                    group_code
                ),
                "service_code": catalog_int(
                    service_code
                ),
                "item_name": service_item,
                "service_type_match":
                    service_type_match or None,
                "service_category":
                    service_category or None,
                "track_for_maintenance_due":
                    "yes" if catalog_bool(
                        track_for_maintenance_due
                    ) else "no",
                "default_miles_interval":
                    catalog_int(
                        default_miles_interval
                    ),
                "default_period_months":
                    catalog_int(
                        default_period_months
                    ),
                "notes": notes or None
            }
        )

        existing_items.add(
            item_key
        )

        items_added += 1

    print(
        f"Migration 015: catalog groups added "
        f"{groups_added}, items added {items_added}"
    )


# --------------------------------------------------
# Migration 016: House Inventory Tables
# --------------------------------------------------

def migration_016_house_inventory_tables(
    connection
):
    """
    The house inventory itself: rooms (places),
    devices, and the service history for a device.

    Matches the standalone Migration 016 exactly.
    CREATE IF NOT EXISTS throughout, so a database
    that already has these tables is left alone.
    """

    statements = [

        """
        CREATE TABLE IF NOT EXISTS places (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            house_id INTEGER NOT NULL,
            parent_id INTEGER,
            name TEXT NOT NULL,
            place_type TEXT NOT NULL DEFAULT 'room',
            notes TEXT,
            archived INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY (house_id) REFERENCES houses (id),
            FOREIGN KEY (parent_id) REFERENCES places (id)
        )
        """,

        """
        CREATE TABLE IF NOT EXISTS devices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            house_id INTEGER NOT NULL,
            place_id INTEGER,
            name TEXT NOT NULL,
            asset_type TEXT NOT NULL DEFAULT '',
            serial TEXT NOT NULL DEFAULT '',
            qty INTEGER NOT NULL DEFAULT 1,
            manufacturer TEXT NOT NULL DEFAULT '',
            model TEXT NOT NULL DEFAULT '',
            installed_on TEXT,
            warranty_expiry TEXT,
            purchase_price REAL,
            purchased_on TEXT,
            purchase_vendor TEXT NOT NULL DEFAULT '',
            notes TEXT,
            archived INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY (house_id) REFERENCES houses (id),
            FOREIGN KEY (place_id) REFERENCES places (id)
        )
        """,

        """
        CREATE TABLE IF NOT EXISTS device_service_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            device_id INTEGER NOT NULL,
            house_id INTEGER NOT NULL,
            performed_on TEXT NOT NULL,
            service_item_name TEXT NOT NULL DEFAULT '',
            description TEXT,
            vendor TEXT NOT NULL DEFAULT '',
            invoice_number TEXT NOT NULL DEFAULT '',
            cost REAL,
            notes TEXT,
            FOREIGN KEY (device_id) REFERENCES devices (id),
            FOREIGN KEY (house_id) REFERENCES houses (id)
        )
        """,

        """
        CREATE UNIQUE INDEX IF NOT EXISTS idx_places_house_name
        ON places (house_id, name) WHERE archived = 0
        """,

        """
        CREATE UNIQUE INDEX IF NOT EXISTS idx_devices_serial
        ON devices (serial) WHERE serial <> '' AND archived = 0
        """,

        """
        CREATE INDEX IF NOT EXISTS idx_devices_house
        ON devices (house_id, place_id)
        """,

        """
        CREATE INDEX IF NOT EXISTS idx_service_records_device
        ON device_service_records (device_id, performed_on)
        """,

        """
        CREATE INDEX IF NOT EXISTS idx_service_records_house
        ON device_service_records (house_id, performed_on)
        """
    ]

    for statement in statements:

        connection.execute(
            text(statement)
        )

    print(
        "Migration 016: house inventory tables ready "
        "(places, devices, device_service_records)"
    )


# --------------------------------------------------
# Migration 017: Device Maintenance Schedule
# --------------------------------------------------

def migration_017_device_maintenance_schedule(
    connection
):
    """
    The schedule attached to a device, plus the link
    from a service record back to the catalog item
    it performed.

    Due dates are NOT stored. A plan keeps the last
    date it was done and the interval in months; the
    due date is derived. That rule still holds.
    """

    if not table_exists(
        "device_service_records"
    ):

        raise RuntimeError(
            "Migration 017 requires the "
            "device_service_records table."
        )

    add_column_if_missing(
        connection,
        "device_service_records",
        "service_item_id",
        "INTEGER"
    )

    statements = [

        """
        CREATE TABLE IF NOT EXISTS device_maintenance_plans (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            device_id INTEGER NOT NULL,
            service_item_id INTEGER NOT NULL,
            interval_months INTEGER NOT NULL,
            last_performed_on TEXT,
            notes TEXT,
            archived INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY (device_id) REFERENCES devices (id),
            FOREIGN KEY (service_item_id) REFERENCES service_items (id)
        )
        """,

        """
        CREATE UNIQUE INDEX IF NOT EXISTS idx_plans_device_item
        ON device_maintenance_plans (device_id, service_item_id)
        WHERE archived = 0
        """,

        """
        CREATE INDEX IF NOT EXISTS idx_plans_device
        ON device_maintenance_plans (device_id)
        """
    ]

    for statement in statements:

        connection.execute(
            text(statement)
        )

    print(
        "Migration 017: device maintenance schedule ready"
    )


# --------------------------------------------------
# Migration 018: House Folder Name
# --------------------------------------------------

def migration_018_house_folder_name(
    connection
):
    """
    houses.folder_name records the folder a house's
    documents live in, so renaming or re-addressing a
    house cannot orphan its files.

    The standalone 018 also looked on disk and chose
    between candidate folders. A migration cannot rely
    on the documents folder being reachable, so this
    version derives the name the same way the app does
    for a new house:

        11089 Chicory Ridge -> {id}_11089_Chicory_Ridge

    For a database that already went through the
    standalone script, every row has a value and this
    changes nothing.
    """

    added = add_column_if_missing(
        connection,
        "houses",
        "folder_name",
        "TEXT"
    )

    if not added:

        empty = connection.execute(
            text(
                "SELECT COUNT(*) FROM houses "
                "WHERE folder_name IS NULL "
                "OR folder_name = ''"
            )
        ).scalar()

        if not empty:

            print(
                "Migration 018: folder_name already "
                "populated for every house"
            )

            return

    houses = connection.execute(
        text(
            "SELECT id, name FROM houses "
            "WHERE folder_name IS NULL "
            "OR folder_name = ''"
        )
    ).fetchall()

    for house_id, name in houses:

        connection.execute(
            text(
                "UPDATE houses SET folder_name = :value "
                "WHERE id = :house_id"
            ),
            {
                "value": f"{house_id}_{safe_folder(name)}",
                "house_id": house_id
            }
        )

    print(
        f"Migration 018: folder_name set for "
        f"{len(houses)} house(s)"
    )


def migration_019_house_documents(
    connection
):
    """
    House documents.

    The documents table held vehicle paperwork. A house
    document needs to say which house, which room and
    which device it belongs to, plus the naming fields
    the upload form collects.

    All additive and nullable: no column is renamed, no
    table rebuilt, no existing row rewritten. Vehicle
    documents are untouched and keep their domain.

    Applied out-of-band on 2026-12-02 by the standalone
    "Migration 019 - House Documents.py" script, which
    is why this migration finds 019 already recorded on
    a database that went through it. It does the same
    seven columns and two indexes.
    """

    if not table_exists(
        "documents"
    ):

        raise RuntimeError(
            "Migration 019 requires the "
            "documents table."
        )

    new_columns = [
        ("house_id", "INTEGER"),
        ("place_id", "INTEGER"),
        ("device_id", "INTEGER"),
        ("why", "TEXT"),
        ("kind", "TEXT"),
        ("doc_year", "TEXT"),
        ("given_name", "TEXT")
    ]

    for column_name, column_definition in new_columns:

        add_column_if_missing(
            connection,
            "documents",
            column_name,
            column_definition
        )

    statements = [

        """
        CREATE INDEX IF NOT EXISTS ix_documents_house_id
        ON documents (house_id)
        """,

        """
        CREATE INDEX IF NOT EXISTS ix_documents_device_id
        ON documents (device_id)
        """
    ]

    for statement in statements:

        connection.execute(
            text(statement)
        )

    print(
        "Migration 019: house documents ready"
    )


# --------------------------------------------------
# Migration Registry
# --------------------------------------------------

MIGRATIONS = [
    {
        "id": "001",
        "name": "initial_baseline",
        "function": migration_001_initial_baseline
    },
    {
        "id": "002",
        "name": "service_catalog_fields",
        "function": migration_002_service_catalog_fields
    },
    {
        "id": "003",
        "name": "populate_service_catalog_fields",
        "function": migration_003_populate_service_catalog_fields
    },
    {
        "id": "004",
        "name": "unique_service_catalog_codes",
        "function": migration_004_unique_service_catalog_codes
    },
    {
        "id": "005",
        "name": "vehicle_acquisition_baseline",
        "function": migration_005_vehicle_acquisition_baseline
    },
    {
        "id": "006",
        "name": "vehicle_purchase_and_sale_prices",
        "function": migration_006_vehicle_purchase_and_sale_prices
    },
    {
        "id": "007",
        "name": "vendor_details",
        "function": migration_007_vendor_details
    },
    {
        "id": "008",
        "name": "maintenance_visit_vendor_id",
        "function": migration_008_maintenance_visit_vendor_id
    },
        {
        "id": "009",
        "name": "backfill_maintenance_visit_vendor_ids",
        "function": migration_009_backfill_maintenance_visit_vendor_ids
    },
        {
        "id": "010",
        "name": "vehicle_baseline_preference",
        "function": migration_010_vehicle_baseline_preference
    },
        {
        "id": "011",
        "name": "maintenance_setup_mode",
        "function": migration_011_maintenance_setup_mode
    },
    {
        "id": "012",
        "name": "document_domain",
        "function": migration_012_document_domain
    },
    {
        "id": "013",
        "name": "house_table",
        "function": migration_013_house_table
    },
    {
        "id": "014",
        "name": "house_property_details",
        "function": migration_014_house_property_details
    },
    {
        "id": "015",
        "name": "load_service_catalog",
        "function": migration_015_load_service_catalog
    },
    {
        "id": "016",
        "name": "house_places_devices",
        "function": migration_016_house_inventory_tables
    },
    {
        "id": "017",
        "name": "device_maintenance_schedule",
        "function": migration_017_device_maintenance_schedule
    },
    {
        "id": "018",
        "name": "house_folder_name",
        "function": migration_018_house_folder_name
    },
    {
        "id": "019",
        "name": "house_documents",
        "function": migration_019_house_documents
    }
]


# --------------------------------------------------
# Run Database Migrations
# --------------------------------------------------

def run_database_migrations():
    """
    Run all pending database migrations in order.
    """

    print(
        "Maintain Hub database migrations starting..."
    )

    # --------------------------------------------------
    # B11a: database backup before any migration runs
    # --------------------------------------------------

    try:

        from helpers.db_backup import (
            backup_database_on_startup
        )

        backup_database_on_startup()

    except Exception as backup_error:

        print(
            "Database backup skipped:",
            backup_error
        )

    ensure_migration_table()

    for migration in MIGRATIONS:

        migration_id = migration["id"]

        migration_name = migration["name"]

        migration_function = migration["function"]

        if migration_applied(
            migration_id
        ):

            print(
                f"Migration {migration_id} "
                f"already applied: {migration_name}"
            )

            continue

        print(
            f"Applying migration {migration_id}: "
            f"{migration_name}"
        )

        try:

            with engine.begin() as connection:

                migration_function(
                    connection
                )

                record_migration(
                    connection,
                    migration_id,
                    migration_name
                )

        except Exception as error:

            print(
                f"Migration {migration_id} failed: "
                f"{migration_name}"
            )

            print(
                "Migration error:",
                error
            )

            raise

        print(
            f"Migration {migration_id} complete: "
            f"{migration_name}"
        )

    print(
        "Maintain Hub database migrations complete."
    )