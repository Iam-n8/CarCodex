# --------------------------------------------------
# house_maintenance_ui.py
#
# Add Maintenance Visit, for a house (Update 22 -> 23)
#
# One visit, many tasks: a date, a vendor, an invoice
# number, a total cost and notes for the call-out, then
# any number of tasks ticked from the House catalog.
# One receipt can be attached to the whole visit.
#
# On save: one service record per ticked task (sharing
# the visit's date, vendor, invoice and notes), the
# plan's last_performed_on moved forward for each, and
# the document linked from every record it covers.
# Every record of a visit carries the same visit_id,
# so the visit can be edited or deleted as a unit.
#
# Cost is per visit, so the total is written on the
# primary record only - the additional ones would
# otherwise count the same money again in any total.
#
# Whole House: every house has a reserved place and
# device called "Whole House" (migration 020), so
# house-wide work - pest control, gutters - has
# somewhere to live without inventing a room.
#
# Update 23:
#   - Vendor is a dropdown of House vendors (preferred
#     first) with an Add a vendor link.
#   - "Other task" box for work not in the catalog.
#   - Each task shows its interval; a ticked task can
#     override the interval for this visit.
#   - Edit / delete a logged visit as a unit.
# --------------------------------------------------

import os
from typing import List, Optional

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse

from database import SessionLocal
from models import Document, ServiceGroup, ServiceItem, Vendor

from house.models.house_model import House
from house.models.place_model import Place
from house.models.device_model import Device
from house.models.service_record_model import ServiceRecord
from house.models.maintenance_plan_model import MaintenancePlan

from shared.template_loader import templates

from helpers.house_documents import save_house_document_file
from helpers.document_naming import guess_year

router = APIRouter()

WHOLE_HOUSE = "Whole House"

MAX_UPLOAD_BYTES = 25 * 1024 * 1024

ALLOWED_EXTENSIONS = {
    ".pdf", ".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic",
    ".doc", ".docx", ".xls", ".xlsx", ".txt", ".csv", ".zip",
}


def _int_or_none(value) -> Optional[int]:
    text = (str(value) if value is not None else "").strip()
    if not text:
        return None
    try:
        return int(text)
    except ValueError:
        return None


def _clean(value) -> str:
    return (value or "").strip()


def _money(value) -> Optional[float]:
    """Parse a typed amount. Unreadable becomes None, never 0."""
    text = (value or "").strip()
    if not text:
        return None
    text = text.replace("$", "").replace(" ", "").replace(",", "")
    try:
        return round(float(text), 2)
    except ValueError:
        return None


def _months(value, fallback: int) -> int:
    """A sane interval in months, or the catalog default."""
    n = _int_or_none(value)
    if n is None or n < 1 or n > 600:
        return fallback
    return n


def _overrides(form) -> dict:
    """interval_<item_id> -> months from the submitted form."""
    found = {}
    for key in form.keys():
        if key.startswith("interval_"):
            item_id = _int_or_none(key[len("interval_"):])
            if item_id is not None:
                found[item_id] = form.get(key)
    return found


def _save_plan(db, device, item, months, last_performed_on):
    """Same rule as the house page bar: one plan per device+item."""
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


def _place_labels(places):
    """Room label, with 'Parent / Child' for containers."""
    by_id = {p.id: p for p in places}
    labels = {}
    for p in places:
        if p.parent_id and p.parent_id in by_id:
            labels[p.id] = "{} / {}".format(by_id[p.parent_id].name, p.name)
        else:
            labels[p.id] = p.name
    return labels


def _whole_house_device(db, house_id):
    return db.query(Device).join(
        Place, Place.id == Device.place_id
    ).filter(
        Device.house_id == house_id,
        Place.house_id == house_id,
        Place.name == WHOLE_HOUSE,
        Place.archived == False,
        Device.name == WHOLE_HOUSE,
        Device.archived == False
    ).first()


def _house_vendors(db):
    """House vendors, preferred first - same shape as the vehicle list."""
    return db.query(Vendor).filter(
        Vendor.archived == False,
        (
            (Vendor.domain == "House")
            | (Vendor.domain == None)  # noqa: E711
        )
    ).order_by(
        Vendor.is_preferred.desc(),
        Vendor.name
    ).all()


