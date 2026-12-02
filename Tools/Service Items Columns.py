#!/usr/bin/env python3
"""Read-only report: exact columns of service_items / service_groups / devices."""
import os, sqlite3, sys, json
from pathlib import Path

def find_db(start=None):
    d = os.path.abspath(start or os.path.dirname(os.path.abspath(__file__)))
    while True:
        for parts in (("YourDataFolder", "App Data", "Database", "maintainhub.db"),
                      ("App Data", "Database", "maintainhub.db"),
                      ("Database", "maintainhub.db"),
                      ("maintainhub.db",)):
            p = os.path.join(d, *parts)
            if os.path.isfile(p):
                return p
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent

db = sys.argv[1] if len(sys.argv) > 1 else find_db()
if not db:
    raise SystemExit("maintainhub.db not found. Pass the path as an argument.")
con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
con.row_factory = sqlite3.Row
print(f"database: {db}\n")

for table in ("service_items", "service_groups", "places", "devices"):
    try:
        cols = con.execute(f"PRAGMA table_info({table})").fetchall()
    except sqlite3.Error as e:
        print(f"{table}: {e}\n"); continue
    if not cols:
        print(f"{table}: (not present)\n"); continue
    print(f"{table} — {len(cols)} columns")
    for c in cols:
        print(f"   {c['name']:<28} {c['type']:<10} notnull={c['notnull']} default={c['dflt_value']}")
    rows = con.execute(f"SELECT * FROM {table} LIMIT 3").fetchall()
    print("   sample rows:")
    for r in rows:
        print("     " + json.dumps({k: r[k] for k in r.keys()}, ensure_ascii=False, default=str))
    print()

print("devices columns needed by the UI: notes / warranty_expires_on / purchase_price")
dev_cols = [c["name"] for c in con.execute("PRAGMA table_info(devices)").fetchall()]
for want in ("notes", "warranty_expires_on", "purchase_price", "purchased_on", "purchase_vendor", "serial", "quantity"):
    print(f"   {want:<22} {'present' if want in dev_cols else 'MISSING'}")
con.close()
print("\nOK - nothing was modified.")
