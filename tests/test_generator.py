"""Tests for MapCitation Studio generation and API behaviour."""

import csv
import io
import math
import random
import re
import zipfile
from collections import Counter
from xml.etree import ElementTree as ET

import pytest
from fastapi.testclient import TestClient

from app.generator import (
    KML_MAX_BYTES,
    MAX_PINS,
    CitationPoint,
    RingSpec,
    allocate_keyword_counts,
    build_citation_points,
    build_csv_layers,
    build_kml,
    chunk_points,
    default_rings,
    generate_annulus_points,
    generate_citation_zip,
    layers_needed,
    normalize_rings,
    render_description,
)
from app.main import app, parse_coordinates, sanitize_filename

KML_NS = {"kml": "http://www.opengis.net/kml/2.2"}
INDIANAPOLIS_URL = (
    "https://www.google.com/maps/d/u/0/edit"
    "?mid=1jLG7yieMSdoSgjkAjApYUvrDSbphhrA"
    "&ll=39.769659218966375,-86.15861&z=13"
)
INDIANAPOLIS_CENTER = (39.769659, -86.15861)
MY_MAPS_URL_WITHOUT_LL = (
    "https://www.google.com/maps/d/u/0/edit"
    "?mid=1jLG7yieMSdoSgjkAjApYUvrDSbphhrA&z=13"
)


def haversine_km(lat1, lng1, lat2, lng2):
    radius = 6371.0088
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)
    value = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    )
    return 2.0 * radius * math.asin(min(1.0, math.sqrt(value)))


def placemarks(kml_text):
    root = ET.fromstring(kml_text)
    return root.findall(".//kml:Placemark", KML_NS)


def folders(kml_text):
    root = ET.fromstring(kml_text)
    return root.findall(".//kml:Folder", KML_NS)


def make_points(count, ring_min=0.0, ring_max=1.5):
    return [
        CitationPoint(
            lat=25.7826,
            lng=-80.1341,
            keyword="plumber",
            description="plumber citation",
            ring_index=1,
            ring_name="Ring 1 (0-1.5 km)",
            ring_min_km=ring_min,
            ring_max_km=ring_max,
            index=index + 1,
        )
        for index in range(count)
    ]


def test_annulus_points_stay_within_radius_bounds():
    center_lat, center_lng = 25.7826, -80.1341
    points = generate_annulus_points(
        center_lat, center_lng, 1.5, 4.0, 600, rng=random.Random(7)
    )

    assert len(points) == 600
    for lat, lng in points:
        distance = haversine_km(center_lat, center_lng, lat, lng)
        assert 1.5 - 1e-3 <= distance <= 4.0 + 1e-3


def test_annulus_sampling_is_area_uniform_not_center_clustered():
    points = generate_annulus_points(
        25.7826, -80.1341, 0.0, 10.0, 5000, rng=random.Random(11)
    )
    within_half = sum(
        1
        for lat, lng in points
        if haversine_km(25.7826, -80.1341, lat, lng) <= 5.0
    )
    fraction = within_half / len(points)
    # Half the radius contains one quarter of the area. A naive uniform-radius
    # implementation would put about half the points there.
    assert 0.20 <= fraction <= 0.30


def test_longitude_cosine_correction_at_high_latitude():
    points = generate_annulus_points(60.0, 10.0, 9.0, 10.0, 3000, rng=random.Random(3))
    latitudes = [point[0] for point in points]
    longitudes = [point[1] for point in points]
    lat_span = max(latitudes) - min(latitudes)
    lng_span = max(longitudes) - min(longitudes)
    # At 60 degrees a degree of longitude is roughly half as long as a degree
    # of latitude, so the longitude span should be materially larger.
    assert lng_span > lat_span * 1.4


def test_annulus_rejects_invalid_arguments():
    with pytest.raises(ValueError):
        generate_annulus_points(0, 0, 4, 4, 10)
    with pytest.raises(ValueError):
        generate_annulus_points(0, 0, -1, 4, 10)
    with pytest.raises(ValueError):
        generate_annulus_points(91, 0, 0, 4, 10)
    with pytest.raises(ValueError):
        generate_annulus_points(0, 181, 0, 4, 10)
    with pytest.raises(ValueError):
        generate_annulus_points(0, 0, 0, 4, -1)


def test_keyword_rotation_and_description_spin():
    rings = [RingSpec(0.0, 2.0, 400)]
    points = build_citation_points(
        25.7826,
        -80.1341,
        rings=rings,
        keywords="emergency plumber, drain cleaning, water heater repair",
        description="Best {keyword} for {business_name}. Call {phone}.",
        business_name="Acme Plumbing",
        phone="555-0100",
        rng=random.Random(5),
    )
    assert len(points) == 400
    assert {point.keyword for point in points} == {
        "emergency plumber",
        "drain cleaning",
        "water heater repair",
    }
    for point in points:
        assert point.keyword in point.description
        assert "{keyword}" not in point.description
        assert "Acme Plumbing" in point.description
        assert "555-0100" in point.description


