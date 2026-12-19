"""FastAPI application for MapCitation Studio."""

from __future__ import annotations

import html
import math
import random
import re
import unicodedata
from pathlib import Path
from typing import Any, List, Optional, Sequence, Tuple, Union
from urllib.parse import parse_qs, urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from app.generator import (
    DEFAULT_CHUNK_SIZE,
    MAX_LAYERS,
    MAX_PINS,
    RingSpec,
    allocate_keyword_counts,
    build_citation_points,
    default_rings,
    generate_citation_zip,
    layers_needed,
    normalize_rings,
    parse_keywords,
)

BASE_DIR = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = BASE_DIR / "templates"
STATIC_DIR = BASE_DIR / "static"

APP_VERSION = "1.3.0"
MAX_RINGS = 20
MAX_RING_NAME_LENGTH = 80
MAX_KEYWORDS = 30
MAX_KEYWORDS_TEXT_LENGTH = 2000
PREVIEW_SAMPLE_LIMIT = 300
FIELD_LIMITS = (
    ("business_name", "Business name", 120),
    ("address", "Address", 240),
    ("phone", "Phone", 60),
    ("website", "Website", 500),
    ("gmb_url", "GMB / CID URL", 500),
    ("map_url", "Google My Maps URL", 500),
    ("description", "Description", 10000),
)

_COORD_PAIR_RE = re.compile(
    r"^\s*([+-]?\d{1,3}(?:\.\d+)?)\s*[,;]\s*([+-]?\d{1,3}(?:\.\d+)?)\s*$"
)
_AT_COORD_RE = re.compile(
    r"@([+-]?\d{1,3}(?:\.\d+)?),\s*([+-]?\d{1,3}(?:\.\d+)?)"
)
_DATA_COORD_RE = re.compile(
    r"!3d([+-]?\d{1,3}(?:\.\d+)?)!4d([+-]?\d{1,3}(?:\.\d+)?)", re.I
)
_MY_MAPS_URL_RE = re.compile(
    r"(?:https?://)?(?:www\.|maps\.)?google\.[a-z.]+/maps/d(?:[/?#]|$)", re.I
)
_ANY_COORD_RE = re.compile(
    r"([+-]?\d{1,3}(?:\.\d+)?)\s*[,;]\s*([+-]?\d{1,3}(?:\.\d+)?)"
)

app = FastAPI(
    title="MapCitation Studio",
    description=(
        "Generate up to 20,000 multi-circle Google My Maps citation pins "
        "with a single KML upload. Zero paid API keys."
    ),
    version=APP_VERSION,
)

templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


class RingInput(BaseModel):
    """A ring supplied by the dashboard.

    Both the canonical ``min_km``/``max_km``/``count`` names and the friendly
    ``inner_km``/``outer_km``/``pins`` aliases are accepted.
    """

    min_km: Optional[float] = None
    max_km: Optional[float] = None
    count: Optional[int] = None
    inner_km: Optional[float] = None
    outer_km: Optional[float] = None
    pins: Optional[int] = None
    name: Optional[str] = None


class GenerateRequest(BaseModel):
    business_name: Optional[str] = ""
    address: Optional[str] = ""
    phone: Optional[str] = ""
    website: Optional[str] = ""
    gmb_url: Optional[str] = ""
    map_url: Optional[str] = None
    keywords: Union[str, List[str], None] = ""
    description: Optional[str] = ""
    center_lat: Optional[float] = None
    center_lng: Optional[float] = None
    rings: Optional[List[RingInput]] = None
    seed: Optional[int] = None


def sanitize_filename(value: Any, fallback: str = "mapcitation_studio") -> str:
    """Return a safe ASCII download filename stem.

    Prevents path traversal and header injection by allowing only letters,
    numbers, dots, underscores and hyphens.
    """

    text = unicodedata.normalize("NFKD", str(value or ""))
    ascii_text = text.encode("ascii", "ignore").decode("ascii")
    ascii_text = re.sub(r"[^A-Za-z0-9._-]+", "_", ascii_text)
    ascii_text = re.sub(r"[._-]{2,}", "_", ascii_text)
    ascii_text = ascii_text.strip("._-")[:80].strip("._-")
    if not ascii_text or ascii_text in {".", ".."}:
        return fallback
    return ascii_text


