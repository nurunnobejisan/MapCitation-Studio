"""Core citation generation for MapCitation Studio.

The module is intentionally dependency-free (Python standard library only) so
the application can run on any free hosting tier without paid APIs.

Key concepts
------------
* Annulus sampling: radius is sampled as ``sqrt(uniform(min^2, max^2))`` so
  points are spread uniformly over the *area* of each concentric ring instead
  of clustering near the centre.
* Longitude cosine correction: the spherical destination formula below uses
  ``cos(center_latitude)`` when resolving the east/west component, so a degree
  of longitude covers the correct distance at the selected latitude.
* Google My Maps limits: a map may contain at most 10 layers and 20,000 pins.
  Generated pins are split into folders of at most 2,000 pins, giving at most
  10 layers for the 20,000-pin ceiling.
* Balanced keyword assignment: keywords are allocated as evenly as possible
  across the pins (counts differ by at most one), then shuffled, so coverage
  does not depend on random chance.
"""

from __future__ import annotations

import csv
import io
import math
import random
import re
import zipfile
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union
from xml.etree import ElementTree as ET

EARTH_RADIUS_KM = 6371.0088
DEFAULT_CHUNK_SIZE = 2000
MAX_PINS = 20_000
MAX_LAYERS = 10
DEFAULT_TOTAL_PINS = 15_000
MAX_RING_RADIUS_KM = 20_000.0
KML_NAMESPACE = "http://www.opengis.net/kml/2.2"
# Google My Maps accepts unzipped KML/KMZ files up to 5 MB.
KML_MAX_BYTES = 5 * 1024 * 1024
KML_SAFETY_BYTES = 64 * 1024
KML_NAME_KEYWORD_LIMIT = 48

# Four-ring default: 0-1.5, 1.5-4, 4-8, 8-15 km (15,000 pins by default).
DEFAULT_RING_RADII_KM: Tuple[Tuple[float, float], ...] = (
    (0.0, 1.5),
    (1.5, 4.0),
    (4.0, 8.0),
    (8.0, 15.0),
)

# Five-ring preset used by the 20,000-pin dashboard button.
FIVE_RING_RADII_KM: Tuple[Tuple[float, float], ...] = (
    (0.0, 1.5),
    (1.5, 4.0),
    (4.0, 8.0),
    (8.0, 12.0),
    (12.0, 18.0),
)

# Paddle icon + KML colour (aabbggrr) per layer. Ten distinct options keep the
# KML within Google My Maps' 10-layer ceiling.
LAYER_STYLES: Tuple[Tuple[str, str], ...] = (
    ("red-circle.png", "ff0000ff"),
    ("orange-circle.png", "ff0080ff"),
    ("ylw-circle.png", "ff00ffff"),
    ("grn-circle.png", "ff00ff00"),
    ("ltblu-circle.png", "ffe6d8ad"),
    ("blu-circle.png", "ffff0000"),
    ("purple-circle.png", "ff800080"),
    ("pink-circle.png", "ffb469ff"),
    ("wht-circle.png", "ffffffff"),
    ("red-square.png", "ff2020c0"),
)

CSV_COLUMNS: Tuple[str, ...] = (
    "name",
    "description",
    "latitude",
    "longitude",
    "address",
    "phone",
    "website",
    "gmb_url",
    "keyword",
    "ring",
    "ring_inner_km",
    "ring_outer_km",
    "layer",
    "center_lat",
    "center_lng",
)

_PLACEHOLDER_RE = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")


@dataclass(frozen=True)
class RingSpec:
    """A single concentric ring."""

    min_km: float
    max_km: float
    count: int
    name: str = ""

    def label(self, index: int) -> str:
        """Human-readable ring name used in KML folders and CSV files."""

        if self.name.strip():
            return self.name.strip()
        return "Ring {0} ({1:g}-{2:g} km)".format(index, self.min_km, self.max_km)


@dataclass(frozen=True)
class CitationPoint:
    """One generated citation pin."""

    lat: float
    lng: float
    keyword: str
    description: str
    ring_index: int
    ring_name: str
    ring_min_km: float
    ring_max_km: float
    index: int