def test_keyword_distribution_is_balanced_and_shuffled():
    rings = [RingSpec(0.0, 2.0, 10)]
    keywords = "alpha, beta, gamma"
    first = build_citation_points(
        25.7826,
        -80.1341,
        rings=rings,
        keywords=keywords,
        business_name="Acme Plumbing",
        rng=random.Random(5),
    )
    counts = Counter(point.keyword for point in first)
    assert counts == {"alpha": 4, "beta": 3, "gamma": 3}
    assert max(counts.values()) - min(counts.values()) <= 1
    assert allocate_keyword_counts(["alpha", "beta", "gamma"], 10) == [
        ("alpha", 4),
        ("beta", 3),
        ("gamma", 3),
    ]
    assert allocate_keyword_counts(["alpha", "beta", "gamma"], 2) == [
        ("alpha", 1),
        ("beta", 1),
        ("gamma", 0),
    ]

    # The same seed produces the same assignment; the balanced sequence is
    # shuffled rather than emitted in keyword order.
    second = build_citation_points(
        25.7826,
        -80.1341,
        rings=rings,
        keywords=keywords,
        business_name="Acme Plumbing",
        rng=random.Random(5),
    )
    assert [point.keyword for point in second] == [point.keyword for point in first]
    assert [point.keyword for point in first] != (
        ["alpha"] * 4 + ["beta"] * 3 + ["gamma"] * 3
    )


def test_kml_folder_chunking_caps_at_2000():
    points = make_points(4500)
    kml = build_kml(points, business_name="Acme Plumbing")
    parsed_folders = folders(kml)
    counts = [len(folder.findall("kml:Placemark", KML_NS)) for folder in parsed_folders]

    assert counts == [2000, 2000, 500]
    assert len(placemarks(kml)) == 4500
    assert all(count <= 2000 for count in counts)
    assert kml.startswith('<?xml version="1.0" encoding="UTF-8"?>')


def test_kml_is_valid_xml_and_escapes_business_name():
    business_name = 'Acme & Sons <Plumbing> "24/7"'
    points = make_points(3)
    kml = build_kml(points, business_name=business_name)

    root = ET.fromstring(kml)
    document_name = root.find(".//kml:Document/kml:name", KML_NS).text
    assert business_name in document_name
    assert "Acme &amp; Sons" in kml
    assert "&lt;Plumbing&gt;" in kml
    assert len(placemarks(kml)) == 3
    styles = root.findall(".//kml:Style", KML_NS)
    assert len(styles) == 1
    assert styles[0].find("kml:IconStyle/kml:Icon/kml:href", KML_NS).text.endswith(
        "red-circle.png"
    )


def test_kml_placemark_descriptions_include_full_nap_when_they_fit():
    points = make_points(3)
    kml = build_kml(
        points,
        business_name="Acme Plumbing",
        address="123 Main Street, Miami, FL",
        phone="555-0100",
        website="https://example.com",
        gmb_url="https://maps.google.com/?cid=123",
        center_lat=25.7826,
        center_lng=-80.1341,
    )
    root = ET.fromstring(kml)
    placemark = root.find(".//kml:Placemark", KML_NS)
    description = placemark.find("kml:description", KML_NS).text
    assert description.startswith("plumber citation")
    assert "Keyword: plumber" in description
    assert "Business: Acme Plumbing" in description
    assert "Address: 123 Main Street, Miami, FL" in description
    assert "Phone: 555-0100" in description
    assert "Website: https://example.com" in description
    assert "Google Business Profile: https://maps.google.com/?cid=123" in description
    assert "Ring: Ring 1 (0-1.5 km)" in description
    assert root.find(".//kml:Style", KML_NS).get("id") == "layer_1_style"
    assert root.find(".//kml:Folder", KML_NS).get("id") == "layer_1"


def test_kml_20k_verbose_pins_stay_under_google_5mb_limit():
    long_description = "Need plumber? " + ("Fast licensed service & repairs. " * 20)
    points = [
        CitationPoint(
            lat=25.7826,
            lng=-80.1341,
            keyword="emergency plumber",
            description=long_description,
            ring_index=1,
            ring_name="Ring 1 (0-20 km)",
            ring_min_km=0.0,
            ring_max_km=20.0,
            index=index + 1,
        )
        for index in range(MAX_PINS)
    ]
    kml = build_kml(
        points,
        business_name="Acme Plumbing",
        address="123 Main Street, Miami, FL",
        phone="555-0100",
        website="https://example.com",
        gmb_url="https://maps.google.com/?cid=123",
        center_lat=25.7826,
        center_lng=-80.1341,
    )

    assert len(kml.encode("utf-8")) <= KML_MAX_BYTES
    assert len(placemarks(kml)) == MAX_PINS
    assert len(folders(kml)) == 10
    first = ET.fromstring(kml).find(".//kml:Placemark", KML_NS)
    trimmed = first.find("kml:description", KML_NS).text
    assert trimmed.startswith("Need plumber?")
    assert trimmed.endswith("...")
    assert len(trimmed) < len(long_description)

    # The CSV backup keeps the complete, untrimmed description.
    csv_layers = build_csv_layers(points, business_name="Acme Plumbing")
    rows = list(csv.DictReader(io.StringIO(csv_layers["csv_layers/layer_10.csv"])))
    assert len(rows) == 2000
    assert rows[0]["description"] == long_description


def test_chunk_points_respects_ten_layer_ceiling():
    twenty_thousand = make_points(MAX_PINS)
    chunks = chunk_points(twenty_thousand)
    assert len(chunks) == 10
    assert all(len(chunk) <= 2000 for chunk in chunks)

    with pytest.raises(ValueError):
        chunk_points(make_points(MAX_PINS + 1))