def is_google_my_maps_url(value: Any) -> bool:
    """Return True when ``value`` points to a Google My Maps map."""

    return bool(_MY_MAPS_URL_RE.search(str(value or "").strip()))


def _valid_coordinates(
    lat_value: Any, lng_value: Any
) -> Optional[Tuple[float, float]]:
    try:
        lat = float(lat_value)
        lng = float(lng_value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(lat) or not math.isfinite(lng):
        return None
    if not -90.0 <= lat <= 90.0 or not -180.0 <= lng <= 180.0:
        return None
    return (round(lat, 6), round(lng, 6))


def parse_coordinates(value: Any) -> Optional[Tuple[float, float]]:
    """Parse coordinates from a Google My Maps/Maps URL or a ``lat, lng`` value.

    Google My Maps links use ``ll=latitude,longitude`` for the map center.
    That parameter is checked first, so a ``mid`` map ID or other query value
    can never be mistaken for coordinates. Other supported inputs are
    ``center=``/``q=``/``query=`` parameters, Google place ``!3d/!4d`` data,
    ``@latitude,longitude`` viewport links, and explicit coordinate pairs.
    """

    text = html.unescape(str(value or "")).strip()
    if not text:
        return None

    direct = _COORD_PAIR_RE.match(text)
    if direct:
        coords = _valid_coordinates(direct.group(1), direct.group(2))
        if coords:
            return coords

    my_maps = is_google_my_maps_url(text)
    parsed_url = None
    if "://" in text:
        candidate = text
    elif "?" in text or re.match(r"^(?:www\.|maps\.)?google\.", text, re.I):
        candidate = "https://" + text
    else:
        candidate = None
    if candidate:
        try:
            parsed_url = urlsplit(candidate)
        except ValueError:
            parsed_url = None
        if parsed_url is not None and parsed_url.query:
            query: dict = {}
            for key, values in parse_qs(
                parsed_url.query, keep_blank_values=True
            ).items():
                query.setdefault(key.lower(), []).extend(values)
            # Google My Maps stores its map center in ll=lat,lng. Restrict
            # My Maps links to ll so a map ID or unrelated query value is
            # never interpreted as coordinates.
            param_keys = ("ll",) if my_maps else ("ll", "center", "q", "query")
            for key in param_keys:
                for raw_value in query.get(key, []):
                    param = re.sub(
                        r"^loc:", "", str(raw_value).strip(), flags=re.I
                    )
                    match = _COORD_PAIR_RE.match(param)
                    if match:
                        coords = _valid_coordinates(
                            match.group(1), match.group(2)
                        )
                        if coords:
                            return coords

    if my_maps:
        return None

    match = _DATA_COORD_RE.search(text)
    if match:
        coords = _valid_coordinates(match.group(1), match.group(2))
        if coords:
            return coords

    match = _AT_COORD_RE.search(text)
    if match:
        coords = _valid_coordinates(match.group(1), match.group(2))
        if coords:
            return coords

    # Allow human text such as "Indianapolis: 39.769659, -86.15861", but do
    # not scan arbitrary numbers out of any URL.
    if "://" not in text:
        match = _ANY_COORD_RE.search(text)
        if match:
            coords = _valid_coordinates(match.group(1), match.group(2))
            if coords:
                return coords
    return None


def _resolve_center(payload: GenerateRequest) -> Tuple[float, float, str]:
    """Resolve one authoritative center from URL and/or explicit coordinates.

    A Google My Maps URL containing ``ll=latitude,longitude`` wins over stale
    or default coordinate fields. If a My Maps URL has no usable coordinates,
    explicitly entered latitude/longitude is used when available; otherwise
    the request is rejected with a clear message.
    """

    explicit: Optional[Tuple[float, float]] = None
    lat_supplied = payload.center_lat is not None
    lng_supplied = payload.center_lng is not None
    if lat_supplied or lng_supplied:
        if not (lat_supplied and lng_supplied):
            raise HTTPException(
                status_code=400,
                detail="Both center latitude and center longitude are required.",
            )
        if not math.isfinite(payload.center_lat) or not math.isfinite(
            payload.center_lng
        ):
            raise HTTPException(
                status_code=400,
                detail="Center coordinates must be finite numbers.",
            )
        if not -90.0 <= payload.center_lat <= 90.0:
            raise HTTPException(
                status_code=400,
                detail="Center latitude must be between -90 and 90.",
            )
        if not -180.0 <= payload.center_lng <= 180.0:
            raise HTTPException(
                status_code=400,
                detail="Center longitude must be between -180 and 180.",
            )
        explicit = (round(float(payload.center_lat), 6), round(float(payload.center_lng), 6))

    map_reference = (payload.map_url or "").strip()
    gmb_reference = (payload.gmb_url or "").strip()
    if not map_reference and is_google_my_maps_url(gmb_reference):
        map_reference = gmb_reference

    if map_reference:
        url_center = parse_coordinates(map_reference)
        if url_center is not None:
            return (url_center[0], url_center[1], "map_url")
        if explicit is not None:
            return (explicit[0], explicit[1], "coordinates")
        if is_google_my_maps_url(map_reference):
            raise HTTPException(
                status_code=400,
                detail=(
                    "The Google My Maps URL has no usable ll=latitude,longitude "
                    "center. Paste a link that includes ll=latitude,longitude "
                    "or enter center latitude and center longitude explicitly."
                ),
            )
        raise HTTPException(
            status_code=400,
            detail=(
                "Could not read usable coordinates from the map URL. Provide a "
                "Google My Maps link containing ll=latitude,longitude or enter "
                "center latitude and center longitude explicitly."
            ),
        )
    if explicit is not None:
        return (explicit[0], explicit[1], "coordinates")
    raise HTTPException(
        status_code=400,
        detail=(
            "Center latitude and center longitude are required. Paste a Google "
            "My Maps URL containing ll=latitude,longitude or enter coordinates "
            "explicitly."
        ),
    )


def _validate_request(payload: GenerateRequest) -> List[RingSpec]:
    business_name = (payload.business_name or "").strip()
    if not business_name:
        raise HTTPException(status_code=400, detail="Business name is required.")

    for field_name, label, max_length in FIELD_LIMITS:
        value = getattr(payload, field_name)
        if value is not None and len(value) > max_length:
            raise HTTPException(
                status_code=400,
                detail="{0} must be {1:,} characters or fewer.".format(
                    label, max_length
                ),
            )

    keywords_value = payload.keywords
    if isinstance(keywords_value, str):
        if len(keywords_value) > MAX_KEYWORDS_TEXT_LENGTH:
            raise HTTPException(
                status_code=400,
                detail="Keywords must be {0:,} characters or fewer.".format(
                    MAX_KEYWORDS_TEXT_LENGTH
                ),
            )
        parsed_keywords = parse_keywords(keywords_value)
    elif isinstance(keywords_value, list):
        if len(keywords_value) > MAX_KEYWORDS:
            raise HTTPException(
                status_code=400,
                detail="Provide at most {0} keywords.".format(MAX_KEYWORDS),
            )
        parsed_keywords = parse_keywords(keywords_value)
    else:
        parsed_keywords = []
    if len(parsed_keywords) > MAX_KEYWORDS:
        raise HTTPException(
            status_code=400,
            detail="Provide at most {0} keywords.".format(MAX_KEYWORDS),
        )

    if payload.rings is not None and len(payload.rings) == 0:
        raise HTTPException(
            status_code=400, detail="At least one ring is required."
        )
    if payload.rings is not None and len(payload.rings) > MAX_RINGS:
        raise HTTPException(
            status_code=400,
            detail="At most {0} rings are allowed.".format(MAX_RINGS),
        )

    raw_specs: List[RingSpec] = []
    if payload.rings is None:
        raw_specs = default_rings()
    else:
        for index, ring in enumerate(payload.rings, 1):
            min_km = ring.min_km if ring.min_km is not None else ring.inner_km
            max_km = ring.max_km if ring.max_km is not None else ring.outer_km
            count = ring.count if ring.count is not None else ring.pins
            if min_km is None or max_km is None or count is None:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        "Ring {0} requires inner/min km, outer/max km and a "
                        "pin count.".format(index)
                    ),
                )
            if not math.isfinite(min_km) or not math.isfinite(max_km):
                raise HTTPException(
                    status_code=400,
                    detail="Ring {0} radii must be finite numbers.".format(index),
                )
            if min_km < 0:
                raise HTTPException(
                    status_code=400,
                    detail="Ring {0}: inner radius cannot be negative.".format(index),
                )
            if max_km <= min_km:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        "Ring {0}: inner radius ({1:g} km) must be less than "
                        "outer radius ({2:g} km).".format(index, min_km, max_km)
                    ),
                )
            if count < 0:
                raise HTTPException(
                    status_code=400,
                    detail="Ring {0}: pin count cannot be negative.".format(index),
                )
            ring_name = (ring.name or "").strip()
            if len(ring_name) > MAX_RING_NAME_LENGTH:
                raise HTTPException(
                    status_code=400,
                    detail="Ring {0}: name must be {1} characters or fewer.".format(
                        index, MAX_RING_NAME_LENGTH
                    ),
                )
            raw_specs.append(
                RingSpec(
                    min_km=float(min_km),
                    max_km=float(max_km),
                    count=int(count),
                    name=ring_name,
                )
            )

    try:
        specs = normalize_rings(raw_specs)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    total = sum(ring.count for ring in specs)
    if total < 1 or total > MAX_PINS:
        raise HTTPException(
            status_code=400,
            detail="Total pins must be between 1 and {0:,}. Received {1:,}.".format(
                MAX_PINS, total
            ),
        )
    layers = layers_needed(specs)
    if layers > MAX_LAYERS:
        raise HTTPException(
            status_code=400,
            detail=(
                "This configuration needs {0} layers, but Google My Maps "
                "allows at most {1}. Each non-empty ring needs at least one "
                "layer of at most {2:,} pins.".format(
                    layers, MAX_LAYERS, DEFAULT_CHUNK_SIZE
                )
            ),
        )
    return specs