def _task_groups(db):
    groups = db.query(ServiceGroup).filter(
        ServiceGroup.domain == "House",
        ServiceGroup.inactive.isnot(True)
    ).order_by(
        ServiceGroup.display_order,
        ServiceGroup.group_code
    ).all()

    items = db.query(ServiceItem).filter(
        ServiceItem.domain == "House",
        ServiceItem.inactive.isnot(True)
    ).order_by(
        ServiceItem.service_code
    ).all()

    items_by_group = {}
    for item in items:
        items_by_group.setdefault(item.group_id, []).append({
            "id": item.id,
            "name": item.item_name,
            "code": item.service_code,
            "months": item.default_period_months or 12,
        })

    task_groups = []
    for group in groups:
        group_items = items_by_group.get(group.id) or []
        if group_items:
            task_groups.append({
                "id": group.id,
                "name": group.name,
                "items": group_items,
            })

    return task_groups


def _next_visit_id(db) -> int:
    """One id per visit, shared by every record it wrote."""
    highest = db.query(ServiceRecord.visit_id).order_by(
        ServiceRecord.visit_id.desc()
    ).first()
    current = highest[0] if highest and highest[0] else 0
    return int(current) + 1


def _device_rows(db, house_id):
    places = db.query(Place).filter(
        Place.house_id == house_id,
        Place.archived == False
    ).order_by(
        Place.parent_id.isnot(None),
        Place.name
    ).all()

    labels = _place_labels(places)

    devices = db.query(Device).filter(
        Device.house_id == house_id,
        Device.archived == False
    ).order_by(Device.name).all()

    # Whole House device last so a real device is the
    # easy pick, but it is there for house-wide work.
    device_rows = []
    for device in devices:
        room = labels.get(device.place_id, "Unassigned")
        device_rows.append({
            "id": device.id,
            "name": device.name,
            "place_id": device.place_id or 0,
            "label": "{} — {}".format(device.name, room),
            "whole_house": room == WHOLE_HOUSE,
        })

    device_rows.sort(key=lambda r: (r["whole_house"], r["label"].lower()))

    place_rows = [{"id": p.id, "label": labels[p.id],
                   "whole_house": p.name == WHOLE_HOUSE}
                  for p in places]
    place_rows.sort(key=lambda r: (not r["whole_house"], r["label"].lower()))

    return place_rows, device_rows


def _vendor_rows(vendors):
    return [{
        "id": v.id,
        "name": v.name,
        "preferred": bool(v.is_preferred),
    } for v in vendors]


# --------------------------------------------------
# Add Visit
# --------------------------------------------------

@router.get("/house/{house_id}/maintenance-add", response_class=HTMLResponse)
def house_maintenance_add_page(request: Request, house_id: int):

    db = SessionLocal()

    house = db.query(House).filter(House.id == house_id).first()

    if house is None:
        db.close()
        return RedirectResponse(url="/house-ui", status_code=303)

    place_rows, device_rows = _device_rows(db, house_id)

    vendors = _vendor_rows(_house_vendors(db))

    task_groups = _task_groups(db)

    error = request.query_params.get("error") or ""

    db.close()

    return templates.TemplateResponse(
        request=request,
        name="house_maintenance_add.html",
        context={
            "request": request,
            "house": house,
            "places": place_rows,
            "devices": device_rows,
            "task_groups": task_groups,
            "vendors": vendors,
            "error": error,
            "mode": "add",
            "visit_id": None,
        },
    )