def test_zip_contains_kml_csv_layers_and_guide():
    buffer = generate_citation_zip(
        business_name="Acme Plumbing",
        address="123 Main Street, Miami, FL",
        phone="555-0100",
        website="https://example.com",
        gmb_url="https://maps.google.com/?cid=123",
        keywords="emergency plumber, drain cleaning",
        description="Need {keyword}? Call {phone}.",
        center_lat=25.7826,
        center_lng=-80.1341,
        rings=[RingSpec(0.0, 2.0, 2500), RingSpec(2.0, 5.0, 1500)],
        rng=random.Random(9),
    )

    assert isinstance(buffer, io.BytesIO)
    with zipfile.ZipFile(buffer) as archive:
        names = set(archive.namelist())
        assert "MASTER_UPLOAD_THIS_FILE.kml" in names
        assert "HOW_TO_UPLOAD.txt" in names
        assert "csv_layers/layer_1.csv" in names
        assert "csv_layers/layer_2.csv" in names
        assert "csv_layers/layer_3.csv" in names
        assert len([name for name in names if name.startswith("csv_layers/")]) == 3

        kml_text = archive.read("MASTER_UPLOAD_THIS_FILE.kml").decode("utf-8")
        assert len(placemarks(kml_text)) == 4000
        parsed_folders = folders(kml_text)
        assert [len(folder.findall("kml:Placemark", KML_NS)) for folder in parsed_folders] == [2000, 500, 1500]
        assert [
            folder.find("kml:name", KML_NS).text for folder in parsed_folders
        ] == [
            "Layer 1: Ring 1 (0-2 km) (part 1 of 2) (2,000 pins)",
            "Layer 2: Ring 1 (0-2 km) (part 2 of 2) (500 pins)",
            "Layer 3: Ring 2 (2-5 km) (1,500 pins)",
        ]

        csv_text = archive.read("csv_layers/layer_1.csv").decode("utf-8")
        rows = list(csv.DictReader(io.StringIO(csv_text)))
        assert len(rows) == 2000
        assert rows[0]["latitude"]
        assert rows[0]["longitude"]
        assert rows[0]["keyword"] in {"emergency plumber", "drain cleaning"}
        assert rows[0]["address"] == "123 Main Street, Miami, FL"
        assert rows[0]["layer"] == "1"
        assert all(row["ring"] == "Ring 1 (0-2 km)" for row in rows)

        layer_2_rows = list(
            csv.DictReader(
                io.StringIO(archive.read("csv_layers/layer_2.csv").decode("utf-8"))
            )
        )
        layer_3_rows = list(
            csv.DictReader(
                io.StringIO(archive.read("csv_layers/layer_3.csv").decode("utf-8"))
            )
        )
        assert len(layer_2_rows) == 500
        assert all(row["ring"] == "Ring 1 (0-2 km)" for row in layer_2_rows)
        assert len(layer_3_rows) == 1500
        assert all(row["ring"] == "Ring 2 (2-5 km)" for row in layer_3_rows)

        guide = archive.read("HOW_TO_UPLOAD.txt").decode("utf-8")
        assert "google.com/maps/d" in guide
        assert "10 layers" in guide
        assert "2,000" in guide
        assert "RING CONFIGURATION" in guide
        assert "- Ring 1 (0-2 km): 2,500 pins (2 layers)" in guide
        assert "- Ring 2 (2-5 km): 1,500 pins (1 layer)" in guide
        guide_flat = " ".join(guide.split())
        assert (
            "not real business locations and are not Google Business Profiles"
            in guide_flat
        )


def test_zip_kml_and_csv_pins_agree():
    center_lat, center_lng = 25.7826, -80.1341
    buffer = generate_citation_zip(
        business_name="Acme Plumbing",
        address="123 Main Street, Miami, FL",
        phone="555-0100",
        website="https://example.com",
        gmb_url="https://maps.google.com/?cid=123",
        keywords="emergency plumber, drain cleaning",
        description="Need {keyword}? Call {phone}.",
        center_lat=center_lat,
        center_lng=center_lng,
        rings=[RingSpec(0.0, 1.5, 6), RingSpec(1.5, 4.0, 4)],
        rng=random.Random(4),
    )

    with zipfile.ZipFile(buffer) as archive:
        kml_text = archive.read("MASTER_UPLOAD_THIS_FILE.kml").decode("utf-8")
        rows = []
        for name in sorted(
            name for name in archive.namelist() if name.startswith("csv_layers/")
        ):
            rows.extend(
                csv.DictReader(io.StringIO(archive.read(name).decode("utf-8")))
            )

    parsed_placemarks = placemarks(kml_text)
    assert len(rows) == len(parsed_placemarks) == 10
    for index, (row, placemark) in enumerate(zip(rows, parsed_placemarks), 1):
        lng_text, lat_text, _ = placemark.find(
            "kml:Point/kml:coordinates", KML_NS
        ).text.split(",")
        assert round(float(lat_text), 6) == round(float(row["latitude"]), 6)
        assert round(float(lng_text), 6) == round(float(row["longitude"]), 6)
        assert placemark.find("kml:name", KML_NS).text == "{0} #{1}".format(
            row["keyword"], index
        )
        assert row["name"] == "Acme Plumbing | {0} #{1}".format(
            row["keyword"], index
        )
        assert row["description"] == "Need {0}? Call 555-0100.".format(
            row["keyword"]
        )
        balloon = placemark.find("kml:description", KML_NS).text
        assert balloon.startswith(row["description"] + "\n\n")
        assert "Keyword: {0}".format(row["keyword"]) in balloon
        assert "Phone: 555-0100" in balloon
        assert row["address"] == "123 Main Street, Miami, FL"
        assert row["website"] == "https://example.com"
        assert row["gmb_url"] == "https://maps.google.com/?cid=123"

        ring_min = float(row["ring_inner_km"])
        ring_max = float(row["ring_outer_km"])
        distance = haversine_km(
            center_lat,
            center_lng,
            float(row["latitude"]),
            float(row["longitude"]),
        )
        assert ring_min - 1e-3 <= distance <= ring_max + 1e-3

    counts = Counter(row["keyword"] for row in rows)
    assert counts == {"emergency plumber": 5, "drain cleaning": 5}


