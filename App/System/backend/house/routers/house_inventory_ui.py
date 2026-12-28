# --------------------------------------------------
# house_inventory_ui.py
#
# House inventory: rooms (places) and devices.
#
# Purpose:
# - Add and list rooms inside one house
# - Add, edit and archive devices inside a room
# - Show a device with the catalog work that applies
#   to its asset type
#
# Design notes:
# - The add-device form never asks for the house or
#   the room: both are inherited from the URL.
# - qty > 1 hides the serial field. Bulk items get a
#   count, not twelve serial numbers.
# - Nothing is deleted. Devices and rooms archive.
# --------------------------------------------------

import calendar
import datetime

from typing import Optional

from fastapi import (
    APIRouter,
    Request,
    Form
)

from fastapi.responses import (
    HTMLResponse,
    RedirectResponse
)

from shared.template_loader import templates

from database import SessionLocal

from house.models.house_model import House
from house.models.place_model import Place
from house.models.device_model import Device
from house.models.service_record_model import ServiceRecord
from house.models.maintenance_plan_model import MaintenancePlan

from models import (
    ServiceGroup,
    ServiceItem
)

# Dates and the four-colour state live in one place
# so the house list and the dashboard cannot drift
# away from these room tiles.
from house.services.house_state import (
    DUE_SOON_DAYS,
    RAG_RANK,
    add_months as _add_months,
    parse_date as _parse_date,
    next_due as _next_due,
    rag_bucket as _rag_bucket,
    device_state as _device_state,
    merge_state as _merge_state,
    empty_state as _empty_state,
    hint as _hint,
)


router = APIRouter()


# --------------------------------------------------
# Asset Types
#
# One per House catalog group, so a device's type and
# a catalog group's work line up without a mapping
# table. "other" catches anything that does not fit.
# --------------------------------------------------

ASSET_TYPES = [
    ("hvac", "HVAC"),
    ("plumbing", "Plumbing"),
    ("exterior", "Exterior"),
    ("appliance", "Appliance"),
    ("electrical", "Electrical"),
    ("safety", "Safety"),
    ("water", "Water and Septic"),
    ("pool", "Pool and Spa"),
    ("grounds", "Grounds and Drainage"),
    ("other", "Other"),
]

GROUP_ASSET_TYPE = {
    "100": "hvac",
    "200": "plumbing",
    "300": "exterior",
    "400": "appliance",
    "500": "electrical",
    "600": "safety",
    "700": "water",
    "800": "pool",
    "900": "grounds",
}


# --------------------------------------------------
# Helpers
# --------------------------------------------------

def _int_or_none(value: str) -> Optional[int]:
    value = (value or "").strip()
    if not value:
        return None
    try:
        return int(value)
    except ValueError:
        return None


def _clean(value: str) -> str:
    return (value or "").strip()


def _money(value: str) -> Optional[float]:
    """
    Parse a typed amount into a float.

    Accepts 1200, 1200.50, $1,200.50 and 1 200,50.
    Anything unreadable becomes None rather than 0:
    "unknown" and "free" are different facts, and a
    silent zero would pollute every total.
    """

    text = (value or "").strip()

    if not text:
        return None

    text = (
        text.replace("$", "")
        .replace(" ", "")
        .replace(",", "")
    )

    try:
        return round(float(text), 2)
    except ValueError:
        return None


def _money_label(value) -> str:
    if value is None:
        return "—"
    return f"${value:,.2f}"


# --------------------------------------------------
# Maintenance Dates
#
# One stored fact per plan: last_performed_on.
# The due date is only ever calculated, so the two
# can never disagree.
# --------------------------------------------------

def _plan_rows(plans, today=None):
    """
    Decorate plans for the template: next due date,
    how many days away, and a status the CSS colours.
    """
    today = today or datetime.date.today()
    rows = []

    for plan in plans:
        due = _next_due(plan.last_performed_on, plan.interval_months)
        days = (due - today).days if due else None

        if due is None:
            status = "unset"
            hint = "No last-done date yet"
        elif days < 0:
            status = "overdue"
            hint = "{} day{} overdue".format(-days, "" if days == -1 else "s")
        elif days == 0:
            status = "due"
            hint = "Due today"
        elif days <= 30:
            status = "soon"
            hint = "in {} day{}".format(days, "" if days == 1 else "s")
        else:
            status = "ok"
            hint = "in {} months".format(max(1, round(days / 30)))

        rows.append({
            "plan": plan,
            "item_name": plan.item.item_name if plan.item else "(retired item)",
            "interval_months": plan.interval_months,
            "last_performed_on": plan.last_performed_on,
            "next_due": due.isoformat() if due else None,
            "days": days,
            "status": status,
            "hint": hint,
        })

    rows.sort(key=lambda row: (row["days"] is None, row["days"] or 0))
    return rows


