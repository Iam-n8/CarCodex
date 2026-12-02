#!/usr/bin/env python3
"""
Migration 015 - Load Service Catalog

Reads ServiceCatalog.csv and inserts any service groups and service items
that are not already in the database.

Design rules:
  * INSERT ONLY. An existing item is never modified unless --allow-updates.
  * Dry run by default. Nothing is written without --apply.
  * Matches the REAL schema: service_groups(domain, group_code) and
    service_items(domain, service_code). There is no domain_id column, so the
    CSV's domain_id is translated into whatever the DB actually stores.
  * Idempotent. Running it twice inserts nothing the second time.
"""

import argparse
import csv
import sqlite3
import sys
from pathlib import Path

DEFAULT_CSV = Path(r"C:\MaintainHub\YourDataFolder\App Data\Configuration\ServiceCatalog.csv")
DEFAULT_DB = Path(r"C:\MaintainHub\YourDataFolder\App Data\Database\maintainhub.db")

INT_FIELDS = {"domain_id", "group_code", "service_code",
              "default_miles_interval", "default_period_months"}


def norm(key):
    return key.strip().lstrip("\ufeff").lower().replace(" ", "_").replace("-", "_")


def cell(row, key):
    raw = (row.get(key) or "").strip()
    if raw == "":
        return None
    if key in INT_FIELDS:
        try:
            return int(float(raw))
        except ValueError:
            raise SystemExit(f"Bad integer in {key}: {raw!r}")
    return raw


def columns(con, table):
    return [r[1] for r in con.execute(f"PRAGMA table_info({table})")]


def insert(con, table, values, cols):
    usable = {k: v for k, v in values.items() if k in cols}
    names, marks = ", ".join(usable), ", ".join("?" * len(usable))
    return con.execute(f"INSERT INTO {table} ({names}) VALUES ({marks})",
                       list(usable.values())).lastrowid


