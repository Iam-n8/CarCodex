# MaintainHUB — Backlog

_Living document. Nothing gets built that isn't listed here. Every item carries a
`Done when` — the acceptance test, written before work starts._
_Last updated: 2026-11-29 · Owner: Nathan_

Status key: **idea** → **agreed** → **building** → **done**

---

## Agreed — next three, in this order

### B1 · Room tiles with RAG status
Rooms render as compact tiles on `/house/{id}`, each coloured by its worst
maintenance state. Devices move off the house page entirely (they live inside
the room), which is where the page length win comes from.

- Red = any tracked item overdue
- Yellow (amber) = any tracked item due within **90 days**
- Green = tracked, nothing due inside 90 days
- **Grey = nothing scheduled at all** — must not be green; green would claim
  "safe" when it actually means "unmonitored"

`Done when` A house with three rooms shows three tiles, each with the correct
colour, and the house page no longer lists devices or an add-device form per room.
**Status:** agreed · **Area:** UI

---

### B2 · House tile shows overdue state
The houses page tile for `/house/{id}` gets a red outline when anything inside is
overdue, plus a small count so it says how much, not just that something is wrong.

`Done when` A house with one overdue item shows a red outline and a count on the
houses page; a clean house shows neither.
**Status:** agreed · **Area:** UI · **Depends on:** B1 (same query)

---

### B3 · Add maintenance from the house page
One compact row, always visible on `/house/{id}`:
`[Room ▾] [Device ▾] [Task ▾] [Last done] [Add]`

Picking a room narrows the device list, picking a device narrows the task list to
what that device can take, picking a task fills the interval from the catalog.
Nothing else is asked for — interval and due date are derived.

`Done when` A schedule can be created for an existing device in two clicks and
the room tile colour changes accordingly, without visiting the device page.
**Status:** agreed · **Area:** UI · **Depends on:** B1 (needs the rollup)

---

## Agreed — smaller

### B4 · Room name presets
`Add room` becomes a type-ahead seeded with common names; anything typed that
isn't a preset still works. Suggested seed: Kitchen, Living Room, Dining Room,
Master Bedroom, Bedroom 1–6, Bathroom, Laundry, Garage, Basement, Attic, Utility,
Office, Hallway, Exterior.

`Done when` Adding "Kitchen" takes one click; adding "Shed" takes typing only.
**Note:** bedrooms are numbered, not duplicated — presets stop at 6, and the
existing unique-per-house constraint stays as-is.
**Status:** agreed · **Area:** UI

### B5 · Rooms get a notes box
`places.notes` exists (016) but no form writes to it.
`Done when` A room can be given a note and it persists.
**Status:** agreed · **Area:** UI

### B6 · Startup log lists 015–017
The app's `MIGRATIONS` list stops at 014, so startup prints fewer than the
database holds. Database is correct; the log is short.
`Done when` Startup output matches `schema_migrations` at 017.
**Status:** agreed · **Area:** ops · **Cosmetic**

---

## Open — needs a decision first

### B7 · Device documents: manuals and photos
Per device, for maintenance and insurance: owner's manual PDF, receipt,
photos (the data plate photo matters most to an adjuster). Purchase date, price,
vendor, warranty and serial already exist.

**Decision required:** reuse the existing Document model with a `device_id`, or a
separate device-document table? Recommendation is reuse — two stores for files
will drift. Blocked on reading the Document model in `App\System\backend\models.py`
plus the upload route.

`Done when` A device page shows its manual and photos, and they came through the
existing document system (one place files live).
**Status:** idea · **Area:** DB + UI

---

## Known issues / debt

- **App `MIGRATIONS` list stops at 014** — 015, 016, 017 applied out-of-band. See B6.
- **`.device-name` is styled like a heading** (same colour as body text, no
  underline) so device rows don't look clickable. Real links, invisible affordance.
  Cheap fix, worth doing with B1.
- **`autoescape` is OFF app-wide** (`shared/template_loader.py`) — every template
  escapes explicitly with `|e`. Keep doing that.
- **Standing rule:** nothing is ever attached to a drive letter. Resolve paths
  relative to the script's own location.

---

## Done

- **Migration 017 — maintenance schedule.** Applied 2026-11-29. Adds
  `device_service_records.service_item_id` and `device_maintenance_plans`.
  No stored next-due column: `last_performed_on` + `interval_months`, due date derived.
- **Maintenance schedule card** on the device page — task picker, months,
  last-done date, computed next-due, ✓ Done writes a service record.
- **Update 1** installed: `maintenance_plan_model.py`, `house_inventory_ui.py`,
  `device_detail.html`, `service_item_id` on `ServiceRecord`.