# --------------------------------------------------
# Room tiles (RAG)
#
# The bucket, the roll-up and the hint all come
# from house.services.house_state. Nothing about
# "is this overdue" is decided in this file.
# --------------------------------------------------


def _load_house(db, house_id: int) -> Optional[House]:
    return db.query(House).filter(
        House.id == house_id,
        House.archived == False
    ).first()


def _asset_type_label(key: str) -> str:
    for value, label in ASSET_TYPES:
        if value == key:
            return label
    return key or "Unspecified"


def catalog_items_for(asset_type: str):
    """
    House catalog items that apply to one asset type.

    Matched through the group the item belongs to, so
    no service_items column has to change.
    """

    if not asset_type:
        return []

    codes = [
        code
        for code, name in GROUP_ASSET_TYPE.items()
        if name == asset_type
    ]

    if not codes:
        return []

    db = SessionLocal()

    groups = db.query(ServiceGroup).filter(
        ServiceGroup.domain == "House"
    ).all()

    group_ids = [
        group.id
        for group in groups
        if str(group.group_code) in codes
    ]

    items = []

    if group_ids:
        items = db.query(ServiceItem).filter(
            ServiceItem.group_id.in_(group_ids)
        ).order_by(
            ServiceItem.service_code
        ).all()

    db.close()

    return items


# --------------------------------------------------
# The house maintenance block (B17)
# house_due_block
# Only what needs doing: overdue and due soon, worst first. The shape is copied from the vehicle
# detail page so a house page and a vehicle page read the same way.
#
# It opens its own session on purpose: the page's session is closed by the time the context is built,
# and a summary must never be able to break the page.
# --------------------------------------------------


def _house_due_block(house_id: int, today=None, limit: int = 8):

    today = today or datetime.date.today()

    empty = {
        "status": "none",
        "headline": "nothing scheduled",
        "rows": [],
        "more": 0,
        "scheduled": 0,
        "good": 0,
    }

    db = SessionLocal()

    try:
        plans = db.query(MaintenancePlan).join(
            Device, Device.id == MaintenancePlan.device_id
        ).filter(
            Device.house_id == house_id,
            Device.archived == False,
            MaintenancePlan.archived == False,
        ).all()

        if not plans:
            return empty

        device_ids = {plan.device_id for plan in plans}

        devices = {
            device.id: device
            for device in db.query(Device).filter(
                Device.id.in_(device_ids)
            ).all()
        }

        place_ids = {
            device.place_id for device in devices.values()
            if device.place_id
        }

        places = {
            place.id: place
            for place in db.query(Place).filter(
                Place.id.in_(place_ids)
            ).all()
        } if place_ids else {}

        item_ids = {
            plan.service_item_id for plan in plans
            if plan.service_item_id
        }

        items = {
            item.id: item
            for item in db.query(ServiceItem).filter(
                ServiceItem.id.in_(item_ids)
            ).all()
        } if item_ids else {}

        rows = []
        scheduled = 0
        good = 0

        for plan in plans:
            due = _next_due(plan.last_performed_on, plan.interval_months)

            if due is None:
                continue

            scheduled += 1

            days = (due - today).days
            bucket = _rag_bucket(days)

            if bucket == "ok":
                good += 1
                continue

            if bucket not in ("late", "soon"):
                continue

            device = devices.get(plan.device_id)

            if device is None:
                continue

            place = places.get(device.place_id)
            item = items.get(plan.service_item_id)

            rows.append({
                "device": device.name,
                "room": place.name if place else "Unassigned",
                "item": getattr(item, "item_name", "") or "",
                "days": days,
                "status": "late" if bucket == "late" else "soon",
                "phrase": _hint(days),
            })

        rows.sort(key=lambda row: (
            0 if row["status"] == "late" else 1,
            row["days"],
        ))

        late = sum(1 for row in rows if row["status"] == "late")
        soon = sum(1 for row in rows if row["status"] == "soon")

        if late:
            headline = "{} overdue".format(late)
            if soon:
                headline += " \u00b7 {} due soon".format(soon)
            status = "late"
        elif soon:
            headline = "{} due soon".format(soon)
            status = "soon"
        elif scheduled:
            headline = "all up to date"
            status = "ok"
        else:
            headline = "nothing scheduled"
            status = "none"

        return {
            "status": status,
            "headline": headline,
            "rows": rows[:limit],
            "more": max(0, len(rows) - limit),
            "scheduled": scheduled,
            "good": good,
        }

    except Exception:
        return empty

    finally:
        db.close()


