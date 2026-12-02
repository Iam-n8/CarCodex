from __future__ import annotations

import re
import requests
from typing import Any, Dict, List, Optional


SUFFIX_MAP = {
    "AVENUE": "AVE", "AV": "AVE", "AVE": "AVE",
    "STREET": "ST", "STR": "ST", "ST": "ST",
    "DRIVE": "DR", "DR": "DR",
    "ROAD": "RD", "RD": "RD",
    "LANE": "LN", "LN": "LN",
    "COURT": "CT", "CT": "CT",
    "PLACE": "PL", "PL": "PL",
    "BOULEVARD": "BLVD", "BLVD": "BLVD",
    "TERRACE": "TER", "TER": "TER",
    "CIRCLE": "CIR", "CIR": "CIR",
    "PARKWAY": "PKWY", "PKWY": "PKWY",
    "HIGHWAY": "HWY", "HWY": "HWY",
    "TRAIL": "TRL", "TRL": "TRL",
    "WAY": "WAY",
    "LOOP": "LOOP",
    "POINT": "PT", "PT": "PT",
    "ALLEY": "ALY", "ALY": "ALY",
}

DIRECTION_MAP = {
    "NORTH": "N", "N": "N",
    "SOUTH": "S", "S": "S",
    "EAST": "E", "E": "E",
    "WEST": "W", "W": "W",
    "NORTHEAST": "NE", "NE": "NE",
    "NORTHWEST": "NW", "NW": "NW",
    "SOUTHEAST": "SE", "SE": "SE",
    "SOUTHWEST": "SW", "SW": "SW",
}

UNIT_WORDS = {"APT", "UNIT", "STE", "SUITE", "#"}