def _stream_bytes(data: bytes, chunk_size: int = 64 * 1024):
    for start in range(0, len(data), chunk_size):
        yield data[start : start + chunk_size]


def _sample_points(
    points: Sequence[Any], limit: int = PREVIEW_SAMPLE_LIMIT
) -> List[Any]:
    """Return up to ``limit`` evenly spaced points across the generated list."""

    total = len(points)
    if limit < 1 or total == 0:
        return []
    if total <= limit:
        return list(points)
    step = total / float(limit)
    return [points[int(index * step)] for index in range(limit)]


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Permissions-Policy"] = "geolocation=(), camera=(), microphone=()"
    return response


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    messages = []
    for error in exc.errors():
        location = ".".join(
            str(part) for part in error.get("loc", ()) if part not in ("body",)
        )
        message = str(error.get("msg", "Invalid value"))
        messages.append("{0}: {1}".format(location, message) if location else message)
    detail = "Invalid request. " + "; ".join(messages) if messages else "Invalid request."
    return JSONResponse(status_code=400, content={"detail": detail})


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "app_name": "MapCitation Studio",
            "max_pins": MAX_PINS,
            "max_layers": MAX_LAYERS,
            "chunk_size": DEFAULT_CHUNK_SIZE,
        },
    )


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "service": "mapcitation-studio",
        "version": app.version,
        "max_pins": MAX_PINS,
        "max_layers": MAX_LAYERS,
        "chunk_size": DEFAULT_CHUNK_SIZE,
    }