# ==================================================
# END OF house due block
# ==================================================


# --------------------------------------------------
# House Page — Rooms and Devices
# --------------------------------------------------

# B15a: this page IS the house page now. /house/{house_id}
# is the command centre: overview rail, room rails, action
# row. The old /house/{house_id}/inventory URL redirects
# here so nothing that points at it breaks.
@router.get(
    "/house/{house_id}/inventory",
    response_class=HTMLResponse
)
def house_inventory_redirect(
    house_id: int,
    archived: int = 0
):
    url = "/house/{}".format(house_id)
    if archived == 1:
        url += "?archived=1"
    return RedirectResponse(url=url, status_code=303)


@router.get(
    "/house/{house_id}",
    response_class=HTMLResponse
)
def house_inventory_page(
    request: Request,
    house_id: int,
    archived: int = 0
):

    db = SessionLocal()

    house = _load_house(db, house_id)

    if house is None:
        db.close()
        return RedirectResponse(
            url="/house-ui",
            status_code=303
        )

    rooms = db.query(Place).filter(
        Place.house_id == house_id,
        Place.archived == (archived == 1)
    ).order_by(
        Place.parent_id.isnot(None),
        Place.name
    ).all()

    devices = db.query(Device).filter(
        Device.house_id == house_id,
        Device.archived == (archived == 1)
    ).order_by(
        Device.name
    ).all()

    # Money, for the house header. Purchase value is
    # what the devices cost once; service spend is
    # every repair ever recorded against them.
    purchase_total = sum(
        device.purchase_price or 0
        for device in devices
    )

    service_spend = sum(
        record.cost or 0
        for record in db.query(ServiceRecord).filter(
            ServiceRecord.house_id == house_id
        ).all()
    )

    # Every plan on every device in this house, in one
    # query. The tiles and the device rows are two views
    # of the same numbers, so they cannot disagree.
    house_plans = db.query(MaintenancePlan).join(
        Device, Device.id == MaintenancePlan.device_id
    ).filter(
        Device.house_id == house_id,
        Device.archived == (archived == 1),
        MaintenancePlan.archived == False
    ).all()

    # B3: the always-visible "log maintenance" row needs
    # the House catalog, grouped by asset type so the task
    # dropdown can narrow itself to the chosen device.
    house_groups = db.query(ServiceGroup).filter(
        ServiceGroup.domain == "House"
    ).all()

    group_code = {
        group.id: str(group.group_code or "")
        for group in house_groups
    }

    catalog = db.query(ServiceItem).join(
        ServiceGroup, ServiceGroup.id == ServiceItem.group_id
    ).filter(
        ServiceGroup.domain == "House",
        ServiceItem.inactive.isnot(True)
    ).order_by(
        ServiceItem.item_name
    ).all()

    db.close()

    today = datetime.date.today()

    plans_by_device = {}

    for plan in house_plans:
        plans_by_device.setdefault(plan.device_id, []).append(plan)

    device_state = {}

    for device in devices:
        device_state[device.id] = _device_state(
            plans_by_device.get(device.id, []),
            today
        )

    by_place = {}

    for device in devices:
        by_place.setdefault(device.place_id, []).append(device)

    unassigned = by_place.get(None, [])

    # Top-level rooms only; containers render nested
    # under their parent so Garage/Workbench reads as
    # one block.
    roots = [room for room in rooms if room.parent_id is None]

    children = {}

    for room in rooms:
        if room.parent_id:
            children.setdefault(room.parent_id, []).append(room)

    # A room's device count includes anything nested
    # inside it, so Garage does not claim 0 while
    # Workbench underneath it holds one.
    room_count = {}

    for room in roots:
        total = len(by_place.get(room.id) or [])
        for child in children.get(room.id) or []:
            total += len(by_place.get(child.id) or [])
        room_count[room.id] = total

    # One tile per top-level room, folding in anything
    # nested inside it (Garage / Workbench reads as
    # one tile, not two).
    tiles = []

    for room in roots:
        state = _empty_state()

        for device in by_place.get(room.id) or []:
            _merge_state(state, device_state[device.id])

        for child in children.get(room.id) or []:
            for device in by_place.get(child.id) or []:
                _merge_state(state, device_state[device.id])

        tiles.append({"room": room, "state": state})

    if unassigned:
        state = _empty_state()

        for device in unassigned:
            _merge_state(state, device_state[device.id])

        tiles.append({"room": None, "state": state})

    # B15a: worst first. Red, then amber, then rooms with
    # nothing scheduled (unknown), then up to date. Ties
    # alphabetical, so the order is stable between visits.
    _TILE_RANK = {"late": 0, "soon": 1, "none": 2, "ok": 3}

    tiles.sort(
        key=lambda tile: (
            _TILE_RANK.get(tile["state"].get("status"), 4),
            (tile["room"].name if tile["room"] else "zzz unassigned").lower()
        )
    )

    # ----------------------------------------------
    # The maintenance row (B3)
    #
    # Room, device and task narrow each other. The
    # narrowing is done in the browser from data
    # attributes below; with JavaScript off the form
    # still submits, because the server checks that the
    # device belongs to this house.
    # ----------------------------------------------

    room_labels = {}

    for room in roots:
        room_labels[room.id] = room.name
        for child in children.get(room.id) or []:
            room_labels[child.id] = "{} / {}".format(
                room.name, child.name
            )

    log_devices = []

    for device in devices:
        log_devices.append({
            "id": device.id,
            "name": device.name,
            "place_id": device.place_id,
            "asset_type": device.asset_type or "",
            "label": "{}{}".format(
                device.name,
                " — " + room_labels[device.place_id]
                if device.place_id in room_labels else ""
            ),
        })

    log_devices.sort(key=lambda row: row["label"].lower())

    # One entry per catalog item, carrying the asset
    # type it belongs to so the task list can hide
    # everything that does not apply to the device.
    log_items = []

    for item in catalog:
        code = group_code.get(item.group_id, "")
        asset_type = GROUP_ASSET_TYPE.get(code, "")

        if not asset_type:
            continue


        log_items.append({
            "id": item.id,
            "name": item.item_name,
            "months": item.default_period_months or 12,
            "asset_type": asset_type,
        })

    scheduled = {}

    for plan in house_plans:
        scheduled.setdefault(plan.device_id, []).append(
            plan.service_item_id
        )

    log_rooms = [
        {"id": room.id, "label": room.name}
        for room in rooms
    ]

    if any(device.place_id is None for device in devices):
        log_rooms.append({"id": 0, "label": "Unassigned"})

    return templates.TemplateResponse(
        request=request,
        name="house_inventory.html",
        context={
            "request": request,
            "house": house,
            "rooms": roots,
            "children": children,
            "devices_by_place": by_place,
            "unassigned": unassigned,
            "tiles": tiles,
            "house_due": _house_due_block(house_id),
            "room_count": room_count,
            "device_state": device_state,
            "device_hint": _hint,
            "due_soon_days": DUE_SOON_DAYS,
            "asset_types": ASSET_TYPES,
            "asset_type_label": _asset_type_label,
            "show_archived": archived == 1,
            "purchase_total": purchase_total,
            "service_spend": service_spend,
            "money": _money_label,
            "log_rooms": log_rooms,
            "log_devices": log_devices,
            "log_items": log_items,
            "log_scheduled": scheduled,
            "logged": request.query_params.get("logged") == "1",
            "error": None,
        },
    )


