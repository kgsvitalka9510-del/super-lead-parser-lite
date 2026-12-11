"""Worldwide local business scraper using Nominatim + OpenStreetMap Overpass API."""

from __future__ import annotations

import httpx

from ..models import Lead, normalize_url

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
OVERPASS_MIRRORS = (
    "https://overpass-api.de/api/interpreter",
    "https://lz4.overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
)

HEADERS = {
    "User-Agent": "SuperLeadParser/1.0 (B2B research tool; contact@superleadparser.local)",
    "Accept-Language": "en-US,en;q=0.9",
}

NICHE_TAG_MAP: dict[str, list[tuple[str, str]]] = {
    "dentist": [("amenity", "dentist"), ("healthcare", "dentist")],
    "dental": [("amenity", "dentist"), ("healthcare", "dentist")],
    "clinic": [("amenity", "clinic"), ("amenity", "doctors"), ("healthcare", "clinic")],
    "doctor": [("amenity", "doctors"), ("amenity", "clinic")],
    "lawyer": [("office", "lawyer")],
    "attorney": [("office", "lawyer")],
    "legal": [("office", "lawyer"), ("office", "notary")],
    "restaurant": [("amenity", "restaurant")],
    "cafe": [("amenity", "cafe")],
    "coffee": [("amenity", "cafe")],
    "auto": [("shop", "car_repair"), ("amenity", "car_wash")],
    "car_repair": [("shop", "car_repair")],
    "mechanic": [("shop", "car_repair")],
    "beauty": [("shop", "beauty"), ("shop", "hairdresser")],
    "salon": [("shop", "hairdresser"), ("shop", "beauty")],
    "gym": [("leisure", "fitness_centre"), ("sport", "fitness")],
    "fitness": [("leisure", "fitness_centre")],
    "hotel": [("tourism", "hotel"), ("tourism", "guest_house")],
    "real_estate": [("office", "estate_agent")],
    "realtor": [("office", "estate_agent")],
    "plumbing": [("craft", "plumber")],
    "plumber": [("craft", "plumber")],
    "roofing": [("craft", "roofer")],
    "roofer": [("craft", "roofer")],
    "hvac": [("craft", "hvac")],
    "construction": [("office", "construction_company"), ("craft", "builder")],
    "marketing": [("office", "advertising_agency"), ("office", "company")],
    "agency": [("office", "advertising_agency"), ("office", "it")],
    "it": [("office", "it")],
    "pharmacy": [("amenity", "pharmacy")],
    "vet": [("amenity", "veterinary")],
}


def _geocode_location(location: str) -> tuple[float, float, float, float, str]:
    """Return (south, west, north, east, country) bounding box for any location worldwide."""
    with httpx.Client(headers=HEADERS, timeout=15.0) as client:
        resp = client.get(
            NOMINATIM_URL,
            params={"q": location, "format": "jsonv2", "limit": 1, "addressdetails": 1},
        )
        resp.raise_for_status()
        results = resp.json()
        if not results:
            raise ValueError(f"Location not found via Nominatim: {location}")
        item = results[0]
        bb = item["boundingbox"]  # [south, north, west, east]
        south, north, west, east = float(bb[0]), float(bb[1]), float(bb[2]), float(bb[3])
        # Clamp large bounding boxes around center so Overpass stays fast
        lat = float(item["lat"])
        lon = float(item["lon"])
        if (north - south) > 0.6 or (east - west) > 0.6:
            south, north = lat - 0.3, lat + 0.3
            west, east = lon - 0.3, lon + 0.3
        country = item.get("address", {}).get("country", "")
        return south, west, north, east, country


def _build_overpass_query(niche: str, bbox: tuple[float, float, float, float], limit: int) -> str:
    south, west, north, east = bbox
    bb = f"{south},{west},{north},{east}"
    key_norm = niche.strip().lower().replace(" ", "_")

    tag_filters: list[str] = []
    for k, v in NICHE_TAG_MAP.get(key_norm, []):
        tag_filters.append(f'nwr["{k}"="{v}"]({bb});')

    if not tag_filters:
        # Match partial niche keywords or generic name/tag regex
        matched = []
        for map_k, pairs in NICHE_TAG_MAP.items():
            if map_k in key_norm or key_norm in map_k:
                matched.extend(pairs)
        for k, v in matched:
            tag_filters.append(f'nwr["{k}"="{v}"]({bb});')

    if not tag_filters:
        safe_re = niche.strip().replace('"', "")
        tag_filters = [
            f'nwr["name"~"{safe_re}",i]({bb});',
            f'nwr["amenity"~"{safe_re}",i]({bb});',
            f'nwr["shop"~"{safe_re}",i]({bb});',
            f'nwr["office"~"{safe_re}",i]({bb});',
            f'nwr["craft"~"{safe_re}",i]({bb});',
        ]

    joined = "\n  ".join(tag_filters)
    fetch_cap = max(limit * 3, 100)
    return f"""[out:json][timeout:30];
(
  {joined}
);
out center {fetch_cap};"""


