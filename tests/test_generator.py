"""Tests for MapCitation Studio generation and API behaviour."""

import csv
import io
import math
import random
import re
import zipfile
from xml.etree import ElementTree as ET

import pytest
from fastapi.testclient import TestClient

from app.generator import (
    KML_MAX_BYTES,
    MAX_PINS,
    CitationPoint,
    RingSpec,
    build_citation_points,
    build_csv_layers,
    build_kml,
    chunk_points,
    generate_annulus_points,
    generate_citation_zip,
    normalize_rings,
)
from app.main import app, sanitize_filename

KML_NS = {"kml": "http://www.opengis.net/kml/2.2"}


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
        assert len([name for name in names if name.startswith("csv_layers/")]) == 2

        kml_text = archive.read("MASTER_UPLOAD_THIS_FILE.kml").decode("utf-8")
        assert len(placemarks(kml_text)) == 4000
        parsed_folders = folders(kml_text)
        assert [len(folder.findall("kml:Placemark", KML_NS)) for folder in parsed_folders] == [2000, 2000]

        csv_text = archive.read("csv_layers/layer_1.csv").decode("utf-8")
        rows = list(csv.DictReader(io.StringIO(csv_text)))
        assert len(rows) == 2000
        assert rows[0]["latitude"]
        assert rows[0]["longitude"]
        assert rows[0]["keyword"] in {"emergency plumber", "drain cleaning"}
        assert rows[0]["address"] == "123 Main Street, Miami, FL"
        assert rows[0]["layer"] == "1"

        guide = archive.read("HOW_TO_UPLOAD.txt").decode("utf-8")
        assert "google.com/maps/d" in guide
        assert "10 layers" in guide
        assert "2,000" in guide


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
    assert "MapCitation Studio" in response.text
    assert "leaflet" in response.text.lower()
    assert "tailwindcss" in response.text.lower()
    assert "Generate ZIP" in response.text


def test_health_endpoint():
    client = TestClient(app)
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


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
    assert response.headers["x-total-layers"] == "1"

    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        names = set(archive.namelist())
        assert "MASTER_UPLOAD_THIS_FILE.kml" in names
        assert "csv_layers/layer_1.csv" in names
        kml_text = archive.read("MASTER_UPLOAD_THIS_FILE.kml").decode("utf-8")
        assert len(placemarks(kml_text)) == 250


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