# --------------------------------------------------
# Rooms
# --------------------------------------------------

@router.post("/house/{house_id}/room-add")
def room_add(
    house_id: int,
    name: str = Form(""),
    parent_id: str = Form(""),
    place_type: str = Form("room"),
):

    cleaned = _clean(name)

    db = SessionLocal()

    if cleaned:
        existing = db.query(Place).filter(
            Place.house_id == house_id,
            Place.name == cleaned,
            Place.archived == False
        ).first()

        if existing is None:
            db.add(
                Place(
                    house_id=house_id,
                    parent_id=_int_or_none(parent_id),
                    name=cleaned,
                    place_type=_clean(place_type) or "room",
                    archived=False,
                )
            )
            db.commit()

    db.close()

    return RedirectResponse(
        url=f"/house/{house_id}/inventory",
        status_code=303
    )


@router.post("/house/{house_id}/room/{place_id}/rename")
def room_rename(
    house_id: int,
    place_id: int,
    name: str = Form(""),
):

    cleaned = _clean(name)

    if cleaned:
        db = SessionLocal()

        room = db.query(Place).filter(
            Place.id == place_id,
            Place.house_id == house_id
        ).first()

        if room is not None:
            room.name = cleaned
            db.commit()

        db.close()

    return RedirectResponse(
        url=f"/house/{house_id}/inventory",
        status_code=303
    )