def test_zip_20k_has_ten_layers():
    buffer = generate_citation_zip(
        business_name="Large Grid",
        center_lat=25.7826,
        center_lng=-80.1341,
        rings=[RingSpec(0.0, 20.0, MAX_PINS)],
        rng=random.Random(1),
    )
    with zipfile.ZipFile(buffer) as archive:
        names = archive.namelist()
        csv_names = [name for name in names if name.startswith("csv_layers/")]
        assert len(csv_names) == 10
        kml_text = archive.read("MASTER_UPLOAD_THIS_FILE.kml").decode("utf-8")
        assert len(placemarks(kml_text)) == MAX_PINS
        assert len(folders(kml_text)) == 10


def test_normalize_rings_rejects_bad_configurations():
    with pytest.raises(ValueError, match="inner radius"):
        normalize_rings([{"min_km": 5, "max_km": 5, "count": 100}])
    with pytest.raises(ValueError, match="Total pins"):
        normalize_rings([{"min_km": 0, "max_km": 1, "count": 0}])
    with pytest.raises(ValueError, match="Total pins"):
        normalize_rings([{"min_km": 0, "max_km": 1, "count": MAX_PINS + 1}])


def test_sanitize_filename_blocks_path_traversal_and_header_injection():
    value = sanitize_filename('../../Acme <Plumbing> "24/7"\r\nX-Test: bad')
    assert "/" not in value
    assert "\\" not in value
    assert "\r" not in value
    assert "\n" not in value
    assert value.startswith("Acme")
    assert sanitize_filename("...") == "mapcitation_studio"


def test_index_page_renders_dashboard():
    client = TestClient(app)
    response = client.get("/")
    assert response.status_code == 200
    html = response.text
    assert "MapCitation Studio" in html
    assert "leaflet" in html.lower()
    assert "tailwindcss" in html.lower()
    assert "Generate ZIP" in html
    assert "Preview pins" in html
    assert "Live citation preview" in html
    assert 'id="description-preview"' in html
    assert 'id="preview-pins"' in html
    # No stale/default center is baked into the form, JS or map.
    assert "25.7826" not in html
    assert "-80.1341" not in html
    assert "DEFAULT_CENTER" not in html
    assert "No center selected" in html
    assert 'id="paste_coords"' in html
    assert "ll=lat,lng" in html
    assert "Planning/test points only" in html
    assert "not real business locations or Google Business Profiles" in html
    assert "Each non-empty ring gets its own layer" in html
    # Design-system and accessibility regressions.
    assert "Reset center" in html
    assert 'role="application"' in html
    assert 'aria-live="polite"' in html


def test_health_endpoint():
    client = TestClient(app)
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["version"] == "1.2.0"


def test_api_generate_returns_downloadable_zip():
    client = TestClient(app)
    payload = {
        "business_name": "Acme & Sons Plumbing",
        "address": "123 Main Street, Miami, FL",
        "phone": "555-0100",
        "website": "https://example.com",
        "gmb_url": "https://maps.google.com/?cid=123",
        "keywords": "emergency plumber, drain cleaning",
        "description": "Need {keyword}? Call {phone}.",
        "center_lat": 25.7826,
        "center_lng": -80.1341,
        "rings": [
            {"min_km": 0, "max_km": 1.5, "count": 150},
            {"min_km": 1.5, "max_km": 4, "count": 100},
        ],
    }
    response = client.post("/api/generate", json=payload)

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/zip")
    disposition = response.headers["content-disposition"]
    assert "attachment" in disposition
    assert ".zip" in disposition
    assert "/" not in disposition
    assert response.headers["x-total-pins"] == "250"
    assert response.headers["x-total-layers"] == "2"

    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        names = set(archive.namelist())
        assert "MASTER_UPLOAD_THIS_FILE.kml" in names
        assert "csv_layers/layer_1.csv" in names
        assert "csv_layers/layer_2.csv" in names
        kml_text = archive.read("MASTER_UPLOAD_THIS_FILE.kml").decode("utf-8")
        assert len(placemarks(kml_text)) == 250


