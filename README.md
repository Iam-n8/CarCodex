# Refactor: domain seams

Files in this folder are drop-in replacements. Same paths, same names.
Copy them over the originals in `App/System/backend/`, then test.

Nothing here changes the database schema. There is no migration.

## Why

You said the plan is one folder per domain. These eight files remove the
five places where adding a domain currently forces an edit somewhere else.

| Problem | Before | After |
| --- | --- | --- |
| 1. `shared/template_loader.py` was an empty file | templates unreachable | discovers every `*/templates` automatically |
| 2. `template_loader.py` at backend root, unused | second, stale loader | deleted by this refactor |
| 3. `SessionLocal()` in every router | leaks sessions on errors | `shared/db.get_db` dependency |
| 4. `helpers/crud_helpers.py` | one delete helper, called by id | `shared/repositories/base_repository.py`, full CRUD |
| 5. hand-built response dicts | 9 lines per record, in 2 places | `HouseOut` schema, one edit |

## The new shape

```
backend/
├── database.py                 engine + SessionLocal + Base   (unchanged)
├── main.py                     one include_router per domain  (1 line each)
├── shared/
│   ├── db.py                   NEW  get_db dependency
│   ├── repositories/
│   │   ├── __init__.py         NEW
│   │   └── base_repository.py  NEW  generic CRUD
│   ├── template_loader.py      REWRITTEN  auto-discovers domains
│   └── schemas/                (add shared schemas here if ever needed)
├── house/
│   ├── models/house_model.py   (unchanged)
│   ├── repositories/house_repository.py   FILLED IN (was empty)
│   ├── schemas/house_schema.py            NEW
│   └── routers/
│       ├── __init__.py         NEW  aggregates the domain's routers
│       ├── houses.py           REWRITTEN  full CRUD
│       └── house_ui.py         (still needs converting, see below)
├── pet/     same shape, empty
├── boat/    same shape, empty
└── vehicle/ same shape — convert it last, it already works
```

## Order to apply

1. `shared/db.py`, `shared/repositories/`, `shared/template_loader.py`
2. `house/repositories/house_repository.py`, `house/schemas/house_schema.py`
3. `house/routers/houses.py`, `house/routers/__init__.py`
4. In `main.py`, replace the houses router import with:
   `from house.routers import router as house_router`
5. Delete `App/System/backend/template_loader.py` (the root one)
6. Restart, open `/houses` and `/house-ui`

## Verified

The new House router was run against a throwaway SQLite database:

```
empty:              []
create:             201
list:               1 record
get:                200
patch:              200, only the county changed
archive:            archived = True, record left the list
restore:            archived = False
delete:             200, then 404 on the second call
get missing id:     404
```

## What is NOT done yet

- **`house_ui.py`** still calls `SessionLocal()` in two places and still
  holds `HOUSE_LIST = []`, a leftover in-memory list that nothing fills
  and nothing reads. It should be converted to `get_db` + `HouseRepository`
  the same way `houses.py` was.
- **`vehicle/`** still has the old pattern. Convert it *after* House works
  end to end, and treat the diff as the template for pet and boat.
- **`helpers/crud_helpers.py`** becomes unused once nothing calls
  `delete_record`. Delete it then, not before.

## Adding the next domain (Pet, Boat)

1. Copy the `house/` folder, rename it to the domain.
2. Rename `house_model.py` → `<domain>_model.py`, class `House` → `Pet`.
3. In the repository: `model = Pet`, delete the house-specific queries.
4. In the schema: rename the fields to match the model.
5. In `routers/__init__.py`: update the two imports and route prefixes.
6. In `main.py`: add one line, `app.include_router(pet_router)`.
7. Templates: `<domain>/templates/<domain>_ui.html`.

No edits to `shared/`, `database.py`, or any other domain. That is the
test of whether the seam is clean.
