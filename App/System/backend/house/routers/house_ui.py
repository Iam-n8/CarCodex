# App/System/backend/house/routers/house_ui.py

import re
import re
from typing import Any, Dict, Optional

from fastapi import APIRouter, Request, Form
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse

from shared.template_loader import templates
from house.services.address_lookup_service import (
    AddressLookupService,
    address_key,
)
from house.services.data_export_service import HouseDataExportService

from database import SessionLocal
from house.models.house_model import House
from house.services import house_state as rollup



router = APIRouter()
address_service = AddressLookupService()
data_export_service = HouseDataExportService()


_FORBIDDEN_IN_FOLDER = set('\\/:*?"<>|')


def _safe_folder_name(text: str) -> str:
    """A Windows-safe folder component, same shape Migration 018 uses.

    11089 Chicory Ridge  ->  11089_Chicory_Ridge
    The folder name is decided once, when the house is created, and
    stored in houses.folder_name. It is never rebuilt from address
    text afterwards, so editing an address cannot strand documents.
    """
    cleaned = "".join(
        "_" if ch in _FORBIDDEN_IN_FOLDER else ch
        for ch in (text or "").strip()
    )
    cleaned = re.sub(r"\s+", "_", cleaned)
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    return cleaned or "Unnamed"


def _optional_int(value: str) -> Optional[int]:
    value = (value or "").strip()
    if not value:
        return None
    try:
        return int(float(value))
    except ValueError:
        return None


def _optional_float(value: str) -> Optional[float]:
    value = (value or "").strip()
    if not value:
        return None
    try:
        return float(value)
    except ValueError:
        return None


def find_duplicate_house(
    db,
    key: str,
    parcel_id: str = "",
    exclude_id: Optional[int] = None,
) -> Optional[House]:
    """Return an existing house with the same normalized address or parcel id."""

    query = db.query(House).filter(House.archived == False)

    if exclude_id is not None:
        query = query.filter(House.id != exclude_id)

    parcel_id = (parcel_id or "").strip()

    for house in query.all():
        if parcel_id and (house.parcel_id or "").strip() == parcel_id:
            return house

        existing_key = address_key(
            house.address or "",
            house.city or "",
            house.zip_code or "",
        )

        if existing_key == key:
            return house

    return None


# ----------------------------------------------------------------------
# Pages
# ----------------------------------------------------------------------


@router.get("/house-ui", response_class=HTMLResponse)
def house_ui(request: Request):

    db = SessionLocal()

    houses = db.query(
        House
    ).filter(
        House.archived == False
    ).order_by(
        House.id.desc()
    ).all()

    # One roll-up for every card on the page: two
    # queries, not two per house. Same code the room
    # tiles use, so the colours always agree.
    states = rollup.house_states(
        db,
        [house.id for house in houses]
    )

    db.close()

    return templates.TemplateResponse(
        request=request,
        name="house_ui.html",
        context={
            "request": request,
            "houses": houses,
            "house_state": states,
            "house_summary": rollup.summary,
            "house_due_hint": rollup.hint,
            "due_soon_days": rollup.DUE_SOON_DAYS,
        },
    )


@router.get("/house-add", response_class=HTMLResponse)
def house_add_page(request: Request):

    return templates.TemplateResponse(
        request=request,
        name="house_add.html",
        context={
            "request": request,
            "error": None,
            "values": {},
        },
    )


# B15a: /house/{house_id} is now the command centre, served
# by house_inventory_ui.py. This route had to go: two handlers
# on one path, and FastAPI would pick whichever was registered
# first. /house/{house_id}/edit below is untouched.


@router.get("/house/{house_id}/edit", response_class=HTMLResponse)
def house_edit_page(
    request: Request,
    house_id: int
):

    db = SessionLocal()

    house = db.query(
        House
    ).filter(
        House.id == house_id,
        House.archived == False
    ).first()

    db.close()

    if house is None:

        return RedirectResponse(
            url="/house-ui",
            status_code=303
        )

    return templates.TemplateResponse(
        request=request,
        name="house_edit.html",
        context={
            "request": request,
            "house": house,
        },
    )


