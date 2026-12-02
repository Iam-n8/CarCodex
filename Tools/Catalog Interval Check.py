
"""
Catalog Interval Check - read-only.

Answers one question: do the House catalog items actually carry
a default_period_months value, or is it empty?

If populated, a device can inherit its schedule from the catalog.
If empty, every device plan needs its interval typed in by hand.

Finds the database itself. Never writes anything.
"""

import os
import sqlite3
import sys

PATTERNS = [
    ("YourDataFolder", "App Data", "Database", "maintainhub.db"),
    ("App Data", "Database", "maintainhub.db"),
    ("Database", "maintainhub.db"),
    ("maintainhub.db",),
]


def find_db(start=None):
    d = os.path.abspath(start or os.path.dirname(os.path.abspath(__file__)))
    while True:
        for parts in PATTERNS:
            p = os.path.join(d, *parts)
            if os.path.isfile(p):
                return p
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def columns_of(con, table):
    return [r[1] for r in con.execute(f"PRAGMA table_info({table})")]


def main():
    db = sys.argv[1] if len(sys.argv) > 1 else find_db()

    if not db or not os.path.isfile(db):
        print("Could not find maintainhub.db. Pass its path as an argument.")
        return 1

    print(f"database: {db} ({os.path.getsize(db):,} bytes)\n")

    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)

    cols = columns_of(con, "service_items")
    if not cols:
        print("service_items is missing.")
        return 1

    wanted = ["id", "service_code", "name", "service_category",
              "group_id", "track_for_maintenance_due", "default_period_months"]
    have = [c for c in wanted if c in cols]
    missing = [c for c in wanted if c not in cols]

    print("service_items columns:", len(cols))
    if missing:
        print("not present:", missing)
    print()

    # ---- totals -------------------------------------
    where = "WHERE domain = 'House'" if "domain" in cols else ""
    total = con.execute(f"SELECT COUNT(*) FROM service_items {where}").fetchone()[0]

    if "default_period_months" not in cols:
        print("default_period_months COLUMN IS MISSING - migration 002 never ran?")
        return 1

    populated = con.execute(
        f"SELECT COUNT(*) FROM service_items {where} "
        f"AND default_period_months IS NOT NULL AND default_period_months > 0"
        if where else
        f"SELECT COUNT(*) FROM service_items "
        f"WHERE default_period_months IS NOT NULL AND default_period_months > 0"
    ).fetchone()[0]

    tracked = 0
    if "track_for_maintenance_due" in cols:
        q = (f"SELECT COUNT(*) FROM service_items {where} AND track_for_maintenance_due = 1"
             if where else
             f"SELECT COUNT(*) FROM service_items WHERE track_for_maintenance_due = 1")
        tracked = con.execute(q).fetchone()[0]

    print(f"House catalog items:            {total}")
    print(f"  flagged for maintenance due:  {tracked}")
    print(f"  with a months interval:       {populated}")
    print(f"  without an interval:          {total - populated}")

    if populated == 0:
        print()
        print("VERDICT: intervals are EMPTY. Schedules must be typed per device.")
    elif populated < total:
        print()
        print("VERDICT: partial. Seed from the catalog where it exists, prompt for the rest.")
    else:
        print()
        print("VERDICT: full. A new device can inherit its whole schedule.")

    # ---- the actual rows ---------------------------
    print("\nHouse items (group, code, name, interval, tracked):")
    rows = con.execute(
        f"SELECT {', '.join(have)} FROM service_items {where} "
        f"ORDER BY service_code LIMIT 120"
    ).fetchall()
    for row in rows:
        d = dict(zip(have, row))
        print("  {group:>4} {code:>4}  {name:<34.34} {months:>5}  {track}".format(
            group=str(d.get("group_id", "-")),
            code=str(d.get("service_code", "-")),
            name=str(d.get("name", "")),
            months=str(d.get("default_period_months") or "-"),
            track="yes" if d.get("track_for_maintenance_due") else "no",
        ))

    con.close()
    print("\nOK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