@router.post("/house/{house_id}/maintenance-add-visit")
async def house_maintenance_add_visit(
    house_id: int,
    request: Request,
    place_id: str = Form(""),
    device_id: str = Form(""),
    performed_on: str = Form(""),
    vendor: str = Form(""),
    invoice_number: str = Form(""),
    total_cost: str = Form(""),
    notes: str = Form(""),
    additional_services: List[str] = Form([]),
    other_task: str = Form(""),
    document: Optional[UploadFile] = File(None),
):

    def back(code: str):
        return RedirectResponse(
            url=f"/house/{house_id}/maintenance-add?error={code}#visit-form",
            status_code=303
        )

    db = SessionLocal()

    house = db.query(House).filter(House.id == house_id).first()

    if house is None:
        db.close()
        return RedirectResponse(url="/house-ui", status_code=303)

    performed = _clean(performed_on)

    if not performed:
        db.close()
        return back("date")

    # ----------------------------------------------
    # Device (falls back to the Whole House device)
    # ----------------------------------------------

    device = None

    device_pk = _int_or_none(device_id)

    if device_pk is not None:
        device = db.query(Device).filter(
            Device.id == device_pk,
            Device.house_id == house_id,
            Device.archived == False
        ).first()

    if device is None:
        device = _whole_house_device(db, house_id)

    if device is None:
        db.close()
        return back("device")

    place = None
    place_pk = _int_or_none(place_id)

    if place_pk is not None:
        place = db.query(Place).filter(
            Place.id == place_pk,
            Place.house_id == house_id
        ).first()

    if place is None and device.place_id:
        place = db.query(Place).filter(
            Place.id == device.place_id
        ).first()

    # ----------------------------------------------
    # Tasks: ticked ones, plus the "Other" text
    # ----------------------------------------------

    wanted = []

    for value in additional_services or []:
        pk = _int_or_none(value)
        if pk is not None and pk not in wanted:
            wanted.append(pk)

    other_text = _clean(other_task)

    if not wanted and not other_text:
        db.close()
        return back("task")

    items = db.query(ServiceItem).filter(
        ServiceItem.id.in_(wanted),
        ServiceItem.domain == "House"
    ).all() if wanted else []

    by_id = {item.id: item for item in items}

    ordered = [by_id[pk] for pk in wanted if pk in by_id]

    if not ordered and not other_text:
        db.close()
        return back("task")

    # ----------------------------------------------
    # Visit facts
    # ----------------------------------------------

    total = _money(total_cost)

    vendor_text = _clean(vendor)
    invoice_text = _clean(invoice_number)
    notes_text = _clean(notes) or None

    overrides = _overrides(await request.form())

    # ----------------------------------------------
    # Document: one receipt for the whole visit
    # ----------------------------------------------

    doc = None

    if document is not None and (document.filename or "").strip():

        extension = os.path.splitext(document.filename)[1].lower()

        if extension not in ALLOWED_EXTENSIONS:
            db.close()
            return back("filetype")

        content = await document.read()

        if not content:
            db.close()
            return back("fileempty")

        if len(content) > MAX_UPLOAD_BYTES:
            db.close()
            return back("filebig")

        primary_name = ordered[0].item_name if ordered else other_text

        room_label = place.name if place is not None else WHOLE_HOUSE
        year = guess_year(performed) or ""

        try:
            stored_name, rel_path = save_house_document_file(
                house=house,
                original_filename=document.filename,
                content=content,
                room=room_label,
                item=device.name,
                why=primary_name,
                kind="Receipt",
                year=year,
                given_name=(primary_name or document.filename),
            )
        except RuntimeError:
            db.close()
            return back("save")
        except OSError:
            db.close()
            return back("save")

        doc = Document(
            domain="House",
            house_id=house.id,
            place_id=place.id if place is not None else None,
            device_id=device.id,
            document_type="Receipt",
            file_name=document.filename,
            file_path=rel_path,
            notes=None,
            why=primary_name,
            kind="Receipt",
            doc_year=year or None,
            given_name=primary_name,
            archived=False,
        )

        db.add(doc)
        db.flush()

    # ----------------------------------------------
    # Records + plans
    # ----------------------------------------------

    visit_id = _next_visit_id(db)

    first_record = True

    for item in ordered:

        db.add(
            ServiceRecord(
                device_id=device.id,
                house_id=house_id,
                visit_id=visit_id,
                performed_on=performed,
                service_item_name=item.item_name,
                service_item_id=item.id,
                vendor=vendor_text,
                invoice_number=invoice_text,
                cost=(total if first_record else None),
                notes=notes_text,
                document_id=(doc.id if doc is not None else None),
            )
        )

        first_record = False

        default_months = item.default_period_months or 12
        if default_months < 1:
            default_months = 12

        months = _months(overrides.get(item.id), default_months)

        _save_plan(db, device, item, months, performed)

    if other_text:
        db.add(
            ServiceRecord(
                device_id=device.id,
                house_id=house_id,
                visit_id=visit_id,
                performed_on=performed,
                service_item_name=other_text,
                service_item_id=None,
                vendor=vendor_text,
                invoice_number=invoice_text,
                cost=(total if first_record else None),
                notes=notes_text,
                document_id=(doc.id if doc is not None else None),
            )
        )

    db.commit()
    db.close()

    return RedirectResponse(
        url=f"/house/{house_id}/inventory?logged=1",
        status_code=303
    )


# --------------------------------------------------
# Edit Visit
# --------------------------------------------------

def _visit_records(db, house_id, visit_id):
    return db.query(ServiceRecord).filter(
        ServiceRecord.house_id == house_id,
        ServiceRecord.visit_id == visit_id
    ).order_by(ServiceRecord.id.asc()).all()