def scrape_osm_businesses(niche: str, location: str, limit: int = 50) -> list[Lead]:
    """Scrape local businesses worldwide from OpenStreetMap Overpass API."""
    south, west, north, east, country = _geocode_location(location)
    query = _build_overpass_query(niche, (south, west, north, east), limit)

    data = None
    last_err: Exception | None = None
    with httpx.Client(headers=HEADERS, timeout=35.0) as client:
        for mirror in OVERPASS_MIRRORS:
            try:
                resp = client.post(mirror, data={"data": query})
                if resp.status_code == 200 and resp.text.lstrip().startswith("{"):
                    data = resp.json()
                    break
                last_err = RuntimeError(f"{mirror} -> HTTP {resp.status_code}: {resp.text[:120]}")
            except Exception as exc:
                last_err = exc
                continue

    if data is None:
        raise RuntimeError(f"Overpass API unavailable: {last_err}")

    leads: list[Lead] = []
    seen_names: set[str] = set()

    for el in data.get("elements", []):
        tags = el.get("tags") or {}
        name = (tags.get("name") or tags.get("brand") or "").strip()
        if not name:
            continue
        norm_name = name.lower()
        if norm_name in seen_names:
            continue
        seen_names.add(norm_name)

        website = (
            tags.get("website")
            or tags.get("contact:website")
            or tags.get("url")
            or ""
        ).strip()
        if website:
            website = normalize_url(website)

        email = (tags.get("email") or tags.get("contact:email") or "").strip().lower()
        phone = (tags.get("phone") or tags.get("contact:phone") or "").strip()

        addr_parts = [
            tags.get("addr:housenumber", ""),
            tags.get("addr:street", ""),
            tags.get("addr:city", ""),
            tags.get("addr:state", ""),
            tags.get("addr:postcode", ""),
        ]
        addr = ", ".join(p for p in addr_parts if p).strip() or location

        category = (
            tags.get("amenity")
            or tags.get("shop")
            or tags.get("office")
            or tags.get("craft")
            or tags.get("healthcare")
            or niche
        )
        osm_type = el.get("type", "node")
        osm_id = el.get("id", "")
        source_url = f"https://www.openstreetmap.org/{osm_type}/{osm_id}" if osm_id else ""

        leads.append(
            Lead(
                company_name=name,
                category=str(category).replace("_", " ").title(),
                location=addr,
                country=tags.get("addr:country", "") or country,
                website=website,
                email=email,
                phone=phone,
                instagram=tags.get("contact:instagram", ""),
                facebook=tags.get("contact:facebook", ""),
                source="OpenStreetMap",
                source_url=source_url,
            )
        )
        if len(leads) >= limit:
            break

    return leads


def scrape_osm_city_bulk(
    city: str,
    state: str,
    country: str,
    lat: float,
    lon: float,
    limit: int = 350,
    radius_deg: float = 0.22,
) -> list[Lead]:
    """Harvest ALL high-value B2B categories in a city in ONE Overpass request (no Nominatim)."""
    south, north = lat - radius_deg, lat + radius_deg
    west, east = lon - radius_deg, lon + radius_deg
    bb = f"{south},{west},{north},{east}"

    query = f"""[out:json][timeout:35];
(
  nwr["amenity"~"^(dentist|clinic|doctors|pharmacy|veterinary|restaurant|cafe|hotel)$"]({bb});
  nwr["office"~"^(lawyer|estate_agent|advertising_agency|it|company|construction_company|accountant|insurance)$"]({bb});
  nwr["shop"~"^(car_repair|beauty|hairdresser|optician|jewelry|furniture|electronics)$"]({bb});
  nwr["craft"~"^(plumber|roofer|hvac|electrician|builder)$"]({bb});
  nwr["leisure"="fitness_centre"]({bb});
);
out center {max(limit * 2, 400)};"""

    data = None
    last_err: Exception | None = None
    with httpx.Client(headers=HEADERS, timeout=40.0) as client:
        for mirror in OVERPASS_MIRRORS:
            try:
                resp = client.post(mirror, data={"data": query})
                if resp.status_code == 200 and resp.text.lstrip().startswith("{"):
                    data = resp.json()
                    break
                last_err = RuntimeError(f"{mirror} -> HTTP {resp.status_code}: {resp.text[:100]}")
            except Exception as exc:
                last_err = exc
                continue

    if data is None:
        raise RuntimeError(f"Overpass bulk unavailable for {city}: {last_err}")

    leads: list[Lead] = []
    seen_names: set[str] = set()
    default_loc = f"{city}, {state}" if state else city

    for el in data.get("elements", []):
        tags = el.get("tags") or {}
        name = (tags.get("name") or tags.get("brand") or "").strip()
        if not name:
            continue
        norm_name = name.lower()
        if norm_name in seen_names:
            continue
        seen_names.add(norm_name)

        website = (
            tags.get("website")
            or tags.get("contact:website")
            or tags.get("url")
            or ""
        ).strip()
        if website:
            website = normalize_url(website)

        email = (tags.get("email") or tags.get("contact:email") or "").strip().lower()
        phone = (tags.get("phone") or tags.get("contact:phone") or "").strip()

        addr_parts = [
            tags.get("addr:housenumber", ""),
            tags.get("addr:street", ""),
            tags.get("addr:city", "") or city,
            tags.get("addr:state", "") or state,
            tags.get("addr:postcode", ""),
        ]
        addr = ", ".join(p for p in addr_parts if p).strip() or default_loc

        category = (
            tags.get("office")
            or tags.get("amenity")
            or tags.get("shop")
            or tags.get("craft")
            or tags.get("leisure")
            or "Business"
        )
        osm_type = el.get("type", "node")
        osm_id = el.get("id", "")
        source_url = f"https://www.openstreetmap.org/{osm_type}/{osm_id}" if osm_id else ""

        leads.append(
            Lead(
                company_name=name,
                category=str(category).replace("_", " ").title(),
                location=addr,
                country=country,
                website=website,
                email=email,
                phone=phone,
                instagram=tags.get("contact:instagram", ""),
                facebook=tags.get("contact:facebook", ""),
                source="OpenStreetMap Bulk",
                source_url=source_url,
            )
        )
        if len(leads) >= limit:
            break

    return leads