# ==================================================
# Room Notes 
# ==================================================



@router.post("/house/{house_id}/room/{place_id}/notes")
def room_notes(
    house_id: int,
    place_id: int,
    notes: str = Form(""),
):
    """
    Save a free-text note for one room (or sub-room).

    places.notes already exists in the model (migration 016),
    so there is no schema change - this is the first thing
    that writes to it.

    An empty submission clears the note (stored as NULL, not "").
    """

    cleaned = (notes or "").strip()

    db = SessionLocal()

    try:
        room = db.query(Place).filter(
            Place.id == place_id,
            Place.house_id == house_id
        ).first()

        if room is not None:
            room.notes = cleaned[:2000] or None
            db.commit()

    finally:
        db.close()

    return RedirectResponse(
        url=f"/house/{house_id}/inventory",
        status_code=303
    )


# ==================================================
# END OF Room Notes 
# ==================================================



@router.post("/house/{house_id}/room/{place_id}/archive")
def room_archive(
    house_id: int,
    place_id: int,
):
    """
    Hide a room, and move its devices to Unassigned.

    Devices are never archived by proxy: a fridge is
    still in the house when you delete the room label.
    """

    db = SessionLocal()

    room = db.query(Place).filter(
        Place.id == place_id,
        Place.house_id == house_id
    ).first()

    if room is not None:
        db.query(Device).filter(
            Device.place_id == room.id
        ).update({"place_id": None})

        room.archived = True
        db.commit()

    db.close()

    return RedirectResponse(
        url=f"/house/{house_id}/inventory",
        status_code=303
    )


# --------------------------------------------------
# Devices
# --------------------------------------------------

@router.post("/house/{house_id}/device-add")
def device_add(
    request: Request,
    house_id: int,
    name: str = Form(""),
    asset_type: str = Form(""),
    serial: str = Form(""),
    qty: str = Form("1"),
    manufacturer: str = Form(""),
    model_name: str = Form(""),
    installed_on: str = Form(""),
    warranty_expiry: str = Form(""),
    purchase_price: str = Form(""),
    purchased_on: str = Form(""),
    purchase_vendor: str = Form(""),
    place_id: str = Form(""),
    notes: str = Form(""),
):

    cleaned_name = _clean(name)
    cleaned_type = _clean(asset_type)
    cleaned_serial = _clean(serial)

    try:
        quantity = int(_clean(qty) or "1")
    except ValueError:
        quantity = 1

    if quantity < 1:
        quantity = 1

    # Bulk rows carry no serial number, by design.
    if quantity > 1:
        cleaned_serial = ""

    if not cleaned_name:

        return RedirectResponse(
            url=f"/house/{house_id}/inventory",
            status_code=303
        )

    db = SessionLocal()

    # A serial identifies one thing. Refuse a duplicate
    # rather than silently creating two records for one
    # water heater.
    if cleaned_serial:
        clash = db.query(Device).filter(
            Device.serial == cleaned_serial,
            Device.archived == False
        ).first()

        if clash is not None:
            db.close()
            return RedirectResponse(
                url=f"/house/{house_id}/inventory"
                f"?error=serial_taken",
                status_code=303
            )

    db.add(
        Device(
            house_id=house_id,
            place_id=_int_or_none(place_id),
            name=cleaned_name,
            asset_type=cleaned_type,
            serial=cleaned_serial,
            qty=quantity,
            manufacturer=_clean(manufacturer),
            model=_clean(model_name),
            installed_on=_clean(installed_on) or None,
            warranty_expiry=_clean(warranty_expiry) or None,
            purchase_price=_money(purchase_price),
            purchased_on=_clean(purchased_on) or None,
            purchase_vendor=_clean(purchase_vendor),
            notes=_clean(notes) or None,
            archived=False,
        )
    )

    db.commit()
    db.close()

    return RedirectResponse(
        url=f"/house/{house_id}/inventory",
        status_code=303
    )


