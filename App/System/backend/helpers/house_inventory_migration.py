# --------------------------------------------------
# house_inventory_migration.py
#
# Migration 016: House inventory
#
# Purpose:
# - Add the two tables the House domain needs before
#   maintenance scheduling can exist:
#
#     places   where a device lives (Kitchen, Garage)
#     devices  the actual serial-numbered appliance
#
# Notes:
# - A house is a container of containers, not an
#   object. Places hold devices. Devices hold serials
#   and warranties.
# - places.parent_id is a self-reference so a room can
#   contain a container (Garage -> Workbench).
# - device.place_id is nullable: people will add
#   devices before they build their room list, and
#   "Unassigned" is a nudge, not a block.
# - Nothing is deleted. archived = 1 hides a row and
#   keeps its history.
# --------------------------------------------------

from sqlalchemy import text


def migration_016_house_places_devices(
    connection
):
    """
    Create places and devices.
    """

    connection.execute(
        text(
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
            """
        )
    )

    connection.execute(
        text(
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
            """
        )
    )

    # Room names are unique inside one house, never
    # globally: two houses both have a Kitchen.
    connection.execute(
        text(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS
                idx_places_house_name
            ON places (house_id, name)
            WHERE archived = 0
            """
        )
    )

    # A serial number identifies one physical thing.
    # Enforced only when a serial is actually present,
    # so bulk rows (qty 12, no serial) coexist.
    connection.execute(
        text(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS
                idx_devices_serial
            ON devices (serial)
            WHERE serial <> '' AND archived = 0
            """
        )
    )

    connection.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS
                idx_devices_house
            ON devices (house_id, place_id)
            """
        )
    )

    # ----------------------------------------------
    # Cost columns added after the first draft.
    #
    # CREATE TABLE IF NOT EXISTS does nothing when the
    # table already exists, so a database that ran an
    # earlier 016 would miss these. Add them only when
    # absent, which keeps the migration re-runnable.
    # ----------------------------------------------

    existing = [
        row[1]
        for row in connection.execute(
            text("PRAGMA table_info(devices)")
        )
    ]

    for column, definition in (
        ("purchase_price", "REAL"),
        ("purchased_on", "TEXT"),
        ("purchase_vendor", "TEXT NOT NULL DEFAULT ''"),
    ):
        if column not in existing:
            connection.execute(
                text(
                    f"ALTER TABLE devices "
                    f"ADD COLUMN {column} {definition}"
                )
            )

    # ----------------------------------------------
    # Service records: one row per completed repair.
    # ----------------------------------------------

    connection.execute(
        text(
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
            """
        )
    )

    connection.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS
                idx_service_records_device
            ON device_service_records (device_id, performed_on)
            """
        )
    )

    connection.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS
                idx_service_records_house
            ON device_service_records (house_id, performed_on)
            """
        )
    )

    print(
        "Migration 016 created places, devices "
        "and device_service_records tables"
    )