@app.post("/api/preview")
def preview(payload: GenerateRequest):
    """Validate a configuration and return summary data plus sample pins.

    Runs in FastAPI's threadpool (sync route) because generating 20,000
    points is CPU work. The compact description placeholder keeps preview
    memory small; coordinates, rings and keyword choices come from the same
    engine used for the ZIP export.
    """

    specs = _validate_request(payload)
    center_lat, center_lng, center_source = _resolve_center(payload)
    total_pins = sum(ring.count for ring in specs)
    total_layers = layers_needed(specs)
    business_name = (payload.business_name or "").strip()
    fallback_keyword = business_name or "Local Business"
    keyword_list = parse_keywords(payload.keywords or "")
    if not keyword_list:
        keyword_list = [fallback_keyword]
    keyword_counts = [
        {"keyword": keyword, "count": count}
        for keyword, count in allocate_keyword_counts(keyword_list, total_pins)
        if count > 0
    ]

    rng = random.Random(payload.seed) if payload.seed is not None else None
    points = build_citation_points(
        center_lat=center_lat,
        center_lng=center_lng,
        rings=specs,
        keywords=payload.keywords or "",
        description="{keyword}",
        business_name=business_name,
        address=(payload.address or "").strip(),
        phone=(payload.phone or "").strip(),
        website=(payload.website or "").strip(),
        gmb_url=(payload.gmb_url or "").strip(),
        rng=rng,
    )
    sample = _sample_points(points)

    return {
        "total_pins": total_pins,
        "total_layers": total_layers,
        "chunk_size": DEFAULT_CHUNK_SIZE,
        "sample_limit": PREVIEW_SAMPLE_LIMIT,
        "sample_count": len(sample),
        "center": {
            "lat": center_lat,
            "lng": center_lng,
        },
        "center_source": center_source,
        "keywords": keyword_counts,
        "rings": [
            {
                "index": index,
                "name": ring.label(index),
                "min_km": ring.min_km,
                "max_km": ring.max_km,
                "count": ring.count,
            }
            for index, ring in enumerate(specs, 1)
        ],
        "sample": [
            {
                "lat": round(point.lat, 7),
                "lng": round(point.lng, 7),
                "ring": point.ring_index,
                "ring_name": point.ring_name,
                "keyword": point.keyword,
                "index": point.index,
            }
            for point in sample
        ],
    }