def _tokens(value: str) -> List[str]:
    text = (value or "").upper()
    text = re.sub(r"[.,]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return [t for t in text.split(" ") if t]


def normalize_street(value: str) -> str:
    """Return a canonical street line: 4421 BARODA AVE"""

    tokens = _tokens(value)

    # Drop everything from a unit designator onwards
    for index, token in enumerate(tokens):
        if token in UNIT_WORDS:
            tokens = tokens[:index]
            break

    result: List[str] = []

    for token in tokens:
        if token in DIRECTION_MAP:
            result.append(DIRECTION_MAP[token])
        elif token in SUFFIX_MAP:
            result.append(SUFFIX_MAP[token])
        else:
            result.append(token)

    return " ".join(result).strip()


def address_key(street: str, city: str, zip_code: str) -> str:
    """Stable comparison key for duplicate detection."""

    street_part = normalize_street(street)
    city_part = " ".join(_tokens(city))
    zip_part = re.sub(r"[^0-9]", "", zip_code or "")

    return f"{street_part}|{city_part}|{zip_part[:5]}"


class AddressLookupService:
    """Service layer for address verification and parcel lookup."""

    SARASOTA_REST_URL = (
        "https://services3.arcgis.com/icrWMv7eBkctFu1f/arcgis/rest/services/"
        "ParcelHosted/FeatureServer/0/query"
    )

    CENSUS_ONELINE_URL = (
        "https://geocoding.geo.census.gov/geocoder/locations/onelineaddress"
    )

    CENSUS_COUNTY_URL = (
        "https://geocoding.geo.census.gov/geocoder/geographies/coordinates"
    )

    def normalize_address(self, payload: Dict[str, Any]) -> Dict[str, str]:
        street = str(payload.get("street", "")).strip()
        city = str(payload.get("city", "")).strip()
        state = str(payload.get("state", "")).strip().upper()
        zip_code = str(payload.get("zip_code", "")).strip()

        return {
            "street": street,
            "city": city,
            "state": state,
            "zip_code": zip_code,
            "country": "US",
        }

    def one_line_address(self, normalized: Dict[str, str]) -> str:
        parts = [
            normalized["street"],
            normalized["city"],
            normalized["state"],
            normalized["zip_code"],
        ]
        return ", ".join([p for p in parts if p])

    # ------------------------------------------------------------------
    # Census verification
    # ------------------------------------------------------------------

    def verify_with_census(
        self,
        normalized: Dict[str, str],
        timeout: int = 8,
    ) -> Dict[str, Any]:

        query = self.one_line_address(normalized)

        try:
            response = requests.get(
                self.CENSUS_ONELINE_URL,
                params={
                    "address": query,
                    "benchmark": "Public_AR_Current",
                    "format": "json",
                },
                timeout=timeout,
            )
            response.raise_for_status()
            payload = response.json()

        except requests.exceptions.RequestException as error:
            return {
                "verdict": "error",
                "query": query,
                "standardized": None,
                "latitude": None,
                "longitude": None,
                "county": None,
                "county_fips": None,
                "message": f"Census service unavailable: {error}",
            }

        matches = payload.get("result", {}).get("addressMatches", [])

        if not matches:
            return {
                "verdict": "unconfirmed",
                "query": query,
                "standardized": None,
                "latitude": None,
                "longitude": None,
                "county": None,
                "county_fips": None,
                "message": (
                    "Census has no address range for this street. "
                    "That does not mean the address is wrong."
                ),
            }

        match = matches[0]
        coordinates = match.get("coordinates", {}) or {}
        latitude = coordinates.get("y")
        longitude = coordinates.get("x")

        county = None
        county_fips = None

        if latitude is not None and longitude is not None:
            county_info = self.resolve_county(latitude, longitude, timeout=timeout)
            county = county_info.get("county")
            county_fips = county_info.get("county_fips")

        return {
            "verdict": "confirmed",
            "query": query,
            "standardized": match.get("matchedAddress"),
            "latitude": latitude,
            "longitude": longitude,
            "county": county,
            "county_fips": county_fips,
            "message": "Address confirmed by the US Census geocoder.",
        }

    def resolve_county(
        self,
        latitude: float,
        longitude: float,
        timeout: int = 8,
    ) -> Dict[str, Any]:

        try:
            response = requests.get(
                self.CENSUS_COUNTY_URL,
                params={
                    "x": longitude,
                    "y": latitude,
                    "benchmark": "Public_AR_Current",
                    "vintage": "Current_Current",
                    "layers": "Counties",
                    "format": "json",
                },
                timeout=timeout,
            )
            response.raise_for_status()
            payload = response.json()

        except requests.exceptions.RequestException:
            return {"county": None, "county_fips": None}

        counties = (
            payload.get("result", {})
            .get("geographies", {})
            .get("Counties", [])
        )

        if not counties:
            return {"county": None, "county_fips": None}

        name = counties[0].get("BASENAME")
        geoid = counties[0].get("GEOID")

        return {"county": name, "county_fips": geoid}

    # ------------------------------------------------------------------
    # Sarasota parcel lookup
    # ------------------------------------------------------------------

    def _parse_street_number(self, street: str) -> Dict[str, str]:
        """Split a street line into house number and street name."""

        tokens = _tokens(street)

        if not tokens:
            return {"number": "", "name": "", "direction": ""}

        number = tokens[0]
        rest = tokens[1:]

        # Drop a trailing unit designator such as F402 or 12B
        while rest and re.search(r"[0-9]", rest[-1]):
            rest = rest[:-1]

        direction = ""
        if rest and rest[0] in DIRECTION_MAP:
            direction = DIRECTION_MAP[rest[0]]
            rest = rest[1:]

        while rest and rest[-1] in SUFFIX_MAP:
            rest = rest[:-1]

        return {
            "number": number,
            "name": " ".join(rest),
            "direction": direction,
        }

    def lookup_parcel_details(
        self,
        normalized: Dict[str, str],
        timeout: int = 10,
    ) -> Dict[str, Any]:

        street = normalize_street(normalized["street"])
        parts = self._parse_street_number(street)

        empty = {
            "source": "sarasota-county-parcel",
            "parcel_id": None,
            "county": None,
            "owner": None,
            "land_use": None,
            "tax_assessed_value": None,
            "legal_description": None,
            "full_address": None,
            "municipality": None,
            "bedrooms": None,
            "bathrooms": None,
            "living_area": None,
            "year_built": None,
            "pool": None,
            "raw": {},
        }

        if not parts["number"] or not parts["name"]:
            return {
                **empty,
                "status": "not_found",
                "message": "Street address needs a house number and a street name.",
            }

        # LOCN holds the house number, LOCS the street name without suffix
        where = (
            f"LOCN = '{parts['number']}' "
            f"AND UPPER(LOCS) LIKE UPPER('%{parts['name']}%')"
        )

        fields = (
            "FULLADDRESS,ACCOUNT,NAME1,LOCN,LOCS,LOCT,LOCD,UNIT,"
            "LOCCITY,LOCZIP,MUNICIPALITY,BEDR,BATH,LIVING,YRBL,POOL,"
            "ASSD,JUST,LEGAL1,STCD"
        )

        try:
            response = requests.get(
                self.SARASOTA_REST_URL,
                params={
                    "where": where,
                    "outFields": fields,
                    "returnGeometry": "false",
                    "resultRecordCount": 25,
                    "f": "json",
                },
                timeout=timeout,
            )
            response.raise_for_status()
            payload = response.json()

        except requests.exceptions.RequestException as error:
            return {**empty, "status": "error", "message": f"Sarasota API error: {error}"}

        if payload.get("error"):
            message = payload["error"].get("message", "unknown error")
            return {**empty, "status": "error", "message": f"Sarasota API rejected the query: {message}"}

        features = payload.get("features", []) or []

        if not features:
            return {
                **empty,
                "status": "not_found",
                "message": (
                    f"No parcel at {parts['number']} {parts['name']} "
                    f"in the Sarasota parcel layer."
                ),
            }

        # Prefer the record that matches city and ZIP when several share a number
        chosen = features[0]
        wanted_city = " ".join(_tokens(normalized["city"]))
        wanted_zip = re.sub(r"[^0-9]", "", normalized["zip_code"] or "")[:5]

        for feature in features:
            attributes = feature.get("attributes", {}) or {}
            city = " ".join(_tokens(attributes.get("LOCCITY") or ""))
            zip_code = re.sub(r"[^0-9]", "", str(attributes.get("LOCZIP") or ""))[:5]

            if city and city == wanted_city and zip_code == wanted_zip:
                chosen = feature
                break

        attributes = chosen.get("attributes", {}) or {}

        parcel_city = " ".join(_tokens(attributes.get("LOCCITY") or ""))
        parcel_zip = re.sub(r"[^0-9]", "", str(attributes.get("LOCZIP") or ""))[:5]
        mismatch = bool(
            (wanted_city and parcel_city and parcel_city != wanted_city)
            or (wanted_zip and parcel_zip and parcel_zip != wanted_zip)
        )

        message = "Parcel details retrieved from Sarasota County."
        if mismatch:
            message = (
                f"County records place this address in "
                f"{parcel_city.title()} {parcel_zip}, not "
                f"{normalized['city'].title()} {normalized['zip_code']}."
            )

        return {
            "source": "sarasota-county-parcel",
            "parcel_id": attributes.get("ACCOUNT"),
            "county": "Sarasota",
            "owner": attributes.get("NAME1"),
            "land_use": attributes.get("STCD"),
            "tax_assessed_value": attributes.get("ASSD"),
            "legal_description": attributes.get("LEGAL1"),
            "full_address": attributes.get("FULLADDRESS"),
            "municipality": attributes.get("MUNICIPALITY"),
            "bedrooms": attributes.get("BEDR"),
            "bathrooms": attributes.get("BATH"),
            "living_area": attributes.get("LIVING"),
            "year_built": attributes.get("YRBL"),
            "pool": attributes.get("POOL"),
            "raw": attributes,
            "status": "found",
            "candidates": len(features),
            "mismatch": mismatch,
            "parcel_city": parcel_city,
            "parcel_zip": parcel_zip,
            "message": message,
        }

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------

    def lookup_address(
        self,
        payload: Dict[str, Any],
        verify_timeout: int = 8,
        parcel_timeout: int = 10,
    ) -> Dict[str, Any]:

        normalized = self.normalize_address(payload)

        verification = self.verify_with_census(
            normalized,
            timeout=verify_timeout,
        )

        parcel = self.lookup_parcel_details(
            normalized,
            timeout=parcel_timeout,
        )

        return {
            "address": normalized,
            "address_key": address_key(
                normalized["street"],
                normalized["city"],
                normalized["zip_code"],
            ),
            "verification": verification,
            "geocode": {
                "formatted_address": verification.get("standardized")
                or self.one_line_address(normalized),
                "latitude": verification.get("latitude"),
                "longitude": verification.get("longitude"),
                "county": verification.get("county"),
                "county_fips": verification.get("county_fips"),
                "state": normalized["state"],
                "zip_code": normalized["zip_code"],
            },
            "parcel": parcel,
            "provider": "sarasota-county-parcel",
            "success": parcel.get("status") == "found",
            "verified": verification.get("verdict") == "confirmed",
        }