@router.get("/house/{house_id}/visit/{visit_id}/edit", response_class=HTMLResponse)
def house_visit_edit_page(request: Request, house_id: int, visit_id: int):

    db = SessionLocal()

    house = db.query(House).filter(House.id == house_id).first()

    records = _visit_records(db, house_id, visit_id) if house else []

    if house is None or not records:
        db.close()
        return RedirectResponse(
            url=f"/house/{house_id}/inventory" if house else "/house-ui",
            status_code=303
        )

    first = records[0]

    device = db.query(Device).filter(Device.id == first.device_id).first()

    cost_record = next((r for r in records if r.cost is not None), first)

    doc = None
    if first.document_id:
        doc = db.query(Document).filter(Document.id == first.document_id).first()

    ticked = [str(r.service_item_id) for r in records
              if r.service_item_id is not None]

    other_names = [r.service_item_name for r in records
                   if r.service_item_id is None]

    # Current interval per task from the device plans
    plan_months = {}
    for plan in db.query(MaintenancePlan).filter(
        MaintenancePlan.device_id == device.id
    ).all():
        if plan.service_item_id is not None and plan.interval_months:
            plan_months[str(plan.service_item_id)] = plan.interval_months

    place_rows, device_rows = _device_rows(db, house_id)

    context = {
        "request": request,
        "house": house,
        "places": place_rows,
        "devices": device_rows,
        "task_groups": _task_groups(db),
        "vendors": _vendor_rows(_house_vendors(db)),
        "error": request.query_params.get("error") or "",
        "mode": "edit",
        "visit_id": visit_id,
        "device_name": device.name if device is not None else "",
        "ticked": ticked,
        "plan_months": plan_months,
        "visit": {
            "performed_on": first.performed_on or "",
            "vendor": first.vendor or "",
            "invoice_number": first.invoice_number or "",
            "total_cost": ("{:.2f}".format(cost_record.cost)
                           if cost_record.cost is not None else ""),
            "notes": first.notes or "",
            "other_task": ", ".join(other_names),
            "document_name": doc.file_name if doc is not None else "",
        },
    }

    db.close()

    return templates.TemplateResponse(
        request=request,
        name="house_visit_edit.html",
        context=context,
    )