def test_api_preview_returns_summary_and_sample():
    client = TestClient(app)
    base_payload = {
        "business_name": "Acme Plumbing",
        "address": "123 Main Street, Miami, FL",
        "phone": "555-0100",
        "website": "https://example.com",
        "gmb_url": "https://maps.google.com/?cid=123",
        "keywords": "alpha, beta, gamma",
        "description": "Need {keyword}? Call {phone}.",
        "center_lat": 25.7826,
        "center_lng": -80.1341,
        "rings": [
            {"min_km": 0, "max_km": 1.5, "count": 250},
            {"min_km": 1.5, "max_km": 4, "count": 150},
        ],
    }
    response = client.post("/api/preview", json=base_payload)
    assert response.status_code == 200
    data = response.json()
    assert data["total_pins"] == 400
    assert data["total_layers"] == 2
    assert data["chunk_size"] == 2000
    assert data["sample_count"] == len(data["sample"]) == 300
    assert data["center"] == {"lat": 25.7826, "lng": -80.1341}
    assert data["rings"][0]["name"] == "Ring 1 (0-1.5 km)"
    assert [ring["count"] for ring in data["rings"]] == [250, 150]
    counts = {item["keyword"]: item["count"] for item in data["keywords"]}
    assert counts == {"alpha": 134, "beta": 133, "gamma": 133}

    for pin in data["sample"]:
        assert set(pin) == {"lat", "lng", "ring", "ring_name", "keyword"}
        assert pin["keyword"] in counts
        ring = data["rings"][pin["ring"] - 1]
        distance = haversine_km(
            25.7826, -80.1341, pin["lat"], pin["lng"]
        )
        assert ring["min_km"] - 0.01 <= distance <= ring["max_km"] + 0.01
        assert pin["ring_name"] == ring["name"]

    seeded = dict(base_payload, seed=17)
    first_seeded = client.post("/api/preview", json=seeded).json()
    second_seeded = client.post("/api/preview", json=seeded).json()
    assert first_seeded["sample"] == second_seeded["sample"]

    small_payload = dict(
        base_payload, rings=[{"min_km": 0, "max_km": 2, "count": 5}]
    )
    small = client.post("/api/preview", json=small_payload).json()
    assert small["sample_count"] == len(small["sample"]) == 5

    bad_payload = dict(
        base_payload, rings=[{"min_km": 5, "max_km": 5, "count": 10}]
    )
    bad_response = client.post("/api/preview", json=bad_payload)
    assert bad_response.status_code == 400
    assert "inner radius" in bad_response.json()["detail"]


def test_api_rejects_oversized_inputs():
    client = TestClient(app)
    base = {
        "business_name": "Acme",
        "center_lat": 25.7826,
        "center_lng": -80.1341,
        "rings": [{"min_km": 0, "max_km": 1, "count": 5}],
    }

    response = client.post("/api/generate", json=dict(base, description="x" * 2001))
    assert response.status_code == 400
    assert "Description must be 2,000 characters or fewer." in response.json()["detail"]

    response = client.post(
        "/api/generate", json=dict(base, business_name="x" * 121)
    )
    assert response.status_code == 400
    assert "Business name must be 120 characters or fewer." in response.json()["detail"]

    response = client.post(
        "/api/generate", json=dict(base, keywords="a" * 2001)
    )
    assert response.status_code == 400
    assert "Keywords must be 2,000 characters or fewer." in response.json()["detail"]

    too_many_keywords = ", ".join("keyword {0}".format(i) for i in range(31))
    response = client.post(
        "/api/generate", json=dict(base, keywords=too_many_keywords)
    )
    assert response.status_code == 400
    assert "at most 30 keywords" in response.json()["detail"]

    too_many_rings = [
        {"min_km": i, "max_km": i + 0.5, "count": 1} for i in range(21)
    ]
    response = client.post(
        "/api/generate", json=dict(base, rings=too_many_rings)
    )
    assert response.status_code == 400
    assert "At most 20 rings" in response.json()["detail"]


@pytest.mark.parametrize(
    "rings, expected",
    [
        ([{"min_km": 0, "max_km": 1.5, "count": 0}], "Total pins"),
        ([{"min_km": 0, "max_km": 1.5, "count": MAX_PINS + 1}], "Total pins"),
        ([{"min_km": 5, "max_km": 5, "count": 100}], "inner radius"),
        ([{"min_km": 2, "max_km": 1, "count": 100}], "inner radius"),
    ],
)
def test_api_rejects_invalid_pins_and_rings(rings, expected):
    client = TestClient(app)
    payload = {
        "business_name": "Acme Plumbing",
        "center_lat": 25.7826,
        "center_lng": -80.1341,
        "rings": rings,
    }
    response = client.post("/api/generate", json=payload)
    assert response.status_code == 400
    assert expected in response.json()["detail"]


def test_api_rejects_missing_business_name_and_bad_coordinates():
    client = TestClient(app)
    base = {
        "business_name": "",
        "center_lat": 25.7826,
        "center_lng": -80.1341,
        "rings": [{"min_km": 0, "max_km": 1.5, "count": 10}],
    }
    assert client.post("/api/generate", json=base).status_code == 400

    base["business_name"] = "Acme"
    base["center_lat"] = 91
    response = client.post("/api/generate", json=base)
    assert response.status_code == 400
    assert "latitude" in response.json()["detail"].lower()