def _as_float(value: Any, label: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("{0} must be a number.".format(label)) from exc
    if not math.isfinite(number):
        raise ValueError("{0} must be a finite number.".format(label))
    return number


def _as_int(value: Any, label: str) -> int:
    if isinstance(value, bool):
        raise ValueError("{0} must be a whole number.".format(label))
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("{0} must be a whole number.".format(label)) from exc
    if isinstance(value, float) and not value.is_integer():
        raise ValueError("{0} must be a whole number.".format(label))
    if isinstance(value, str) and str(number) != value.strip().lstrip("+"):
        raise ValueError("{0} must be a whole number.".format(label))
    return number


def _coerce_ring(value: Union[RingSpec, Mapping[str, Any]], index: int) -> RingSpec:
    if isinstance(value, RingSpec):
        return value
    if not isinstance(value, Mapping):
        raise ValueError(
            "Ring {0} must be an object with min_km, max_km and count.".format(index)
        )

    min_value = value.get("min_km", value.get("inner_km", value.get("min")))
    max_value = value.get("max_km", value.get("outer_km", value.get("max")))
    count_value = value.get("count", value.get("pins"))
    if min_value is None or max_value is None or count_value is None:
        raise ValueError(
            "Ring {0} requires min_km, max_km and count.".format(index)
        )
    name_value = value.get("name", "")
    return RingSpec(
        min_km=_as_float(min_value, "Ring {0} inner radius".format(index)),
        max_km=_as_float(max_value, "Ring {0} outer radius".format(index)),
        count=_as_int(count_value, "Ring {0} pin count".format(index)),
        name=str(name_value or ""),
    )


def default_rings(
    total_pins: int = DEFAULT_TOTAL_PINS,
    ring_count: int = len(DEFAULT_RING_RADII_KM),
) -> List[RingSpec]:
    """Return an evenly split default ring configuration."""

    if ring_count < 1:
        raise ValueError("At least one ring is required.")
    if total_pins < 1 or total_pins > MAX_PINS:
        raise ValueError(
            "Total pins must be between 1 and {0:,}.".format(MAX_PINS)
        )

    if ring_count == 4:
        radii = DEFAULT_RING_RADII_KM
    elif ring_count == 5:
        radii = FIVE_RING_RADII_KM
    else:
        radii_list = list(DEFAULT_RING_RADII_KM)
        while len(radii_list) < ring_count:
            previous = radii_list[-1][1]
            radii_list.append((previous, previous + 5.0))
        radii = tuple(radii_list[:ring_count])

    base, remainder = divmod(total_pins, ring_count)
    return [
        RingSpec(
            min_km=float(radii[i][0]),
            max_km=float(radii[i][1]),
            count=base + (1 if i < remainder else 0),
        )
        for i in range(ring_count)
    ]


def layers_needed(
    rings: Sequence[RingSpec], chunk_size: int = DEFAULT_CHUNK_SIZE
) -> int:
    """Return the number of KML layers needed for a normalized ring list.

    Every non-empty ring gets its own layer(s) so a layer never mixes pins
    from different distance rings. Rings larger than ``chunk_size`` are split
    into additional layers of at most ``chunk_size`` pins each.
    """

    if chunk_size < 1:
        raise ValueError("Layer chunk size must be at least 1.")
    return sum(
        int(math.ceil(ring.count / float(chunk_size)))
        for ring in rings
        if ring.count > 0
    )


def normalize_rings(
    rings: Optional[Sequence[Union[RingSpec, Mapping[str, Any]]]] = None,
) -> List[RingSpec]:
    """Validate and normalise a ring configuration.

    Raises ``ValueError`` with a user-facing message for invalid input.
    """

    if rings is None:
        specs = default_rings()
    else:
        if isinstance(rings, (str, bytes)):
            raise ValueError("Rings must be a list of ring objects.")
        specs = [_coerce_ring(value, i) for i, value in enumerate(rings, 1)]

    if not specs:
        raise ValueError("At least one ring is required.")

    total = 0
    for index, ring in enumerate(specs, 1):
        if ring.min_km < 0:
            raise ValueError("Ring {0}: inner radius cannot be negative.".format(index))
        if ring.max_km <= ring.min_km:
            raise ValueError(
                "Ring {0}: inner radius ({1:g} km) must be less than outer "
                "radius ({2:g} km).".format(index, ring.min_km, ring.max_km)
            )
        if ring.max_km > MAX_RING_RADIUS_KM:
            raise ValueError(
                "Ring {0}: outer radius must be {1:,.0f} km or less.".format(
                    index, MAX_RING_RADIUS_KM
                )
            )
        if ring.count < 0:
            raise ValueError(
                "Ring {0}: pin count cannot be negative.".format(index)
            )
        total += ring.count

    if total < 1 or total > MAX_PINS:
        raise ValueError(
            "Total pins must be between 1 and {0:,}. Received {1:,}.".format(
                MAX_PINS, total
            )
        )

    layers = layers_needed(specs)
    if layers > MAX_LAYERS:
        raise ValueError(
            "This configuration needs {0} layers, but Google My Maps allows "
            "at most {1}. Each non-empty ring needs at least one layer of at "
            "most {2:,} pins. Reduce the pin count or ring count.".format(
                layers, MAX_LAYERS, DEFAULT_CHUNK_SIZE
            )
        )
    return specs


def generate_annulus_points(
    lat: float,
    lng: float,
    min_km: float,
    max_km: float,
    count: int,
    rng: Optional[random.Random] = None,
) -> List[Tuple[float, float]]:
    """Generate uniformly distributed points inside an annulus.

    ``r = sqrt(uniform(min_r^2, max_r^2))`` is the area-preserving radial
    sampling step. The spherical destination calculation includes
    ``cos(center_latitude)`` so longitude degrees are cosine-corrected.

    Returns a list of ``(latitude, longitude)`` tuples.
    """

    center_lat = _as_float(lat, "Center latitude")
    center_lng = _as_float(lng, "Center longitude")
    min_radius = _as_float(min_km, "Inner radius")
    max_radius = _as_float(max_km, "Outer radius")
    point_count = _as_int(count, "Pin count")

    if center_lat < -90 or center_lat > 90:
        raise ValueError("Center latitude must be between -90 and 90.")
    if center_lng < -180 or center_lng > 180:
        raise ValueError("Center longitude must be between -180 and 180.")
    if min_radius < 0:
        raise ValueError("Inner radius cannot be negative.")
    if max_radius <= min_radius:
        raise ValueError("Outer radius must be greater than inner radius.")
    if point_count < 0:
        raise ValueError("Pin count cannot be negative.")
    if point_count == 0:
        return []

    generator = rng if rng is not None else random
    min_r_sq = min_radius * min_radius
    max_r_sq = max_radius * max_radius

    lat_rad = math.radians(center_lat)
    lng_rad = math.radians(center_lng)
    sin_lat = math.sin(lat_rad)
    cos_lat = math.cos(lat_rad)

    points: List[Tuple[float, float]] = []
    for _ in range(point_count):
        # Area-uniform radial sampling: sqrt(uniform(min^2, max^2)).
        if rng is None:
            r = math.sqrt(random.uniform(min_r_sq, max_r_sq))
        else:
            r = math.sqrt(rng.uniform(min_r_sq, max_r_sq))
        bearing = generator.uniform(0.0, 2.0 * math.pi)
        angular_distance = r / EARTH_RADIUS_KM

        # Spherical destination formula. cos_lat performs the longitude
        # cosine correction for the east/west component.
        point_lat = math.asin(
            max(
                -1.0,
                min(
                    1.0,
                    sin_lat * math.cos(angular_distance)
                    + cos_lat * math.sin(angular_distance) * math.cos(bearing),
                ),
            )
        )
        point_lng = lng_rad + math.atan2(
            math.sin(bearing) * math.sin(angular_distance) * cos_lat,
            math.cos(angular_distance) - sin_lat * math.sin(point_lat),
        )

        point_lat_deg = math.degrees(point_lat)
        point_lng_deg = math.degrees(point_lng)
        point_lng_deg = (point_lng_deg + 180.0) % 360.0 - 180.0
        points.append((point_lat_deg, point_lng_deg))

    return points


def parse_keywords(value: Union[str, Sequence[str], None]) -> List[str]:
    """Parse a comma/newline/semicolon separated keyword string."""

    if value is None:
        return []
    if isinstance(value, str):
        raw_items: List[str] = re.split(r"[,;\n\r]+", value)
    else:
        raw_items = []
        for item in value:
            raw_items.extend(re.split(r"[,;\n\r]+", str(item)))

    keywords: List[str] = []
    seen = set()
    for item in raw_items:
        keyword = " ".join(str(item).strip().split())
        if not keyword:
            continue
        keyword = keyword[:200]
        key = keyword.casefold()
        if key not in seen:
            seen.add(key)
            keywords.append(keyword)
    return keywords


def allocate_keyword_counts(
    keywords: Sequence[str], total_points: int
) -> List[Tuple[str, int]]:
    """Return near-even per-keyword pin counts.

    Counts differ by at most one; when the total is not divisible by the
    keyword count, the extra pins go to the keywords in the order supplied.
    """

    items = [str(keyword) for keyword in keywords if str(keyword)]
    if not items or total_points <= 0:
        return []
    base, remainder = divmod(int(total_points), len(items))
    return [
        (keyword, base + (1 if index < remainder else 0))
        for index, keyword in enumerate(items)
    ]


def build_keyword_sequence(
    keywords: Sequence[str],
    total_points: int,
    rng: Optional[random.Random] = None,
) -> List[str]:
    """Build a balanced, shuffled keyword assignment for ``total_points`` pins."""

    counts = allocate_keyword_counts(keywords, total_points)
    sequence: List[str] = []
    for keyword, count in counts:
        sequence.extend([keyword] * count)
    shuffler = rng if rng is not None else random
    shuffler.shuffle(sequence)
    return sequence


def render_description(
    template: str,
    *,
    keyword: str,
    business_name: str,
    address: str = "",
    phone: str = "",
    website: str = "",
    gmb_url: str = "",
    center_lat: Optional[float] = None,
    center_lng: Optional[float] = None,
) -> str:
    """Replace ``{keyword}`` and other supported placeholders in a template."""

    context = {
        "keyword": keyword,
        "business_name": business_name,
        "address": address,
        "phone": phone,
        "website": website,
        "gmb_url": gmb_url,
        "center_lat": "" if center_lat is None else "{0:.6f}".format(center_lat),
        "center_lng": "" if center_lng is None else "{0:.6f}".format(center_lng),
    }

    def replace(match: re.Match) -> str:
        key = match.group(1).lower()
        return str(context.get(key, match.group(0)))

    return _PLACEHOLDER_RE.sub(replace, template or "")


def _default_description_template(
    business_name: str,
    address: str,
    phone: str,
    website: str,
) -> str:
    parts = ["{keyword} - {business_name}"]
    if address.strip():
        parts.append("{address}")
    if phone.strip():
        parts.append("Phone: {phone}")
    if website.strip():
        parts.append("Website: {website}")
    return ". ".join(parts) + "."


def build_citation_points(
    center_lat: float,
    center_lng: float,
    rings: Optional[Sequence[Union[RingSpec, Mapping[str, Any]]]] = None,
    keywords: Union[str, Sequence[str], None] = "",
    description: str = "",
    business_name: str = "",
    address: str = "",
    phone: str = "",
    website: str = "",
    gmb_url: str = "",
    rng: Optional[random.Random] = None,
) -> List[CitationPoint]:
    """Generate all citation pins for a ring configuration."""

    specs = normalize_rings(rings)
    keyword_list = parse_keywords(keywords)
    clean_business_name = (business_name or "").strip() or "Local Business"
    if not keyword_list:
        keyword_list = [clean_business_name]

    generator = rng if rng is not None else random.Random()
    total_points = sum(ring.count for ring in specs)
    keyword_sequence = build_keyword_sequence(
        keyword_list, total_points, rng=generator
    )
    template = (description or "").strip()
    if not template:
        template = _default_description_template(
            clean_business_name, address, phone, website
        )

    points: List[CitationPoint] = []
    index = 0
    keyword_index = 0
    for ring_index, ring in enumerate(specs, 1):
        coordinates = generate_annulus_points(
            center_lat,
            center_lng,
            ring.min_km,
            ring.max_km,
            ring.count,
            rng=generator,
        )
        ring_name = ring.label(ring_index)
        for point_lat, point_lng in coordinates:
            keyword = keyword_sequence[keyword_index]
            keyword_index += 1
            spun = render_description(
                template,
                keyword=keyword,
                business_name=clean_business_name,
                address=address,
                phone=phone,
                website=website,
                gmb_url=gmb_url,
                center_lat=center_lat,
                center_lng=center_lng,
            )
            index += 1
            points.append(
                CitationPoint(
                    lat=point_lat,
                    lng=point_lng,
                    keyword=keyword,
                    description=spun,
                    ring_index=ring_index,
                    ring_name=ring_name,
                    ring_min_km=ring.min_km,
                    ring_max_km=ring.max_km,
                    index=index,
                )
            )
    return points


def _ring_group_key(point: Any) -> Tuple[str, str, str, str]:
    return (
        str(_field(point, "ring_index", "")),
        str(_field(point, "ring_name", "") or ""),
        str(_field(point, "ring_min_km", "")),
        str(_field(point, "ring_max_km", "")),
    )


def chunk_points(
    points: Sequence[CitationPoint],
    chunk_size: int = DEFAULT_CHUNK_SIZE,
) -> List[List[CitationPoint]]:
    """Split points into My Maps-safe layers, keeping each ring separate.

    Consecutive pins belonging to the same distance ring are packed into
    folders of at most ``chunk_size`` pins. A folder therefore never mixes
    pins from different rings, even when a ring needs multiple folders.
    """

    if chunk_size < 1:
        raise ValueError("Layer chunk size must be at least 1.")
    chunks: List[List[CitationPoint]] = []
    current: List[CitationPoint] = []
    current_key: Optional[Tuple[str, str, str, str]] = None
    for point in points:
        key = _ring_group_key(point)
        if current and (key != current_key or len(current) >= chunk_size):
            chunks.append(current)
            current = []
        current_key = key
        current.append(point)
    if current:
        chunks.append(current)
    if len(chunks) > MAX_LAYERS:
        raise ValueError(
            "The generated pins would need {0} layers, but Google My Maps "
            "allows at most {1}. Each non-empty ring needs at least one layer "
            "of at most {2:,} pins. Reduce the pin count or ring count.".format(
                len(chunks), MAX_LAYERS, chunk_size
            )
        )
    return chunks


def _xml_safe(value: Any) -> str:
    """Remove characters that are invalid in XML 1.0."""

    text = "" if value is None else str(value)
    return "".join(
        char
        for char in text
        if char in "\t\n\r"
        or 0x20 <= ord(char) <= 0xD7FF
        or 0xE000 <= ord(char) <= 0xFFFD
        or 0x10000 <= ord(char) <= 0x10FFFF
    )


def _field(point: Any, name: str, default: Any = None) -> Any:
    if isinstance(point, Mapping):
        return point.get(name, default)
    return getattr(point, name, default)


def _xml_char_bytes(char: str) -> int:
    """Escaped UTF-8 byte length of one XML text character."""

    if char == "&":
        return 5  # &amp;
    if char in "<>":
        return 4  # &lt; / &gt;
    return len(char.encode("utf-8"))


def _truncate_xml_text(text: str, max_bytes: int) -> str:
    """Trim text so its XML-escaped UTF-8 representation fits a byte budget."""

    if max_bytes <= 0 or not text:
        return ""
    total = 0
    kept: List[str] = []
    truncated = False
    for char in text:
        size = _xml_char_bytes(char)
        if total + size > max_bytes:
            truncated = True
            break
        kept.append(char)
        total += size
    if not truncated:
        return text
    if max_bytes < 3:
        return "".join(kept)
    while kept and total + 3 > max_bytes:
        removed = kept.pop()
        total -= _xml_char_bytes(removed)
    if total + 3 > max_bytes:
        return "".join(kept)
    return "".join(kept) + "..."


def _clean_description(value: Any) -> str:
    text = str(value or "")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _point_description(
    point: Any,
    business_name: str,
    address: str,
    phone: str,
    website: str,
    gmb_url: str,
) -> str:
    """Full pin balloon text: spun description first, then NAP details."""

    keyword = str(_field(point, "keyword", "") or "").strip()
    ring_name = str(_field(point, "ring_name", "") or "").strip()
    spun = _clean_description(_field(point, "description", "")).strip()
    details: List[str] = []
    if keyword:
        details.append("Keyword: {0}".format(keyword))
    details.append("Business: {0}".format(business_name))
    if address.strip():
        details.append("Address: {0}".format(address.strip()))
    if phone.strip():
        details.append("Phone: {0}".format(phone.strip()))
    if website.strip():
        details.append("Website: {0}".format(website.strip()))
    if gmb_url.strip():
        details.append("Google Business Profile: {0}".format(gmb_url.strip()))
    if ring_name:
        details.append("Ring: {0}".format(ring_name))
    if spun:
        return spun + "\n\n" + "\n".join(details)
    return "\n".join(details)


def _folder_label(
    chunk: Sequence[Any],
    layer_index: int,
    part_index: int = 1,
    part_total: int = 1,
) -> str:
    ring_names: List[str] = []
    for point in chunk:
        ring_name = str(_field(point, "ring_name", "") or "")
        if ring_name and ring_name not in ring_names:
            ring_names.append(ring_name)
    if not ring_names:
        ring_label = "Citation pins"
    elif len(ring_names) == 1:
        ring_label = ring_names[0]
    else:
        ring_label = "{0} to {1}".format(ring_names[0], ring_names[-1])
    part_label = (
        " (part {0} of {1})".format(part_index, part_total)
        if part_total > 1
        else ""
    )
    return "Layer {0}: {1}{2} ({3:,} pin{4})".format(
        layer_index,
        ring_label,
        part_label,
        len(chunk),
        "" if len(chunk) == 1 else "s",
    )


def _layer_labels(chunks: Sequence[Sequence[Any]]) -> List[str]:
    labels: List[str] = []
    start = 0
    while start < len(chunks):
        chunk = chunks[start]
        key = _ring_group_key(chunk[0]) if chunk else ("empty", start, "", "")
        end = start + 1
        while (
            end < len(chunks)
            and chunks[end]
            and _ring_group_key(chunks[end][0]) == key
        ):
            end += 1
        total_parts = end - start
        for offset in range(total_parts):
            labels.append(
                _folder_label(
                    chunks[start + offset],
                    start + offset + 1,
                    offset + 1,
                    total_parts,
                )
            )
        start = end
    return labels


def _render_kml(
    chunks: Sequence[Sequence[Any]],
    clean_business_name: str,
    address: str,
    phone: str,
    website: str,
    gmb_url: str,
    center_lat: Optional[float],
    center_lng: Optional[float],
    chunk_size: int,
    descriptions: Optional[Sequence[str]] = None,
    compact_names: bool = False,
) -> str:
    ET.register_namespace("", KML_NAMESPACE)

    def tag(name: str) -> str:
        return "{{{0}}}{1}".format(KML_NAMESPACE, name)

    total_pins = sum(len(chunk) for chunk in chunks)
    root = ET.Element(tag("kml"))
    document = ET.SubElement(root, tag("Document"))
    ET.SubElement(document, tag("name")).text = _xml_safe(
        "{0} - Map Citation Pack".format(clean_business_name)
    )

    summary_lines = ["Business: {0}".format(clean_business_name)]
    if address.strip():
        summary_lines.append("Address: {0}".format(address))
    if phone.strip():
        summary_lines.append("Phone: {0}".format(phone))
    if website.strip():
        summary_lines.append("Website: {0}".format(website))
    if gmb_url.strip():
        summary_lines.append("Google Business Profile: {0}".format(gmb_url))
    if center_lat is not None and center_lng is not None:
        summary_lines.append(
            "Center: {0:.6f}, {1:.6f}".format(center_lat, center_lng)
        )
    summary_lines.extend(
        [
            "Total pins: {0:,}".format(total_pins),
            "Layers: {0} (maximum {1:,} pins per layer, one ring per layer)".format(
                len(chunks), chunk_size
            ),
            "Planning/test points only: these pins are not real business",
            "locations or Google Business Profiles. Do not create fake listings.",
            "Full NAP details and descriptions are in the CSV backup files.",
            "Upload this file at https://www.google.com/maps/d/",
        ]
    )
    ET.SubElement(document, tag("description")).text = _xml_safe(
        "\n".join(summary_lines)
    )

    for layer_index in range(1, len(chunks) + 1):
        icon_name, color = LAYER_STYLES[(layer_index - 1) % len(LAYER_STYLES)]
        style = ET.SubElement(
            document,
            tag("Style"),
            {"id": "layer_{0}_style".format(layer_index)},
        )
        icon_style = ET.SubElement(style, tag("IconStyle"))
        ET.SubElement(icon_style, tag("color")).text = color
        icon = ET.SubElement(icon_style, tag("Icon"))
        ET.SubElement(icon, tag("href")).text = (
            "https://maps.google.com/mapfiles/kml/paddle/{0}".format(icon_name)
        )

    description_iter = iter(descriptions) if descriptions is not None else None
    layer_labels = _layer_labels(chunks)
    for layer_index, chunk in enumerate(chunks, 1):
        folder = ET.SubElement(
            document,
            tag("Folder"),
            {"id": "layer_{0}".format(layer_index)},
        )
        ET.SubElement(folder, tag("name")).text = _xml_safe(
            layer_labels[layer_index - 1]
        )
        ET.SubElement(folder, tag("description")).text = _xml_safe(
            "{0:,} pin{1}, color-coded for layer {2}.".format(
                len(chunk),
                "" if len(chunk) == 1 else "s",
                layer_index,
            )
        )

        for point in chunk:
            point_index = int(_field(point, "index", 0) or 0)
            keyword = str(_field(point, "keyword", "") or "")
            point_lat = float(_field(point, "lat", 0.0) or 0.0)
            point_lng = float(_field(point, "lng", 0.0) or 0.0)

            placemark = ET.SubElement(folder, tag("Placemark"))
            if compact_names:
                placemark_name = "#{0}".format(point_index)
            else:
                short_keyword = keyword[:KML_NAME_KEYWORD_LIMIT].strip() or "Pin"
                placemark_name = "{0} #{1}".format(short_keyword, point_index)
            ET.SubElement(placemark, tag("name")).text = _xml_safe(placemark_name)

            if description_iter is not None:
                description = next(description_iter, "")
            else:
                description = _clean_description(
                    _field(point, "description", "")
                )
            if description:
                ET.SubElement(placemark, tag("description")).text = _xml_safe(
                    description
                )

            ET.SubElement(placemark, tag("styleUrl")).text = (
                "#layer_{0}_style".format(layer_index)
            )
            geometry = ET.SubElement(placemark, tag("Point"))
            ET.SubElement(geometry, tag("coordinates")).text = (
                "{0:.7f},{1:.7f},0".format(point_lng, point_lat)
            )

    body = ET.tostring(root, encoding="utf-8", xml_declaration=False)
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + body.decode("utf-8")


def build_kml(
    points: Sequence[Any],
    business_name: str = "",
    address: str = "",
    phone: str = "",
    website: str = "",
    gmb_url: str = "",
    center_lat: Optional[float] = None,
    center_lng: Optional[float] = None,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    max_bytes: Optional[int] = KML_MAX_BYTES,
) -> str:
    """Build a single KML file whose folders are <= 2,000 pins each.

    Google My Maps limits an unzipped KML/KMZ upload to 5 MB. The builder
    tries, in order:

    1. Full pin balloons (spun description + NAP details + ring).
    2. Spun descriptions only, trimmed evenly with an ellipsis if needed.
    3. A minimal KML with compact pin names and no descriptions.

    The untrimmed spun descriptions and NAP columns are always preserved in
    the CSV layer backups.
    """

    point_list = list(points)
    chunks = chunk_points(point_list, chunk_size=chunk_size)
    clean_business_name = (business_name or "").strip() or "Local Business"

    def render(descriptions: Optional[Sequence[str]], compact: bool = False) -> str:
        return _render_kml(
            chunks,
            clean_business_name,
            address,
            phone,
            website,
            gmb_url,
            center_lat,
            center_lng,
            chunk_size,
            descriptions=descriptions,
            compact_names=compact,
        )

    def byte_size(text: str) -> int:
        return len(text.encode("utf-8"))

    full_texts = [
        _point_description(
            point,
            clean_business_name,
            address,
            phone,
            website,
            gmb_url,
        )
        for point in point_list
    ]
    full_kml = render(full_texts)
    if max_bytes is None or byte_size(full_kml) <= max_bytes:
        return full_kml

    spun_texts = [
        _clean_description(_field(point, "description", ""))
        for point in point_list
    ]
    spun_kml = render(spun_texts)
    if byte_size(spun_kml) <= max_bytes:
        return spun_kml

    target = max(1024, max_bytes - KML_SAFETY_BYTES)
    if not point_list:
        return spun_kml

    empty_descriptions = [""] * len(point_list)
    base_kml = render(empty_descriptions)
    base_size = byte_size(base_kml)
    if base_size > target:
        compact_kml = render(empty_descriptions, compact=True)
        if byte_size(compact_kml) < base_size:
            base_kml = compact_kml
            base_size = byte_size(base_kml)
    if base_size >= target:
        return base_kml

    available = target - base_size
    description_tag_bytes = len("<description></description>")
    per_pin = available // len(point_list)
    budget = per_pin - description_tag_bytes
    if budget <= 0:
        return base_kml

    result_kml = base_kml
    while budget > 0:
        trimmed = [_truncate_xml_text(text, budget) for text in spun_texts]
        result_kml = render(trimmed)
        if byte_size(result_kml) <= target:
            break
        next_budget = int(budget * 0.85)
        if next_budget == budget:
            next_budget -= 1
        budget = next_budget

    if byte_size(result_kml) > max_bytes:
        return base_kml
    return result_kml


def build_csv_layers(
    points: Sequence[Any],
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    business_name: str = "",
    address: str = "",
    phone: str = "",
    website: str = "",
    gmb_url: str = "",
    center_lat: Optional[float] = None,
    center_lng: Optional[float] = None,
) -> Dict[str, str]:
    """Build one CSV string per KML layer."""

    chunks = chunk_points(points, chunk_size=chunk_size)
    clean_business_name = (business_name or "").strip()
    center_lat_text = "" if center_lat is None else "{0:.6f}".format(center_lat)
    center_lng_text = "" if center_lng is None else "{0:.6f}".format(center_lng)
    result: Dict[str, str] = {}

    for layer_index, chunk in enumerate(chunks, 1):
        buffer = io.StringIO()
        writer = csv.DictWriter(
            buffer, fieldnames=list(CSV_COLUMNS), lineterminator="\n"
        )
        writer.writeheader()
        for point in chunk:
            point_index = int(_field(point, "index", 0) or 0)
            keyword = str(_field(point, "keyword", "") or "")
            name = "{0} | {1} #{2}".format(
                clean_business_name or "Citation", keyword, point_index
            )
            writer.writerow(
                {
                    "name": name,
                    "description": str(_field(point, "description", "") or ""),
                    "latitude": "{0:.7f}".format(
                        float(_field(point, "lat", 0.0) or 0.0)
                    ),
                    "longitude": "{0:.7f}".format(
                        float(_field(point, "lng", 0.0) or 0.0)
                    ),
                    "address": address,
                    "phone": phone,
                    "website": website,
                    "gmb_url": gmb_url,
                    "keyword": keyword,
                    "ring": str(_field(point, "ring_name", "") or ""),
                    "ring_inner_km": _field(point, "ring_min_km", ""),
                    "ring_outer_km": _field(point, "ring_max_km", ""),
                    "layer": layer_index,
                    "center_lat": center_lat_text,
                    "center_lng": center_lng_text,
                }
            )
        result["csv_layers/layer_{0}.csv".format(layer_index)] = buffer.getvalue()
    return result


def build_how_to_upload(
    business_name: str,
    total_pins: int,
    total_layers: int,
    center_lat: Optional[float] = None,
    center_lng: Optional[float] = None,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    rings: Optional[Sequence[Union[RingSpec, Mapping[str, Any]]]] = None,
) -> str:
    """Create the plain-text upload guide bundled in the ZIP."""

    center_line = "not supplied"
    if center_lat is not None and center_lng is not None:
        center_line = "{0:.6f}, {1:.6f}".format(center_lat, center_lng)

    ring_breakdown = ""
    if rings:
        normalized_rings = normalize_rings(rings)
        ring_lines = []
        for index, ring in enumerate(normalized_rings, 1):
            ring_layers = (
                int(math.ceil(ring.count / float(chunk_size)))
                if ring.count > 0
                else 0
            )
            ring_lines.append(
                "- {0}: {1:,} pin{2} ({3} layer{4})".format(
                    ring.label(index),
                    ring.count,
                    "" if ring.count == 1 else "s",
                    ring_layers,
                    "" if ring_layers == 1 else "s",
                )
            )
        ring_breakdown = (
            "RING CONFIGURATION\n"
            "------------------\n"
            + "\n".join(ring_lines)
            + "\n\n"
            "LAYER ORGANIZATION\n"
            "------------------\n"
            "Pins are grouped by distance ring. Each non-empty ring is exported\n"
            "as one or more layers of at most {0:,} pins, and no layer mixes\n"
            "different rings. Every layer name includes its layer number, ring\n"
            "label and pin count (plus part numbers when a ring spans layers).\n\n".format(
                chunk_size
            )
        )

    return """MapCitation Studio - Google My Maps Upload Guide
================================================

Business: {business}
Center:   {center}
Pins:     {pins:,}
Layers:   {layers} (maximum {chunk:,} pins per layer, one ring per layer)

WHAT IS IN THIS ZIP
-------------------
MASTER_UPLOAD_THIS_FILE.kml  One-file upload containing every layer.
csv_layers/layer_1.csv ...   Backup files; each layer can be imported alone.
HOW_TO_UPLOAD.txt            This guide.

{rings}UPLOAD IN ONE CLICK
-------------------
1. Open https://www.google.com/maps/d/ in a desktop browser.
2. Click "Create a new map".
3. Rename the map to "{business} - Citation Grid".
4. In the first layer panel, click "Import".
5. Select MASTER_UPLOAD_THIS_FILE.kml from this ZIP (not the ZIP itself).
6. Google My Maps imports each KML Folder as a separate layer. Wait for all
   layers to finish processing.
7. Check the layer count and pin count in the left panel.
8. Click "Share" to configure view or edit access, then copy the map link.

IF THE KML DOES NOT IMPORT
--------------------------
- Google My Maps allows at most 10 layers and 20,000 pins per map, and
  unzipped KML/KMZ uploads must be 5 MB or smaller. This KML is kept under
  that limit automatically. To fit large exports, pin balloons may contain
  shortened descriptions; the complete spun descriptions and all NAP fields
  are always kept in the csv_layers backup files.
- If your map already has layers, create a new map or delete old layers.
- Import each csv_layers/layer_N.csv file separately via "Import". Every CSV
  contains at most {chunk:,} pins.
- The CSV files include name, description, latitude, longitude, address,
  phone, website, gmb_url, keyword, ring, layer, center_lat and center_lng
  columns, so they can also be used as a portable backup.

IMPORTANT: PLANNING/TEST POINTS ONLY
------------------------------------
- Every generated pin is a synthetic planning/test point around the selected
  center. These pins are not real business locations and are not Google
  Business Profiles.
- Do not create fake Google Business Profiles, misleading listings, or spam.
- Re-importing the same pins creates duplicates.
- Keep this ZIP as a backup before editing the map.
- Google My Maps is a free Google product. No paid API key is required.

Generated by MapCitation Studio. Not affiliated with Google.
""".format(
        business=business_name or "Local Business",
        center=center_line,
        pins=total_pins,
        layers=total_layers,
        chunk=chunk_size,
        rings=ring_breakdown,
    )


def generate_citation_zip(
    *,
    business_name: str,
    center_lat: float,
    center_lng: float,
    rings: Optional[Sequence[Union[RingSpec, Mapping[str, Any]]]] = None,
    address: str = "",
    phone: str = "",
    website: str = "",
    gmb_url: str = "",
    keywords: Union[str, Sequence[str], None] = "",
    description: str = "",
    rng: Optional[random.Random] = None,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
) -> io.BytesIO:
    """Generate the complete in-memory ZIP archive."""

    specs = normalize_rings(rings)
    points = build_citation_points(
        center_lat=center_lat,
        center_lng=center_lng,
        rings=specs,
        keywords=keywords,
        description=description,
        business_name=business_name,
        address=address,
        phone=phone,
        website=website,
        gmb_url=gmb_url,
        rng=rng,
    )
    kml = build_kml(
        points,
        business_name=business_name,
        address=address,
        phone=phone,
        website=website,
        gmb_url=gmb_url,
        center_lat=center_lat,
        center_lng=center_lng,
        chunk_size=chunk_size,
    )
    csv_layers = build_csv_layers(
        points,
        chunk_size=chunk_size,
        business_name=business_name,
        address=address,
        phone=phone,
        website=website,
        gmb_url=gmb_url,
        center_lat=center_lat,
        center_lng=center_lng,
    )
    total_layers = len(chunk_points(points, chunk_size=chunk_size))
    how_to = build_how_to_upload(
        business_name=business_name,
        total_pins=len(points),
        total_layers=total_layers,
        center_lat=center_lat,
        center_lng=center_lng,
        chunk_size=chunk_size,
        rings=specs,
    )

    buffer = io.BytesIO()
    with zipfile.ZipFile(
        buffer,
        mode="w",
        compression=zipfile.ZIP_DEFLATED,
        compresslevel=6,
    ) as archive:
        archive.writestr("MASTER_UPLOAD_THIS_FILE.kml", kml.encode("utf-8"))
        for name in sorted(csv_layers):
            archive.writestr(name, csv_layers[name].encode("utf-8"))
        archive.writestr("HOW_TO_UPLOAD.txt", how_to.encode("utf-8"))
    buffer.seek(0)
    return buffer


# Friendly aliases for integrations and tests.
build_zip = generate_citation_zip
generate_zip = generate_citation_zip