@router.get(
    "/house/{house_id}/device/{device_id}",
    response_class=HTMLResponse
)
def device_detail_page(
    request: Request,
    house_id: int,
    device_id: int,
):

    db = SessionLocal()

    house = _load_house(db, house_id)

    device = db.query(Device).filter(
        Device.id == device_id,
        Device.house_id == house_id
    ).first()

    rooms = db.query(Place).filter(
        Place.house_id == house_id,
        Place.archived == False
    ).order_by(Place.name).all()

    records = []
    plans = []

    if device is not None:
        records = db.query(ServiceRecord).filter(
            ServiceRecord.device_id == device.id
        ).order_by(
            ServiceRecord.performed_on.desc()
        ).all()

        plans = db.query(MaintenancePlan).filter(
            MaintenancePlan.device_id == device.id,
            MaintenancePlan.archived == False
        ).all()

    db.close()

    plan_rows = _plan_rows(plans)

    planned_ids = {row["plan"].service_item_id for row in plan_rows}
    catalog = catalog_items_for(device.asset_type) if device else []
    available_items = [
        item for item in catalog
        if item.id not in planned_ids
    ]

    service_total = sum(
        record.cost or 0
        for record in records
    )

    if house is None or device is None:
        return RedirectResponse(
            url=f"/house/{house_id}/inventory",
            status_code=303
        )

    room = None

    for candidate in rooms:
        if candidate.id == device.place_id:
            room = candidate

    return templates.TemplateResponse(
        request=request,
        name="device_detail.html",
        context={
            "request": request,
            "house": house,
            "device": device,
            "room": room,
            "rooms": rooms,
            "asset_types": ASSET_TYPES,
            "asset_type_label": _asset_type_label(
                device.asset_type
            ),
            "catalog_items": catalog,
            "records": records,
            "service_total": service_total,
            "money": _money_label,
            "plan_rows": plan_rows,
            "available_items": available_items,
        },
    )


@router.post("/house/{house_id}/device/{device_id}/edit")
def device_edit(
    house_id: int,
    device_id: int,
    name: str = Form(""),
    asset_type: str = Form(""),
    serial: str = Form(""),
    qty: str = Form("1"),
    manufacturer: str = Form(""),
    model_name: str = Form(""),
    installed_on: str = Form(""),
    warranty_expiry: str = Form(""),
    purchase_price: str = Form(""),
    purchased_on: str = Form(""),
    purchase_vendor: str = Form(""),
    place_id: str = Form(""),
    notes: str = Form(""),
):

    cleaned_serial = _clean(serial)

    try:
        quantity = int(_clean(qty) or "1")
    except ValueError:
        quantity = 1

    if quantity < 1:
        quantity = 1

    if quantity > 1:
        cleaned_serial = ""

    db = SessionLocal()

    device = db.query(Device).filter(
        Device.id == device_id,
        Device.house_id == house_id
    ).first()

    if device is None:
        db.close()
        return RedirectResponse(
            url=f"/house/{house_id}/inventory",
            status_code=303
        )

    if cleaned_serial:
        clash = db.query(Device).filter(
            Device.serial == cleaned_serial,
            Device.archived == False,
            Device.id != device_id
        ).first()

        if clash is not None:
            db.close()
            return RedirectResponse(
                url=f"/house/{house_id}/device/{device_id}"
                f"?error=serial_taken",
                status_code=303
            )

    device.name = _clean(name) or device.name
    device.asset_type = _clean(asset_type)
    device.serial = cleaned_serial
    device.qty = quantity
    device.manufacturer = _clean(manufacturer)
    device.model = _clean(model_name)
    device.installed_on = _clean(installed_on) or None
    device.warranty_expiry = _clean(warranty_expiry) or None
    device.purchase_price = _money(purchase_price)
    device.purchased_on = _clean(purchased_on) or None
    device.purchase_vendor = _clean(purchase_vendor)
    device.place_id = _int_or_none(place_id)
    device.notes = _clean(notes) or None

    db.commit()
    db.close()

    return RedirectResponse(
        url=f"/house/{house_id}/device/{device_id}",
        status_code=303
    )


@router.post("/house/{house_id}/device/{device_id}/archive")
def device_archive(
    house_id: int,
    device_id: int,
):

    db = SessionLocal()

    device = db.query(Device).filter(
        Device.id == device_id,
        Device.house_id == house_id
    ).first()

    if device is not None:
        device.archived = True
        db.commit()

    db.close()

    return RedirectResponse(
        url=f"/house/{house_id}/inventory",
        status_code=303
    )


@router.post("/house/{house_id}/device/{device_id}/restore")
def device_restore(
    house_id: int,
    device_id: int,
):

    db = SessionLocal()

    device = db.query(Device).filter(
        Device.id == device_id,
        Device.house_id == house_id
    ).first()

    if device is not None:
        device.archived = False
        db.commit()

    db.close()

    return RedirectResponse(
        url=f"/house/{house_id}/inventory?archived=1",
        status_code=303
    )