def test_api_accepts_friendly_ring_aliases_and_defaults():
    client = TestClient(app)
    response = client.post(
        "/api/generate",
        json={
            "business_name": "Alias Plumbing",
            "center_lat": 25.7826,
            "center_lng": -80.1341,
            "rings": [{"inner_km": 0, "outer_km": 2, "pins": 25}],
        },
    )
    assert response.status_code == 200
    assert response.headers["x-total-pins"] == "25"

    # Omitting rings uses the 15,000-pin default.
    response = client.post(
        "/api/generate",
        json={
            "business_name": "Default Plumbing",
            "center_lat": 25.7826,
            "center_lng": -80.1341,
        },
    )
    assert response.status_code == 200
    assert response.headers["x-total-pins"] == "15000"


def test_api_sanitizes_download_filename():
    client = TestClient(app)
    response = client.post(
        "/api/generate",
        json={
            "business_name": '../../Evil "Co"\r\nX-Test: bad',
            "center_lat": 25.7826,
            "center_lng": -80.1341,
            "rings": [{"min_km": 0, "max_km": 1.5, "count": 5}],
        },
    )
    assert response.status_code == 200
    disposition = response.headers["content-disposition"]
    assert "/" not in disposition
    assert "\r" not in disposition
    assert "\n" not in disposition
    assert re.search(r'filename="MapCitation_Studio_[A-Za-z0-9._-]+\.zip"', disposition)


def test_parse_coordinates_reads_ll_from_google_my_maps_url():
    assert parse_coordinates(INDIANAPOLIS_URL) == INDIANAPOLIS_CENTER
    assert parse_coordinates("  " + INDIANAPOLIS_URL + "  ") == INDIANAPOLIS_CENTER
    assert (
        parse_coordinates(
            "https://www.google.com/maps/d/edit"
            "?mid=1jLG7yieMSdoSgjkAjApYUvrDSbphhrA"
            "&ll=39.769659%2C-86.15861&z=13"
        )
        == INDIANAPOLIS_CENTER
    )
    assert (
        parse_coordinates(
            "https://www.google.com/maps/d/edit"
            "?mid=abc&amp;ll=39.769659,-86.15861&amp;z=13"
        )
        == INDIANAPOLIS_CENTER
    )
    assert (
        parse_coordinates(
            "www.google.com/maps/d/edit?mid=abc&LL=39.769659,-86.15861"
        )
        == INDIANAPOLIS_CENTER
    )


def test_parse_coordinates_rejects_my_maps_without_ll_and_never_uses_mid():
    assert parse_coordinates(MY_MAPS_URL_WITHOUT_LL) is None
    assert (
        parse_coordinates(
            "https://www.google.com/maps/d/edit"
            "?mid=1jLG7yieMSdoSgjkAjApYUvrDSbphhrA&q=25.7826,-80.1341"
        )
        is None
    )
    assert (
        parse_coordinates(
            "https://www.google.com/maps/d/edit"
            "?mid=1jLG7yieMSdoSgjkAjApYUvrDSbphhrA"
            "&ll=39.769659,-186.15861"
        )
        is None
    )
    assert (
        parse_coordinates(
            "https://www.google.com/maps/d/edit"
            "?mid=1jLG7yieMSdoSgjkAjApYUvrDSbphhrA&ll=notcoords"
        )
        is None
    )
    assert parse_coordinates("https://maps.app.goo.gl/abc123") is None


def test_parse_coordinates_supports_explicit_and_google_maps_pairs():
    assert parse_coordinates("39.769659, -86.15861") == INDIANAPOLIS_CENTER
    assert (
        parse_coordinates("Indianapolis: 39.769659, -86.15861")
        == INDIANAPOLIS_CENTER
    )
    assert (
        parse_coordinates(
            "https://www.google.com/maps/place/Indianapolis/"
            "@39.769659,-86.15861,12z"
        )
        == INDIANAPOLIS_CENTER
    )
    assert (
        parse_coordinates(
            "https://www.google.com/maps/place/X/data="
            "!4m2!3m1!1s0x0:0x0!8m2!3d39.769659!4d-86.15861"
        )
        == INDIANAPOLIS_CENTER
    )
    assert parse_coordinates("39.769659, -186.15861") is None
    assert parse_coordinates("") is None