@router.post("/house/{house_id}/visit/{visit_id}/edit")
async def house_visit_edit_submit(
    house_id: int,
    visit_id: int,
    request: Request,
    performed_on: str = Form(""),
    vendor: str = Form(""),
    invoice_number: str = Form(""),
    total_cost: str = Form(""),
    notes: str = Form(""),
    additional_services: List[str] = Form([]),
    other_task: str = Form(""),
    document: Optional[UploadFile] = File(None),
):

    def back(code: str):
        return RedirectResponse(
            url=f"/house/{house_id}/visit/{visit_id}/edit?error={code}",
            status_code=303
        )

    db = SessionLocal()

    house = db.query(House).filter(House.id == house_id).first()

    records = _visit_records(db, house_id, visit_id) if house else []

    if house is None or not records:
        db.close()
        return RedirectResponse(url="/house-ui", status_code=303)

    performed = _clean(performed_on)

    if not performed:
        db.close()
        return back("date")

    first = records[0]

    device = db.query(Device).filter(Device.id == first.device_id).first()

    if device is None:
        db.close()
        return RedirectResponse(url=f"/house/{house_id}/inventory", status_code=303)

    wanted = []
    for value in additional_services or []:
        pk = _int_or_none(value)
        if pk is not None and pk not in wanted:
            wanted.append(pk)

    other_text = _clean(other_task)

    if not wanted and not other_text:
        db.close()
        return back("task")

    items = db.query(ServiceItem).filter(
        ServiceItem.id.in_(wanted),
        ServiceItem.domain == "House"
    ).all() if wanted else []

    by_id = {item.id: item for item in items}
    ordered = [by_id[pk] for pk in wanted if pk in by_id]

    if not ordered and not other_text:
        db.close()
        return back("task")

    total = _money(total_cost)
    vendor_text = _clean(vendor)
    invoice_text = _clean(invoice_number)
    notes_text = _clean(notes) or None

    overrides = _overrides(await request.form())

    # ----------------------------------------------
    # Receipt: keep, replace or leave alone
    # ----------------------------------------------

    old_doc = None
    if first.document_id:
        old_doc = db.query(Document).filter(
            Document.id == first.document_id
        ).first()

    new_doc = old_doc

    if document is not None and (document.filename or "").strip():

        extension = os.path.splitext(document.filename)[1].lower()

        if extension not in ALLOWED_EXTENSIONS:
            db.close()
            return back("filetype")

        content = await document.read()

        if not content:
            db.close()
            return back("fileempty")

        if len(content) > MAX_UPLOAD_BYTES:
            db.close()
            return back("filebig")

        place = db.query(Place).filter(Place.id == device.place_id).first() \
            if device.place_id else None

        primary_name = ordered[0].item_name if ordered else other_text
        room_label = place.name if place is not None else WHOLE_HOUSE
        year = guess_year(performed) or ""

        try:
            stored_name, rel_path = save_house_document_file(
                house=house,
                original_filename=document.filename,
                content=content,
                room=room_label,
                item=device.name,
                why=primary_name,
                kind="Receipt",
                year=year,
                given_name=(primary_name or document.filename),
            )
        except RuntimeError:
            db.close()
            return back("save")
        except OSError:
            db.close()
            return back("save")

        new_doc = Document(
            domain="House",
            house_id=house.id,
            place_id=place.id if place is not None else None,
            device_id=device.id,
            document_type="Receipt",
            file_name=document.filename,
            file_path=rel_path,
            notes=None,
            why=primary_name,
            kind="Receipt",
            doc_year=year or None,
            given_name=primary_name,
            archived=False,
        )

        db.add(new_doc)
        db.flush()

        if old_doc is not None:
            old_doc.archived = True

    # ----------------------------------------------
    # Reconcile the records of this visit
    # ----------------------------------------------

    body_records = [r for r in records if r.service_item_id is not None]
    other_records = [r for r in records if r.service_item_id is None]

    by_item = {}
    for record in body_records:
        if record.service_item_id not in by_item:
            by_item[record.service_item_id] = record

    new_order = []

    for item in ordered:
        record = by_item.pop(item.id, None)
        if record is None:
            record = ServiceRecord(
                device_id=device.id,
                house_id=house_id,
                visit_id=visit_id,
                service_item_name=item.item_name,
                service_item_id=item.id,
                performed_on=performed,
                vendor=vendor_text,
                invoice_number=invoice_text,
                notes=notes_text,
            )
            db.add(record)
        else:
            record.service_item_name = item.item_name
        new_order.append(record)

    # Tasks unticked are removed from the visit
    for record in by_item.values():
        db.delete(record)

    # "Other" task: reuse the first one, drop extras
    other_record = other_records[0] if other_records else None

    if other_text:
        if other_record is None:
            other_record = ServiceRecord(
                device_id=device.id,
                house_id=house_id,
                visit_id=visit_id,
                service_item_name=other_text,
                service_item_id=None,
                performed_on=performed,
                vendor=vendor_text,
                invoice_number=invoice_text,
                notes=notes_text,
            )
            db.add(other_record)
        else:
            other_record.service_item_name = other_text
        new_order.append(other_record)
        for extra in other_records[1:]:
            db.delete(extra)
    else:
        for record in other_records:
            db.delete(record)

    # Shared fields, cost on the first record only
    for index, record in enumerate(new_order):
        record.performed_on = performed
        record.vendor = vendor_text
        record.invoice_number = invoice_text
        record.notes = notes_text
        record.cost = total if index == 0 else None
        record.document_id = new_doc.id if new_doc is not None else None

    # Plans move forward for ticked tasks, with the interval used
    for item in ordered:
        default_months = item.default_period_months or 12
        if default_months < 1:
            default_months = 12
        months = _months(overrides.get(item.id), default_months)
        _save_plan(db, device, item, months, performed)

    db.commit()
    db.close()

    return RedirectResponse(
        url=f"/house/{house_id}/inventory?logged=1",
        status_code=303
    )


# --------------------------------------------------
# Delete Visit
# --------------------------------------------------

@router.post("/house/{house_id}/visit/{visit_id}/delete")
def house_visit_delete(
    house_id: int,
    visit_id: int,
    delete_receipt: str = Form(""),
):

    db = SessionLocal()

    records = _visit_records(db, house_id, visit_id)

    doc_ids = set()
    for record in records:
        if record.document_id:
            doc_ids.add(record.document_id)
        db.delete(record)

    if delete_receipt == "on":
        for doc_id in doc_ids:
            doc = db.query(Document).filter(Document.id == doc_id).first()
            if doc is not None:
                doc.archived = True

    db.commit()
    db.close()

    return RedirectResponse(
        url=f"/house/{house_id}/inventory",
        status_code=303
    )