# --------------------------------------------------
# Service Records — repairs and completed work
# --------------------------------------------------

@router.post("/house/{house_id}/device/{device_id}/service-add")
def service_record_add(
    house_id: int,
    device_id: int,
    performed_on: str = Form(""),
    service_item_name: str = Form(""),
    description: str = Form(""),
    vendor: str = Form(""),
    invoice_number: str = Form(""),
    cost: str = Form(""),
    notes: str = Form(""),
):
    """
    Record a repair or service event on a device.

    The date defaults to today when left blank, so
    logging a repair you just paid for is one field
    and a cost.
    """

    from datetime import date

    db = SessionLocal()

    device = db.query(Device).filter(
        Device.id == device_id,
        Device.house_id == house_id
    ).first()

    if device is None:
        db.close()
        return RedirectResponse(
            url=f"/house/{house_id}/inventory",
            status_code=303
        )

    performed = _clean(performed_on) or date.today().isoformat()

    db.add(
        ServiceRecord(
            device_id=device.id,
            house_id=house_id,
            performed_on=performed,
            service_item_name=_clean(service_item_name),
            description=_clean(description) or None,
            vendor=_clean(vendor),
            invoice_number=_clean(invoice_number),
            cost=_money(cost),
            notes=_clean(notes) or None,
        )
    )

    db.commit()
    db.close()

    return RedirectResponse(
        url=f"/house/{house_id}/device/{device_id}",
        status_code=303
    )


@router.post(
    "/house/{house_id}/device/{device_id}/service/{record_id}/delete"
)
def service_record_delete(
    house_id: int,
    device_id: int,
    record_id: int,
):
    """
    Delete a service record.

    This is the one hard delete in the House module,
    and it is deliberate: a mistyped amount or a
    duplicated entry is not history worth keeping.
    Real history is never deleted, because nothing
    else in this module offers a delete at all.
    """

    db = SessionLocal()

    record = db.query(ServiceRecord).filter(
        ServiceRecord.id == record_id,
        ServiceRecord.device_id == device_id,
        ServiceRecord.house_id == house_id
    ).first()

    if record is not None:
        db.delete(record)
        db.commit()

    db.close()

    return RedirectResponse(
        url=f"/house/{house_id}/device/{device_id}",
        status_code=303
    )


# --------------------------------------------------
# Maintenance Plans
#
# A plan is "this catalog task, this often, last done
# then". Ticking it done writes a real service record
# as well, so the history and the schedule never
# disagree and an invoice always exists behind a date.
# --------------------------------------------------

def _save_plan(db, device, item, months, last_performed_on):
    """
    Create or revive the plan for one device and one
    catalog item.

    A plan is unique per device+item, so "add" on a task
    that is already scheduled means "change it", not a
    second row. Archiving a plan therefore loses nothing:
    adding it again brings the history back.
    """

    plan = db.query(MaintenancePlan).filter(
        MaintenancePlan.device_id == device.id,
        MaintenancePlan.service_item_id == item.id
    ).first()

    if plan is not None:
        plan.archived = False
        plan.interval_months = months
        if _clean(last_performed_on):
            plan.last_performed_on = _clean(last_performed_on)
    else:
        plan = MaintenancePlan(
            device_id=device.id,
            service_item_id=item.id,
            interval_months=months,
            last_performed_on=_clean(last_performed_on) or None,
        )
        db.add(plan)

    return plan


@router.post("/house/{house_id}/device/{device_id}/plan-add")
def plan_add(
    house_id: int,
    device_id: int,
    service_item_id: str = Form(""),
    interval_months: str = Form(""),
    last_performed_on: str = Form(""),
):
    db = SessionLocal()

    device = db.query(Device).filter(
        Device.id == device_id,
        Device.house_id == house_id
    ).first()

    item_id = _int_or_none(service_item_id)

    if device is None or item_id is None:
        db.close()
        return RedirectResponse(
            url=f"/house/{house_id}/device/{device_id}",
            status_code=303
        )

    item = db.query(ServiceItem).filter(
        ServiceItem.id == item_id
    ).first()

    if item is None:
        db.close()
        return RedirectResponse(
            url=f"/house/{house_id}/device/{device_id}",
            status_code=303
        )

    months = _int_or_none(interval_months) or item.default_period_months

    if not months or months < 1:
        months = 12

    existing = db.query(MaintenancePlan).filter(
        MaintenancePlan.device_id == device.id,
        MaintenancePlan.service_item_id == item.id
    ).first()

    if existing is not None:
        # Already scheduled: revive it rather than add a
        # second row. The unique index allows only one.
        existing.archived = False
        existing.interval_months = months
        if _clean(last_performed_on):
            existing.last_performed_on = _clean(last_performed_on)
    else:
        db.add(
            MaintenancePlan(
                device_id=device.id,
                service_item_id=item.id,
                interval_months=months,
                last_performed_on=_clean(last_performed_on) or None,
            )
        )

    db.commit()
    db.close()

    return RedirectResponse(
        url=f"/house/{house_id}/device/{device_id}",
        status_code=303
    )