def test_indianapolis_url_center_flows_to_kml_csv_guide_and_layers():
    client = TestClient(app)
    payload = {
        "business_name": "Indy Plumbing",
        "address": "123 Main Street, Indianapolis, IN",
        "phone": "555-0100",
        "website": "https://example.com",
        "gmb_url": "https://maps.google.com/?cid=123",
        "map_url": INDIANAPOLIS_URL,
        # A stale/default center supplied alongside the URL must not win.
        "center_lat": 25.7826,
        "center_lng": -80.1341,
        "keywords": "plumber, drain cleaning",
        "description": "Need {keyword} near {center_lat}, {center_lng}. Call {phone}.",
        "rings": [
            {"min_km": 0, "max_km": 1.5, "count": 6},
            {"min_km": 1.5, "max_km": 4, "count": 4},
        ],
        "seed": 23,
    }
    response = client.post("/api/generate", json=payload)
    assert response.status_code == 200
    assert response.headers["x-total-pins"] == "10"
    assert response.headers["x-total-layers"] == "2"
    assert response.headers["x-center-lat"] == "39.769659"
    assert response.headers["x-center-lng"] == "-86.158610"
    assert response.headers["x-center-source"] == "map_url"

    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        kml_text = archive.read("MASTER_UPLOAD_THIS_FILE.kml").decode("utf-8")
        guide = archive.read("HOW_TO_UPLOAD.txt").decode("utf-8")
        csv_layer_1 = archive.read("csv_layers/layer_1.csv").decode("utf-8")
        csv_layer_2 = archive.read("csv_layers/layer_2.csv").decode("utf-8")

    root = ET.fromstring(kml_text)
    doc_description = root.find(".//kml:Document/kml:description", KML_NS).text
    assert "Center: 39.769659, -86.158610" in doc_description
    assert "Planning/test points only" in doc_description
    assert "not real business" in doc_description
    assert "Google Business Profiles" in doc_description
    assert "25.782600" not in doc_description
    assert "-80.134100" not in doc_description
    assert "Miami" not in doc_description

    kml_folders = folders(kml_text)
    assert len(kml_folders) == 2
    expected_folders = [
        ("Layer 1: Ring 1 (0-1.5 km) (6 pins)", 0.0, 1.5, 6),
        ("Layer 2: Ring 2 (1.5-4 km) (4 pins)", 1.5, 4.0, 4),
    ]
    rows_per_layer = [
        list(csv.DictReader(io.StringIO(csv_layer_1))),
        list(csv.DictReader(io.StringIO(csv_layer_2))),
    ]
    for folder, rows, (expected_name, min_km, max_km, expected_count) in zip(
        kml_folders, rows_per_layer, expected_folders
    ):
        assert folder.find("kml:name", KML_NS).text == expected_name
        placemarks_in_folder = folder.findall("kml:Placemark", KML_NS)
        assert len(placemarks_in_folder) == expected_count
        assert len(rows) == expected_count
        for placemark, row in zip(placemarks_in_folder, rows):
            lng_text, lat_text, _ = placemark.find(
                "kml:Point/kml:coordinates", KML_NS
            ).text.split(",")
            lat = float(lat_text)
            lng = float(lng_text)
            distance = haversine_km(
                INDIANAPOLIS_CENTER[0],
                INDIANAPOLIS_CENTER[1],
                lat,
                lng,
            )
            assert min_km - 1e-3 <= distance <= max_km + 1e-3
            balloon = placemark.find("kml:description", KML_NS).text
            assert "39.769659" in balloon
            assert "-86.158610" in balloon
            assert "25.782600" not in balloon
            assert "Miami" not in balloon

            assert round(float(row["latitude"]), 6) == round(lat, 6)
            assert round(float(row["longitude"]), 6) == round(lng, 6)
            assert row["center_lat"] == "39.769659"
            assert row["center_lng"] == "-86.158610"
            assert float(row["ring_inner_km"]) == min_km
            assert float(row["ring_outer_km"]) == max_km
            row_distance = haversine_km(
                INDIANAPOLIS_CENTER[0],
                INDIANAPOLIS_CENTER[1],
                float(row["latitude"]),
                float(row["longitude"]),
            )
            assert min_km - 1e-3 <= row_distance <= max_km + 1e-3
            assert "39.769659" in row["description"]
            assert "-86.158610" in row["description"]
            assert "25.782600" not in row["description"]
            assert "Miami" not in row["description"]

    assert [row["layer"] for row in rows_per_layer[0]] == ["1"] * 6
    assert [row["ring"] for row in rows_per_layer[0]] == ["Ring 1 (0-1.5 km)"] * 6
    assert [row["layer"] for row in rows_per_layer[1]] == ["2"] * 4
    assert [row["ring"] for row in rows_per_layer[1]] == ["Ring 2 (1.5-4 km)"] * 4

    assert "Center:   39.769659, -86.158610" in guide
    assert "- Ring 1 (0-1.5 km): 6 pins (1 layer)" in guide
    assert "- Ring 2 (1.5-4 km): 4 pins (1 layer)" in guide
    assert "PLANNING/TEST POINTS ONLY" in guide
    guide_flat = " ".join(guide.split())
    assert (
        "not real business locations and are not Google Business Profiles"
        in guide_flat
    )
    assert "25.782600" not in guide
    assert "Miami" not in guide


