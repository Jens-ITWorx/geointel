"""Explicit address lookup. Search text is never persisted in the workbench."""

import json
from http.client import HTTPException as ProtocolError, HTTPSConnection
from urllib.parse import urlencode

from fastapi import HTTPException

from app.schemas.area import LocationMatch

HOST = "geo.api.vlaanderen.be"


def search_locations(query: str, region: str = "flanders_brussels") -> list[LocationMatch]:
    if len(query.strip()) < 2:
        raise HTTPException(422, "Vul minstens twee tekens in.")
    wallonia = region == "wallonia"
    if wallonia:
        params = urlencode({"address": query.strip(), "bbox": "true", "crs": "EPSG:4326", "scopes": "WAL"})
        path = f"/geocodeWS/searchAll?{params}"
    else:
        params = urlencode({"q": query.strip(), "c": 6})
        path = f"/geolocation/v4/Location?{params}"
    connection = HTTPSConnection("geoservices.wallonie.be" if wallonia else HOST, timeout=6)
    try:
        connection.request("GET", path, headers={"Accept": "application/json"})
        response = connection.getresponse()
        if response.status != 200:
            raise ValueError
        body = response.read(262145)
        if len(body) > 262144:
            raise ValueError
        payload = json.loads(body)
        if not isinstance(payload, dict) or not isinstance(payload.get("candidates" if wallonia else "LocationResult"), list):
            raise ValueError
    except (ProtocolError, OSError, ValueError):
        raise HTTPException(502, "De adresdienst is tijdelijk niet beschikbaar.") from None

    finally:
        connection.close()

    if wallonia:
        return walloon_matches(payload["candidates"])
    hits = []
    for item in payload["LocationResult"][:6]:
        if not isinstance(item, dict) or not isinstance(item.get("Location"), dict):
            continue
        point = item["Location"]
        label = item.get("FormattedAddress")
        try:
            lon, lat = float(point["Lon_WGS84"]), float(point["Lat_WGS84"])
        except (KeyError, ValueError, TypeError, OverflowError):
            continue
        if not isinstance(label, str) or not label.strip() or not (2 <= lon <= 7 and 49 <= lat <= 52):
            continue
        zoom = 18 if item.get("Housenumber") else 16 if item.get("Thoroughfarename") else 12
        hits.append(LocationMatch(label=label, center=(lon, lat), zoom=zoom))
    return hits


def walloon_matches(candidates: list) -> list[LocationMatch]:
    """ICAR bounding boxes describe a navigation extent, never an analysis geometry."""
    hits = []
    for candidate in candidates:
        tag = candidate.get("geotag") if isinstance(candidate, dict) else None
        if not isinstance(tag, dict) or not isinstance(tag.get("bbox"), list):
            continue
        label = tag.get("name")
        try:
            west, south, east, north = map(float, tag["bbox"])
        except (TypeError, ValueError, OverflowError):
            continue
        if not (2 <= west <= east <= 7 and 49 <= south <= north <= 52):
            continue
        if not isinstance(label, str) or not label.strip():
            continue
        zoom = 18 if tag.get("level") == 4 else 16 if tag.get("level") == 3 else 12
        hits.append(LocationMatch(label=label, center=((west + east) / 2, (south + north) / 2), zoom=zoom))
        if len(hits) == 6:
            break
    return hits
