import sqlite3, pathlib

root = pathlib.Path(r"C:\MaintainHub")
dbs = sorted(
    (p for p in root.rglob("*.db") if p.stat().st_size > 0),
    key=lambda p: p.stat().st_size,
    reverse=True,
)
if not dbs:
    raise SystemExit("No non-empty .db found under C:\\MaintainHub")

print("DATABASES FOUND")
for p in dbs:
    print(f"  {p.stat().st_size:>8} bytes  {p}")

db = dbs[0]
print(f"\n=== USING: {db} ===\n")

con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
cur = con.cursor()

print("--- TABLES ---")
for (name,) in cur.execute(
    "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
):
    print(f"  {name}")

print("\n--- service_items SCHEMA ---")
for (sql,) in cur.execute(
    "SELECT sql FROM sqlite_master WHERE name IN ('service_items','service_groups') AND sql IS NOT NULL"
):
    print(sql + "\n")

print("--- service_records SCHEMA ---")
for (sql,) in cur.execute(
    "SELECT sql FROM sqlite_master WHERE name='service_records' AND sql IS NOT NULL"
):
    print(sql + "\n")

print("--- INDEXES on service_items ---")
for (sql,) in cur.execute(
    "SELECT sql FROM sqlite_master WHERE type='index' AND tbl_name='service_items' AND sql IS NOT NULL"
):
    print("  " + sql)

print("\n--- APPLIED MIGRATIONS (last 6) ---")
try:
    for row in cur.execute(
        "SELECT id, applied_at FROM schema_migrations ORDER BY id DESC LIMIT 6"
    ):
        print("  ", row)
except sqlite3.Error as e:
    print("  (no schema_migrations table:", e, ")")

con.close()