def test_api_preview_uses_ll_center_over_stale_center():
    client = TestClient(app)
    payload = {
        "business_name": "Indy Plumbing",
        "map_url": INDIANAPOLIS_URL,
        "center_lat": 25.7826,
        "center_lng": -80.1341,
        "rings": [
            {"min_km": 0, "max_km": 1.5, "count": 250},
            {"min_km": 1.5, "max_km": 4, "count": 150},
        ],
        "seed": 17,
    }
    response = client.post("/api/preview", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["center"] == {"lat": 39.769659, "lng": -86.15861}
    assert data["center_source"] == "map_url"
    assert data["total_layers"] == 2
    for pin in data["sample"]:
        ring = data["rings"][pin["ring"] - 1]
        distance = haversine_km(
            INDIANAPOLIS_CENTER[0],
            INDIANAPOLIS_CENTER[1],
            pin["lat"],
            pin["lng"],
        )
        assert ring["min_km"] - 0.01 <= distance <= ring["max_km"] + 0.01
        assert pin["ring_name"] == ring["name"]


def test_api_rejects_missing_or_invalid_center_and_url_without_ll():
    client = TestClient(app)
    rings = [{"min_km": 0, "max_km": 1.5, "count": 5}]
    base = {"business_name": "No Center", "rings": rings}

    for endpoint in ("/api/generate", "/api/preview"):
        response = client.post(endpoint, json=base)
        assert response.status_code == 400
        assert (
            "Center latitude and center longitude are required"
            in response.json()["detail"]
        )

    response = client.post(
        "/api/generate", json=dict(base, center_lat=39.769659)
    )
    assert response.status_code == 400
    assert (
        "Both center latitude and center longitude are required"
        in response.json()["detail"]
    )

    response = client.post(
        "/api/generate", json=dict(base, center_lat="s", center_lng="s")
    )
    assert response.status_code == 400
    assert "center_lat" in response.json()["detail"]
    assert "application/zip" not in response.headers.get("content-type", "")

    response = client.post(
        "/api/generate",
        json=dict(base, center_lat=91, center_lng=-86.15861),
    )
    assert response.status_code == 400
    assert "latitude" in response.json()["detail"].lower()

    response = client.post(
        "/api/generate", json=dict(base, map_url=MY_MAPS_URL_WITHOUT_LL)
    )
    assert response.status_code == 400
    assert "ll=latitude,longitude" in response.json()["detail"]


def test_api_uses_explicit_coordinates_when_url_has_no_ll():
    client = TestClient(app)
    payload = {
        "business_name": "Indy Plumbing",
        "map_url": MY_MAPS_URL_WITHOUT_LL,
        "center_lat": 39.769659,
        "center_lng": -86.15861,
        "rings": [{"min_km": 0, "max_km": 1.5, "count": 5}],
    }
    response = client.post("/api/generate", json=payload)
    assert response.status_code == 200
    assert response.headers["x-center-lat"] == "39.769659"
    assert response.headers["x-center-lng"] == "-86.158610"
    assert response.headers["x-center-source"] == "coordinates"
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        kml_text = archive.read("MASTER_UPLOAD_THIS_FILE.kml").decode("utf-8")
    doc_description = ET.fromstring(kml_text).find(
        ".//kml:Document/kml:description", KML_NS
    ).text
    assert "Center: 39.769659, -86.158610" in doc_description


def test_unknown_placeholder_is_not_silently_substituted():
    assert (
        render_description(
            "X {s} {keyword}", keyword="plumber", business_name="Acme"
        )
        == "X {s} plumber"
    )
    buffer = generate_citation_zip(
        business_name="Acme",
        description="Test {s} {keyword}",
        center_lat=39.769659,
        center_lng=-86.15861,
        rings=[RingSpec(0.0, 1.5, 2)],
        rng=random.Random(1),
    )
    with zipfile.ZipFile(buffer) as archive:
        kml_text = archive.read("MASTER_UPLOAD_THIS_FILE.kml").decode("utf-8")
        csv_text = archive.read("csv_layers/layer_1.csv").decode("utf-8")
    for placemark in placemarks(kml_text):
        description = placemark.find("kml:description", KML_NS).text
        assert description.startswith("Test {s} ")
        assert "Test s " not in description
    rows = list(csv.DictReader(io.StringIO(csv_text)))
    assert all(row["description"].startswith("Test {s} ") for row in rows)


def test_chunk_points_keeps_rings_separate_and_labels_parts():
    points = []
    index = 0
    for ring_index, (name, min_km, max_km, count) in enumerate(
        [
            ("Ring 1 (0-1.5 km)", 0.0, 1.5, 3),
            ("Ring 2 (1.5-4 km)", 1.5, 4.0, 2),
        ],
        1,
    ):
        for _ in range(count):
            index += 1
            points.append(
                CitationPoint(
                    lat=39.769659,
                    lng=-86.15861,
                    keyword="plumber",
                    description="plumber",
                    ring_index=ring_index,
                    ring_name=name,
                    ring_min_km=min_km,
                    ring_max_km=max_km,
                    index=index,
                )
            )

    chunks = chunk_points(points, chunk_size=2)
    assert [[point.ring_index for point in chunk] for chunk in chunks] == [
        [1, 1],
        [1],
        [2, 2],
    ]
    kml = build_kml(
        points,
        business_name="Indy",
        center_lat=39.769659,
        center_lng=-86.15861,
        chunk_size=2,
    )
    names = [
        folder.find("kml:name", KML_NS).text for folder in folders(kml)
    ]
    assert names == [
        "Layer 1: Ring 1 (0-1.5 km) (part 1 of 2) (2 pins)",
        "Layer 2: Ring 1 (0-1.5 km) (part 2 of 2) (1 pin)",
        "Layer 3: Ring 2 (1.5-4 km) (2 pins)",
    ]


def test_default_presets_fit_ten_layers_with_one_ring_per_layer():
    assert layers_needed(normalize_rings(default_rings(15000, 4))) == 8
    assert layers_needed(normalize_rings(default_rings(20000, 5))) == 10
    with pytest.raises(ValueError, match="needs 11 layers"):
        normalize_rings(
            [RingSpec(float(i), float(i) + 1.0, 1) for i in range(11)]
        )