@router.post("/house/{house_id}/device/{device_id}/plan/{plan_id}/done")
def plan_done(
    house_id: int,
    device_id: int,
    plan_id: int,
    performed_on: str = Form(""),
    cost: str = Form(""),
    vendor: str = Form(""),
):
    """
    Mark a scheduled task done today.

    Writes a service record AND moves the plan's
    last_performed_on, because a ticked box without an
    invoice is not a repair history.
    """

    db = SessionLocal()

    plan = db.query(MaintenancePlan).filter(
        MaintenancePlan.id == plan_id,
        MaintenancePlan.device_id == device_id
    ).first()

    if plan is None:
        db.close()
        return RedirectResponse(
            url=f"/house/{house_id}/device/{device_id}",
            status_code=303
        )

    performed = _clean(performed_on) or datetime.date.today().isoformat()
    item_name = plan.item.item_name if plan.item else ""

    db.add(
        ServiceRecord(
            device_id=device_id,
            house_id=house_id,
            performed_on=performed,
            service_item_name=item_name,
            service_item_id=plan.service_item_id,
            vendor=_clean(vendor),
            invoice_number="",
            cost=_money(cost),
            notes=None,
        )
    )

    plan.last_performed_on = performed

    db.commit()
    db.close()

    return RedirectResponse(
        url=f"/house/{house_id}/device/{device_id}",
        status_code=303
    )


@router.post("/house/{house_id}/device/{device_id}/plan/{plan_id}/delete")
def plan_delete(
    house_id: int,
    device_id: int,
    plan_id: int,
):
    """Stop scheduling a task. Service records are kept."""

    db = SessionLocal()

    plan = db.query(MaintenancePlan).filter(
        MaintenancePlan.id == plan_id,
        MaintenancePlan.device_id == device_id
    ).first()

    if plan is not None:
        plan.archived = True
        db.commit()

    db.close()

    return RedirectResponse(
        url=f"/house/{house_id}/device/{device_id}",
        status_code=303
    )


# --------------------------------------------------
# Log maintenance from the house page (B3)
#
# The row sits above the rooms so a service does not
# need a detour through the device page. It fills the
# same plan the device page would, and when a date is
# given it writes a service record too - the same rule
# as plan_done, because a last-done date with no
# invoice behind it is not a history.
# --------------------------------------------------

@router.post("/house/{house_id}/maintenance-add")
def maintenance_add(
    house_id: int,
    device_id: str = Form(""),
    service_item_id: str = Form(""),
    last_performed_on: str = Form(""),
):
    db = SessionLocal()

    device = db.query(Device).filter(
        Device.id == _int_or_none(device_id),
        Device.house_id == house_id,
        Device.archived == False
    ).first()

    item = db.query(ServiceItem).filter(
        ServiceItem.id == _int_or_none(service_item_id)
    ).first()

    if device is None or item is None:
        db.close()
        return RedirectResponse(
            url=f"/house/{house_id}/inventory?logged=0",
            status_code=303
        )

    months = item.default_period_months or 12

    if months < 1:
        months = 12

    performed = _clean(last_performed_on)

    _save_plan(db, device, item, months, performed)

    if performed:
        db.add(
            ServiceRecord(
                device_id=device.id,
                house_id=house_id,
                performed_on=performed,
                service_item_name=item.item_name,
                service_item_id=item.id,
                vendor="",
                invoice_number="",
                cost=None,
                notes=None,
            )
        )

    place_id = device.place_id

    db.commit()
    db.close()

    anchor = "#room-{}".format(place_id) if place_id else "#room-unassigned"

    return RedirectResponse(
        url=f"/house/{house_id}/inventory?logged=1{anchor}",
        status_code=303
    )