# ----------------------------------------------------------------------
# Lookup
# ----------------------------------------------------------------------


@router.post("/house/lookup")
def house_lookup(
    address: str = Form(""),
    city: str = Form(""),
    state: str = Form("FL"),
    zip_code: str = Form(""),
):
    """Verify an address and pull parcel details, without saving anything."""

    result = address_service.lookup_address({
        "street": address,
        "city": city,
        "state": state,
        "zip_code": zip_code,
    })

    return JSONResponse(content=result)


@router.post("/house/check-duplicate")
def house_check_duplicate(
    address: str = Form(""),
    city: str = Form(""),
    zip_code: str = Form(""),
    exclude_id: str = Form(""),
):
    """Tell the form whether this address is already on file."""

    db = SessionLocal()

    key = address_key(address, city, zip_code)

    excluded = _optional_int(exclude_id)

    duplicate = find_duplicate_house(db, key, exclude_id=excluded)

    db.close()

    if duplicate is None:
        return JSONResponse(content={"duplicate": False})

    return JSONResponse(content={
        "duplicate": True,
        "id": duplicate.id,
        "name": duplicate.name,
        "address": duplicate.address,
        "city": duplicate.city,
        "zip_code": duplicate.zip_code,
        "url": f"/house/{duplicate.id}",
    })


# ----------------------------------------------------------------------
# Add
# ----------------------------------------------------------------------


@router.post("/house-add")
def house_add_submit(
    request: Request,
    address: str = Form(""),
    city: str = Form(""),
    county: str = Form(""),
    state: str = Form(""),
    zip_code: str = Form(""),
    name: str = Form(""),
    parcel_id: str = Form(""),
    property_type: str = Form(""),
    bedrooms: str = Form(""),
    bathrooms: str = Form(""),
):
    cleaned_address = address.strip()
    cleaned_city = city.strip()
    cleaned_state = state.strip().upper()
    cleaned_zip = zip_code.strip()
    cleaned_name = name.strip() or cleaned_address or "Property"

    submitted = {
        "address": cleaned_address,
        "city": cleaned_city,
        "county": county.strip(),
        "state": cleaned_state,
        "zip_code": cleaned_zip,
        "name": name.strip(),
        "parcel_id": parcel_id.strip(),
        "property_type": property_type.strip(),
        "bedrooms": bedrooms.strip(),
        "bathrooms": bathrooms.strip(),
    }

    if not cleaned_address:
        return templates.TemplateResponse(
            request=request,
            name="house_add.html",
            context={
                "request": request,
                "error": "A street address is required.",
                "values": submitted,
            },
            status_code=400,
        )

    # Verify the address first, but never let a lookup failure block the save
    try:
        lookup_result = address_service.lookup_address({
            "street": cleaned_address,
            "city": cleaned_city,
            "state": cleaned_state,
            "zip_code": cleaned_zip,
        })
    except Exception as error:
        lookup_result = {
            "verification": {"verdict": "error", "message": str(error)},
            "parcel": {"status": "error", "message": str(error)},
            "success": False,
            "verified": False,
            "address_key": address_key(cleaned_address, cleaned_city, cleaned_zip),
        }

    parcel = lookup_result.get("parcel", {}) or {}
    verification = lookup_result.get("verification", {}) or {}

    # Refuse an exact duplicate rather than creating a second copy
    db = SessionLocal()

    duplicate = find_duplicate_house(
        db,
        lookup_result.get("address_key") or address_key(
            cleaned_address,
            cleaned_city,
            cleaned_zip,
        ),
        parcel_id=parcel_id,
    )

    if duplicate is not None:
        db.close()
        return templates.TemplateResponse(
            request=request,
            name="house_add.html",
            context={
                "request": request,
                "error": (
                    f"Already on file: {duplicate.name} "
                    f"({duplicate.address}, {duplicate.city} {duplicate.zip_code})."
                ),
                "duplicate_url": f"/house/{duplicate.id}",
                "values": submitted,
            },
            status_code=409,
        )

    house = House(
        name=cleaned_name,
        address=cleaned_address,
        city=cleaned_city or (parcel.get("parcel_city") or "City Unknown"),
        county=(
            county.strip()
            or verification.get("county")
            or parcel.get("county")
            or "County Unknown"
        ),
        state=cleaned_state or "FL",
        zip_code=cleaned_zip or (parcel.get("parcel_zip") or "00000"),
        parcel_id=parcel_id.strip() or (parcel.get("parcel_id") or ""),
        property_type=property_type.strip() or None,
        bedrooms=_optional_int(bedrooms),
        bathrooms=_optional_float(bathrooms),
    )

    # Fill blank property details from the county record
    if house.bedrooms is None and parcel.get("bedrooms") is not None:
        house.bedrooms = _optional_int(str(parcel.get("bedrooms")))

    if house.bathrooms is None and parcel.get("bathrooms") is not None:
        house.bathrooms = _optional_float(str(parcel.get("bathrooms")))

    db.add(house)

    db.commit()

    db.refresh(house)

    # B6: store the house folder name now that the id exists.
    # Migration 018 only backfilled houses that existed on 29 Nov;
    # every house created since had folder_name NULL while the export
    # still made a folder from the address, so the two drifted apart.
    if not (house.folder_name or "").strip():
        house.folder_name = "{}_{}".format(
            house.id,
            _safe_folder_name(house.address or house.name),
        )
        db.commit()
        db.refresh(house)

    house_data: Dict[str, Any] = {
        "id": house.id,
        "name": house.name,
        "parcel_id": house.parcel_id,
        "address": house.address,
        "city": house.city,
        "county": house.county,
        "state": house.state,
        "zip_code": house.zip_code,
        "property_type": house.property_type,
        "bedrooms": house.bedrooms,
        "bathrooms": house.bathrooms,
        "folder_name": house.folder_name,
    }

    house_id = house.id

    db.close()

    try:
        data_export_service.save_lookup_data(house_data, lookup_result)
        data_export_service.save_house_info(house_data)
    except Exception:
        # Export is a convenience; a failure must not lose the house
        pass

    return RedirectResponse(
        url=f"/house/{house_id}",
        status_code=303,
    )


