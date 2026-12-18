"""FastAPI application for MapCitation Studio."""

from __future__ import annotations

import math
import random
import re
import unicodedata
from pathlib import Path
from typing import Any, List, Optional, Union

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from app.generator import (
    DEFAULT_CHUNK_SIZE,
    MAX_LAYERS,
    MAX_PINS,
    RingSpec,
    default_rings,
    generate_citation_zip,
    normalize_rings,
)

BASE_DIR = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = BASE_DIR / "templates"

app = FastAPI(
    title="MapCitation Studio",
    description=(
        "Generate up to 20,000 multi-circle Google My Maps citation pins "
        "with a single KML upload. Zero paid API keys."
    ),
    version="1.0.0",
)

templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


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


def _validate_request(payload: GenerateRequest) -> List[RingSpec]:
    business_name = (payload.business_name or "").strip()
    if not business_name:
        raise HTTPException(status_code=400, detail="Business name is required.")

    if payload.center_lat is None or payload.center_lng is None:
        raise HTTPException(
            status_code=400,
            detail="Center latitude and center longitude are required.",
        )
    if not math.isfinite(payload.center_lat) or not math.isfinite(payload.center_lng):
        raise HTTPException(
            status_code=400, detail="Center coordinates must be finite numbers."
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

    if payload.rings is not None and len(payload.rings) == 0:
        raise HTTPException(
            status_code=400, detail="At least one ring is required."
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
            raw_specs.append(
                RingSpec(
                    min_km=float(min_km),
                    max_km=float(max_km),
                    count=int(count),
                    name=(ring.name or "").strip(),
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
    layers = int(math.ceil(total / float(DEFAULT_CHUNK_SIZE)))
    if layers > MAX_LAYERS:
        raise HTTPException(
            status_code=400,
            detail=(
                "This configuration needs {0} layers, but Google My Maps "
                "allows at most {1}.".format(layers, MAX_LAYERS)
            ),
        )
    return specs


def _stream_bytes(data: bytes, chunk_size: int = 64 * 1024):
    for start in range(0, len(data), chunk_size):
        yield data[start : start + chunk_size]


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


@app.post("/api/generate")
async def generate(payload: GenerateRequest):
    specs = _validate_request(payload)
    total_pins = sum(ring.count for ring in specs)
    total_layers = int(math.ceil(total_pins / float(DEFAULT_CHUNK_SIZE)))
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
            center_lat=float(payload.center_lat),
            center_lng=float(payload.center_lng),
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
        "X-MapCitation-File": "MASTER_UPLOAD_THIS_FILE.kml",
    }
    return StreamingResponse(
        _stream_bytes(data),
        media_type="application/zip",
        headers=headers,
    )