def record_migration(con, name):
    cols = columns(con, "schema_migrations")
    if not cols:
        print("  ! schema_migrations not found, migration not recorded")
        return
    row = {}
    for c in cols:
        lc = c.lower()
        if lc in ("version", "migration", "migration_name", "name"):
            row[c] = name
        elif lc in ("applied_at", "created_at", "run_at", "date"):
            row[c] = "2026-11-17"
        elif lc in ("success", "ok", "applied"):
            row[c] = 1
    key = next((c for c in row if c.lower() in
                ("version", "migration", "migration_name", "name")), None)
    if key and con.execute(f"SELECT 1 FROM schema_migrations WHERE {key}=?",
                           (row[key],)).fetchone():
        print(f"  migration already recorded ({row[key]}), skipped")
        return
    try:
        insert(con, "schema_migrations", row, cols)
        con.commit()
        print(f"  recorded migration in schema_migrations {row}")
    except sqlite3.IntegrityError as e:
        print(f"  ! could not record migration: {e}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default=str(DEFAULT_CSV))
    ap.add_argument("--db", default=str(DEFAULT_DB))
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--allow-updates", action="store_true")
    ap.add_argument("--allow-new-domain", action="store_true",
                    help="permit inserting catalog rows for a domain that has no rows yet "
                         "and is not declared in the domains table")
    args = ap.parse_args()

    csv_path, db_path = Path(args.csv), Path(args.db)
    if not csv_path.exists():
        raise SystemExit(f"CSV not found: {csv_path}")
    if not db_path.exists():
        raise SystemExit(f"DB not found: {db_path}")

    with csv_path.open(newline="", encoding="utf-8-sig") as f:
        rows = [{norm(k): v for k, v in r.items()} for r in csv.DictReader(f)]

    # CSV domain_id -> label, and validate as we go
    label = {}
    seen, errors = set(), []
    for i, r in enumerate(rows, start=2):
        did, dname, code = cell(r, "domain_id"), (r.get("domain") or "").strip(), cell(r, "service_code")
        if did is None or code is None:
            errors.append(f"row {i}: missing domain_id or service_code")
            continue
        label.setdefault(did, dname)
        if (did, code) in seen:
            errors.append(f"row {i}: duplicate (domain_id={did}, service_code={code})")
        seen.add((did, code))
    if errors:
        print("FILE VALIDATION FAILED")
        for e in errors:
            print("  ", e)
        raise SystemExit(1)

    con = sqlite3.connect(str(db_path))
    item_cols, group_cols = columns(con, "service_items"), columns(con, "service_groups")
    print(f"CSV: {csv_path}  ({len(rows)} rows)")
    print(f"DB : {db_path}")

    # --- learn how this DB stores 'domain' ---
    item_domains = [r[0] for r in con.execute("SELECT DISTINCT domain FROM service_items WHERE domain IS NOT NULL")]
    group_domains = [r[0] for r in con.execute("SELECT DISTINCT domain FROM service_groups WHERE domain IS NOT NULL")]
    numeric = all(str(d).lstrip("-").isdigit() for d in item_domains + group_domains) and (item_domains or group_domains)
    print(f"service_groups columns: {group_cols}")
    print(f"service_items  columns: {item_cols}")
    print(f"domains stored in items : {item_domains}")
    print(f"domains stored in groups: {group_domains}")
    print(f"domain format: {'integer id' if numeric else 'text label'}")
    print(f"mode: {'APPLY' if args.apply else 'DRY RUN'}\n")

    if not numeric:
        known = {str(d).strip().lower() for d in item_domains + group_domains}
        # A domain may legitimately exist in the app's domains table with no
        # catalog rows yet (e.g. House before this migration). Trust that table.
        declared = {}
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "domains" in tables:
            dcols = columns(con, "domains")
            namecol = next((c for c in ("name", "label", "domain") if c in dcols), None)
            if namecol:
                for row in con.execute(f"SELECT {namecol} FROM domains"):
                    if row[0]:
                        declared[str(row[0]).strip().lower()] = str(row[0]).strip()
        print(f"declared in domains table : {sorted(declared.values())}")

        def resolve(did):
            want = (label.get(did) or "").strip().lower()
            if want in known:
                return next(d for d in item_domains + group_domains
                            if str(d).strip().lower() == want)
            if want in declared:
                return declared[want]
            if args.allow_new_domain:
                return (label.get(did) or "").strip()
            raise SystemExit(
                f"domain_id {did} ({label.get(did)!r}) is not a domain this database "
                f"knows: {sorted(known)}; declared in domains table: "
                f"{sorted(declared.values())}. If it is legitimate, re-run with "
                f"--allow-new-domain")
    else:
        def resolve(did):
            return did

    def dkey(did):
        return str(resolve(did)).strip().lower()

    rows = [r for r in rows if not (cell(r, "domain_id") in label and dkey(cell(r, "domain_id")) is None)]
    for r in rows:
        dkey(cell(r, "domain_id"))   # surfaces an unknown domain before any write

    existing = {((str(r[0]).strip().lower()), r[1]): r[2] for r in con.execute(
        "SELECT domain, service_code, item_name FROM service_items")}
    groups = {}
    for gid, gcode, gname, dom in con.execute(
            "SELECT id, group_code, name, domain FROM service_groups"):
        groups[(str(dom).strip().lower(), gcode)] = (gid, gname)

    stats = dict(new_groups=0, new_items=0, changed=0, skipped=0)
    planned = []

    for r in rows:
        did, gcode = cell(r, "domain_id"), cell(r, "group_code")
        gname = (r.get("group_name") or "").strip()
        code, item = cell(r, "service_code"), (r.get("service_item") or "").strip()
        dom, dk = resolve(did), dkey(did)

        gkey = (dk, gcode)
        if gkey not in groups:
            stats["new_groups"] += 1
            if args.apply:
                gid = insert(con, "service_groups",
                             {"domain": dom, "group_code": gcode, "name": gname,
                              "inactive": 0, "display_order": gcode}, group_cols)
                groups[gkey] = (gid, gname)
            else:
                groups[gkey] = (None, gname)
            planned.append(f"  + group {dom}/{gcode} {gname}")
        elif groups[gkey][1] != gname:
            print(f"  ! group {dom}/{gcode} exists as {groups[gkey][1]!r}, file says {gname!r} (left alone)")

        ikey = (dk, code)
        values = {
            "domain": dom, "group_id": groups[gkey][0],
            "group_code": gcode, "service_code": code, "item_name": item,
            "service_type_match": (r.get("service_type_match") or "").strip() or None,
            "service_category": (r.get("service_category") or "").strip() or None,
            "track_for_maintenance_due": (r.get("track_for_maintenance_due") or "").strip(),
            "default_miles_interval": cell(r, "default_miles_interval"),
            "default_period_months": cell(r, "default_period_months"),
            "notes": (r.get("notes") or "").strip() or None,
        }

        if ikey in existing:
            if existing[ikey] != item:
                stats["changed"] += 1
                verb = "UPDATE" if args.allow_updates else "WOULD CHANGE (blocked)"
                print(f"  ! {verb} {dom}/{code}: {existing[ikey]!r} -> {item!r}")
                if args.allow_updates and args.apply:
                    usable = {k: v for k, v in values.items() if k in item_cols}
                    sets = ", ".join(f"{k}=?" for k in usable)
                    con.execute(f"UPDATE service_items SET {sets} WHERE domain=? AND service_code=?",
                                list(usable.values()) + [dom, code])
            else:
                stats["skipped"] += 1
            continue

        stats["new_items"] += 1
        planned.append(f"  + item {dom}/{code} {item}")
        if args.apply:
            insert(con, "service_items", values, item_cols)

    if args.apply:
        con.commit()
        record_migration(con, "015_load_service_catalog")

    if planned:
        print("\nplanned inserts:")
        for line in planned:
            print(line)

    print(f"\nnew groups : {stats['new_groups']}")
    print(f"new items  : {stats['new_items']}")
    print(f"unchanged  : {stats['skipped']}")
    print(f"name diffs : {stats['changed']}")
    if not args.apply:
        print("\nDRY RUN - nothing written. Re-run with --apply to commit.")
    con.close()


if __name__ == "__main__":
    sys.exit(main())