# ----------------------------------------------------------------------
# Delete
# ----------------------------------------------------------------------


@router.post("/house/{house_id}/delete")
def house_delete_submit(
    house_id: int
):

    db = SessionLocal()

    house = db.query(
        House
    ).filter(
        House.id == house_id
    ).first()

    if house:

        db.delete(
            house
        )

        db.commit()

    db.close()

    return RedirectResponse(
        url="/house-ui",
        status_code=303,
    )


# ----------------------------------------------------------------------
# Edit
# ----------------------------------------------------------------------


@router.post("/house/{house_id}/edit")
def house_edit_submit(
    request: Request,
    house_id: int,
    name: str = Form(""),
    parcel_id: str = Form(""),
    address: str = Form(""),
    city: str = Form(""),
    county: str = Form(""),
    state: str = Form(""),
    zip_code: str = Form(""),
    property_type: str = Form(""),
    bedrooms: str = Form(""),
    bathrooms: str = Form(""),
):
    db = SessionLocal()

    house = db.query(
        House
    ).filter(
        House.id == house_id,
        House.archived == False
    ).first()

    if house is None:
        db.close()
        return RedirectResponse(url="/house-ui", status_code=303)

    house.name = name.strip() or house.name or "Property"
    house.parcel_id = parcel_id.strip() or house.parcel_id or ""
    house.address = address.strip() or house.address or "Address Unknown"
    house.city = city.strip() or house.city or "City Unknown"
    house.county = county.strip() or house.county or "County Unknown"
    house.state = (state.strip() or house.state or "FL").upper()
    house.zip_code = zip_code.strip() or house.zip_code or "00000"
    house.property_type = property_type.strip() or house.property_type
    house.bedrooms = _optional_int(bedrooms)
    house.bathrooms = _optional_float(bathrooms)

    db.commit()

    db.close()

    return RedirectResponse(
        url=f"/house/{house_id}",
        status_code=303,
    )