@app.post("/api/generate")
def generate(payload: GenerateRequest):
    """Generate and stream the ZIP from a worker thread (CPU-bound work)."""

    specs = _validate_request(payload)
    center_lat, center_lng, center_source = _resolve_center(payload)
    total_pins = sum(ring.count for ring in specs)
    total_layers = layers_needed(specs)
    business_name = (payload.business_name or "").strip()
    seed = payload.seed
    rng = random.Random(seed) if seed is not None else None

    try:
        archive = generate_citation_zip(
            business_name=business_name,
            address=(payload.address or "").strip(),
            phone=(payload.phone or "").strip(),
            website=(payload.website or "").strip(),
            gmb_url=(payload.gmb_url or "").strip(),
            keywords=payload.keywords or "",
            description=payload.description or "",
            center_lat=center_lat,
            center_lng=center_lng,
            rings=specs,
            rng=rng,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    data = archive.getvalue()
    stem = sanitize_filename(business_name)
    download_name = "MapCitation_Studio_{0}.zip".format(stem)
    headers = {
        "Content-Disposition": 'attachment; filename="{0}"'.format(download_name),
        "Content-Length": str(len(data)),
        "Cache-Control": "no-store",
        "X-Total-Pins": str(total_pins),
        "X-Total-Layers": str(total_layers),
        "X-Center-Lat": "{0:.6f}".format(center_lat),
        "X-Center-Lng": "{0:.6f}".format(center_lng),
        "X-Center-Source": center_source,
        "X-MapCitation-File": "MASTER_UPLOAD_THIS_FILE.kml",
    }
    return StreamingResponse(
        _stream_bytes(data),
        media_type="application/zip",
        headers=headers,
    )
