# ==================================================
# House documents router
#
# Replaces the two dead buttons on house_detail.html
# ("View Documents" and "Upload Document") with working ones.
#
# These queries are scoped by house_id, never by domain, so
# they cannot leak vehicle documents. document_vehicle.py is
# not touched at all - vehicle pages keep their own router and
# their own filter.
# ==================================================

import os

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, RedirectResponse
from sqlalchemy.orm import Session

from database import SessionLocal
from models import Document

from shared.template_loader import templates

from helpers.document_naming import (
    KIND_PRESETS,
    PROPERTY,
    ROOM_PRESETS,
    WHY_PRESETS,
    guess_year,
    is_reserved_room_name,
)
from helpers.house_documents import (
    archive_house_document_file,
    resolve_house_document_path,
    save_house_document_file,
)

from house.models.house_model import House
from house.models.place_model import Place
from house.models.device_model import Device

router = APIRouter()

MAX_UPLOAD_BYTES = 25 * 1024 * 1024

ALLOWED_EXTENSIONS = {
    ".pdf", ".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic",
    ".doc", ".docx", ".xls", ".xlsx", ".txt", ".csv", ".zip",
}


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _house_or_404(db: Session, house_id: int) -> House:
    house = db.query(House).filter(House.id == house_id).first()
    if not house:
        raise HTTPException(status_code=404, detail="House not found")
    return house


def _rooms_and_devices(db: Session, house_id: int):
    rooms = (
        db.query(Place)
        .filter(Place.house_id == house_id)
        .order_by(Place.name)
        .all()
    )
    devices = (
        db.query(Device)
        .filter(Device.house_id == house_id)
        .order_by(Device.name)
        .all()
    )
    return rooms, devices


def _room_name(db: Session, place_id):
    if not place_id:
        return PROPERTY
    place = db.query(Place).filter(Place.id == place_id).first()
    return place.name if place else PROPERTY


@router.get("/house/{house_id}/documents", name="house_documents")
def list_house_documents(request: Request, house_id: int, db: Session = Depends(get_db)):
    house = _house_or_404(db, house_id)

    rows = (
        db.query(Document)
        .filter(Document.house_id == house_id)
        .order_by(Document.archived, Document.doc_year, Document.file_name)
        .all()
    )

    # Group by room, then by device name inside the room.
    # Property-level documents (no place_id) come last.
    groups = {}
    for doc in rows:
        place = db.query(Place).filter(Place.id == doc.place_id).first() if doc.place_id else None
        room = place.name if place else PROPERTY
        device = db.query(Device).filter(Device.id == doc.device_id).first() if doc.device_id else None
        item = device.name if device else ""
        groups.setdefault(room, {}).setdefault(item, []).append(doc)

    ordered = sorted(
        groups.items(),
        key=lambda kv: (kv[0] == PROPERTY, kv[0].lower()),
    )

    return templates.TemplateResponse(
        request,
        "house_documents.html",
        {
            "request": request,
            "house": house,
            "groups": ordered,
            "property_label": PROPERTY,
            "document_count": len(rows),
        },
    )


@router.get("/house/{house_id}/upload", name="house_document_upload_form")
def upload_form(request: Request, house_id: int, db: Session = Depends(get_db)):
    house = _house_or_404(db, house_id)
    rooms, devices = _rooms_and_devices(db, house_id)

    return templates.TemplateResponse(
        request,
        "house_document_upload.html",
        {
            "request": request,
            "house": house,
            "rooms": rooms,
            "devices": devices,
            "room_presets": ROOM_PRESETS,
            "why_presets": WHY_PRESETS,
            "kind_presets": KIND_PRESETS,
            "property_label": PROPERTY,
            "error": None,
            "form": {},
        },
    )


@router.post("/house/{house_id}/upload", name="house_document_upload")
async def upload_document(
    request: Request,
    house_id: int,
    file: UploadFile = File(...),
    room_name: str = Form(""),
    device_id: str = Form(""),
    why: str = Form(""),
    kind: str = Form(""),
    year: str = Form(""),
    given_name: str = Form(""),
    notes: str = Form(""),
    db: Session = Depends(get_db),
):
    house = _house_or_404(db, house_id)
    rooms, devices = _rooms_and_devices(db, house_id)

    def back(error):
        return templates.TemplateResponse(
            request,
            "house_document_upload.html",
            {
                "request": request,
                "house": house,
                "rooms": rooms,
                "devices": devices,
                "room_presets": ROOM_PRESETS,
                "why_presets": WHY_PRESETS,
                "kind_presets": KIND_PRESETS,
                "property_label": PROPERTY,
                "error": error,
                "form": {
                    "room_name": room_name,
                    "device_id": device_id,
                    "why": why,
                    "kind": kind,
                    "year": year,
                    "given_name": given_name,
                    "notes": notes,
                },
            },
            status_code=400,
        )

    if not file or not file.filename:
        return back("Choose a file first.")

    ext = os.path.splitext(file.filename)[1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        return back(f"{ext or 'That file type'} is not accepted. Allowed: "
                    + ", ".join(sorted(ALLOWED_EXTENSIONS)))

    content = await file.read()
    if len(content) > MAX_UPLOAD_BYTES:
        return back("File is larger than 25 MB.")
    if not content:
        return back("That file is empty.")

    room_name = (room_name or "").strip()
    is_property_doc = (not room_name) or is_reserved_room_name(room_name)
    if room_name and is_reserved_room_name(room_name) and room_name.lower() != PROPERTY.lower():
        room_name = PROPERTY

    place = None
    if not is_property_doc:
        place = (
            db.query(Place)
            .filter(Place.house_id == house_id, Place.name == room_name)
            .first()
        )

    device = None
    if device_id and str(device_id).isdigit():
        device = (
            db.query(Device)
            .filter(Device.id == int(device_id), Device.house_id == house_id)
            .first()
        )
        if device and device.place_id:
            place = db.query(Place).filter(Place.id == device.place_id).first()

    resolved_room = place.name if place else PROPERTY
    resolved_item = device.name if device else ""

    year = guess_year(year) or guess_year(given_name)
    given_name = (given_name or "").strip() or os.path.splitext(file.filename)[0]

    try:
        stored_name, rel_path = save_house_document_file(
            house=house,
            original_filename=file.filename,
            content=content,
            room=resolved_room,
            item=resolved_item,
            why=(why or "").strip(),
            kind=(kind or "").strip(),
            year=year,
            given_name=given_name,
        )
    except RuntimeError as exc:
        return back(str(exc))
    except OSError as exc:
        return back(f"Could not write the file: {exc}")

    doc = Document(
        domain="House",
        house_id=house.id,
        place_id=place.id if place else None,
        device_id=device.id if device else None,
        document_type=(kind or "Other").strip() or "Other",
        file_name=file.filename,
        file_path=rel_path,
        notes=notes or None,
        why=(why or "").strip() or None,
        kind=(kind or "").strip() or None,
        doc_year=year or None,
        given_name=given_name,
        archived=False,
    )
    db.add(doc)
    db.commit()

    return RedirectResponse(url=f"/house/{house.id}/documents", status_code=303)


@router.get("/house/documents/{document_id}/download", name="house_document_download")
def download_house_document(document_id: int, db: Session = Depends(get_db)):
    doc = db.query(Document).filter(Document.id == document_id, Document.house_id != None).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    try:
        path = resolve_house_document_path(doc.file_path)
    except Exception:
        raise HTTPException(status_code=404, detail="File path is missing")

    if not os.path.exists(path):
        raise HTTPException(status_code=404, detail="File is missing from disk")

    return FileResponse(
        path,
        filename=os.path.basename(path),
        media_type="application/octet-stream",
    )


@router.post("/house/documents/{document_id}/archive", name="house_document_archive")
def archive_house_document(document_id: int, db: Session = Depends(get_db)):
    doc = db.query(Document).filter(Document.id == document_id, Document.house_id != None).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    new_path = archive_house_document_file(doc.file_path)
    doc.file_path = new_path
    doc.archived = True
    db.commit()

    return RedirectResponse(url=f"/house/{doc.house_id}/documents", status_code=303)
