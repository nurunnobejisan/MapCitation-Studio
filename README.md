# MapCitation Studio

**Zero-cost, zero-API-key multi-circle Google My Maps citation generator.**

MapCitation Studio turns a business's NAP details, target keywords and a center latitude/longitude into a single-upload KML file of up to **20,000 proximity pins** (15,000 by default). Pins are distributed evenly across configurable concentric rings, split into KML folders of at most **2,000 pins**, and packaged with per-layer CSV backups and a step-by-step upload guide in one ZIP.

Upload `MASTER_UPLOAD_THIS_FILE.kml` once at [google.com/maps/d/](https://www.google.com/maps/d/) and every layer imports together.

![Python](https://img.shields.io/badge/Python-3.9%2B-3776ab?style=flat-square&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?style=flat-square&logo=fastapi&logoColor=white)
![Zero API keys](https://img.shields.io/badge/API%20keys-%240-22c55e?style=flat-square)
![Live on Vercel](https://img.shields.io/badge/Live%20demo-mapcitation--studio.vercel.app-000000?style=flat-square&logo=vercel&logoColor=white)](https://mapcitation-studio.vercel.app/)

---

## Features

- **Area-uniform annulus sampling** — `r = sqrt(uniform(min_r², max_r²))` spreads pins evenly across each ring instead of clustering them near the center.
- **Longitude cosine correction** — the spherical destination calculation uses `cos(center_latitude)` so east/west distances are accurate at any latitude.
- **Configurable concentric rings** — 4-ring 15,000-pin and 5-ring 20,000-pin presets, plus add/remove/edit ring controls in the browser.
- **Balanced keyword spinning** — keyword counts are distributed as evenly as possible across pins (differing by at most one), then shuffled. Supported placeholders: `{keyword}`, `{business_name}`, `{address}`, `{phone}`, `{website}`, `{gmb_url}`, `{center_lat}`, `{center_lng}`.
- **Live citation preview** — the dashboard renders a sample pin description as you type, shows per-keyword pin counts, and warns about unrecognized placeholders or an over-limit keyword list.
- **Map pin sampling** — **Preview pins** plots up to 300 sampled pins from the same generation engine, color-coded by ring, with keyword and coordinate popups. The sample clears automatically when the center, rings or keywords change.
- **My Maps-safe layer chunking** — pins are split into folders of at most 2,000, with at most 10 layers for the 20,000-pin ceiling. Every layer gets a distinct color-coded paddle icon `<Style>`.
- **Fits Google's 5 MB KML upload limit** — the builder uses full pin balloons (spun description + NAP details) when they fit, falls back to spun descriptions trimmed evenly with an ellipsis, and guarantees the final KML stays at or below 5 MB. The untrimmed descriptions and all NAP columns remain in the CSV layers.
- **One-click ZIP** — contains:
  - `MASTER_UPLOAD_THIS_FILE.kml` (all folders/layers in one file)
  - `csv_layers/layer_1.csv ... layer_N.csv` (backup / individual imports)
  - `HOW_TO_UPLOAD.txt` (upload guide with the center, totals and ring breakdown)
- **Dark-mode dashboard** — Tailwind CSS CDN, Leaflet.js CDN, key-free OpenStreetMap tiles (dark CSS filter), paste-coordinate helper, click-on-map center selection, live translucent ring preview, live pin/layer counters, inline validation and focus management.
- **No paid APIs, no database, no background worker** — generation happens in memory in a worker thread and returns a streamed ZIP.

## Quick start

```bash
git clone https://github.com/nurunnobejisan/MapCitation-Studio.git
cd MapCitation-Studio

python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

uvicorn app.main:app --reload
```

Open <http://127.0.0.1:8000>.

### Docker

```bash
docker build -t mapcitation-studio .
docker run --rm -p 8000:8000 mapcitation-studio
```

The image runs as a non-root user and includes a `/health` healthcheck.

### Vercel

**Live deployment:** <https://mapcitation-studio.vercel.app/>

Vercel detects the FastAPI app from `app/main.py` and `requirements.txt`, so no custom build command is needed. `vercel.json` sets a 60-second function duration for large 20,000-pin exports.

To deploy your own copy:

1. Push the repository to GitHub.
2. Import it at [vercel.com/new](https://vercel.com/new), or run `npx vercel --prod` in the project root.
3. Keep the default FastAPI settings. The dashboard is served at `/`, health at `/health`, preview at `POST /api/preview`, and generation at `POST /api/generate`.

## How to use

1. Enter the **business name** (required) plus address, phone, website and GMB/CID URL.
2. Enter comma-separated **keywords** (up to 30) and a **spin description** containing `{keyword}`. The live preview shows the rendered copy, keyword distribution and any unrecognized placeholder warnings.
3. Set the **center** by pasting `25.7826, -80.1341` (or a full Google Maps URL), typing latitude/longitude, or clicking the map. Short Google Maps links (`maps.app.goo.gl/...`) must be opened first because browsers cannot resolve them directly.
4. Pick the **15,000 / 4 rings** or **20,000 / 5 rings** preset, or add/remove rings and edit inner km, outer km and pin count. The map redraws the rings live.
5. Optional: click **Preview pins** to plot a sample of up to 300 generated pins with keyword/coordinate popups.
6. Click **Generate ZIP**. The browser downloads `MapCitation_Studio_<business>.zip`.
7. Unzip it, open [google.com/maps/d/](https://www.google.com/maps/d/), create a map, click **Import**, and choose `MASTER_UPLOAD_THIS_FILE.kml`.

### Default rings

| Preset | Ring 1 | Ring 2 | Ring 3 | Ring 4 | Ring 5 | Total |
| --- | --- | --- | --- | --- | --- | --- |
| 15,000 pins / 4 rings | 0–1.5 km (3,750) | 1.5–4 km (3,750) | 4–8 km (3,750) | 8–15 km (3,750) | — | 15,000 |
| 20,000 pins / 5 rings | 0–1.5 km (4,000) | 1.5–4 km (4,000) | 4–8 km (4,000) | 8–12 km (4,000) | 12–18 km (4,000) | 20,000 |

### Google My Maps limits

- Maximum **10 layers** and **20,000 pins** per map.
- This app chunks every export into folders of **2,000 pins** maximum, so 20,000 pins become exactly 10 layers.
- If your existing map already has layers, create a new map or delete old layers first.
- If a KML import fails, import each `csv_layers/layer_N.csv` separately. Each CSV is also capped at 2,000 rows.
- Re-importing the same pins creates duplicates.

## API

### `GET /`

Serves the dashboard.

### `GET /health`

```json
{
  "status": "ok",
  "service": "mapcitation-studio",
  "version": "1.1.0",
  "max_pins": 20000,
  "max_layers": 10,
  "chunk_size": 2000
}
```

### `POST /api/preview`

Accepts the same JSON request body as `POST /api/generate` and validates it with the same rules. Returns summary data without generating a ZIP:

- `total_pins`, `total_layers`, `chunk_size`, `sample_limit` (300), `sample_count`
- `center` (`lat`, `lng`)
- `keywords`: `[{ "keyword": "...", "count": ... }]` with near-even counts (differing by at most one)
- `rings`: `[{ "index", "name", "min_km", "max_km", "count" }]`
- `sample`: up to 300 evenly spaced pins from the full generated set, each with `lat`, `lng`, `ring`, `ring_name` and `keyword`

The sample uses the same annulus sampling and keyword allocation as the export. Pass the same `seed` to reproduce identical samples across calls.

### `POST /api/generate`

Request body (JSON):

```json
{
  "business_name": "Acme Emergency Plumbing",
  "address": "123 Main Street, Miami, FL 33101",
  "phone": "(305) 555-0100",
  "website": "https://example.com",
  "gmb_url": "https://maps.google.com/?cid=1234567890",
  "keywords": "emergency plumber, drain cleaning, water heater repair",
  "description": "Need {keyword}? Acme Plumbing serves the area 24/7. Call {phone}.",
  "center_lat": 25.7826,
  "center_lng": -80.1341,
  "rings": [
    { "min_km": 0, "max_km": 1.5, "count": 3750 },
    { "min_km": 1.5, "max_km": 4, "count": 3750 },
    { "min_km": 4, "max_km": 8, "count": 3750 },
    { "min_km": 8, "max_km": 15, "count": 3750 }
  ]
}
```

- `rings` is optional; omitting it uses the 15,000-pin 4-ring default.
- Ring keys `inner_km` / `outer_km` / `pins` are accepted as friendly aliases for `min_km` / `max_km` / `count`.
- `keywords` may be a comma-separated string or an array of strings.
- `seed` is optional and makes generation reproducible (useful for tests).

Success response: `200 OK`, `Content-Type: application/zip`, `Content-Disposition: attachment; filename="MapCitation_Studio_<sanitised-business-name>.zip"`. Response headers `X-Total-Pins` and `X-Total-Layers` report the generated totals.

Validation errors return `400 Bad Request` with a JSON body such as:

```json
{ "detail": "Total pins must be between 1 and 20,000. Received 20,001." }
```

Validated rules:

- `business_name` is required.
- `center_lat` is `-90..90` and `center_lng` is `-180..180`.
- Every ring has `0 <= min_km < max_km` and `count >= 0`.
- Total pins across all rings is `1..20,000`.
- The resulting layer count is at most 10.
- Non-finite radii or coordinates are rejected.
- Maximum rings: 20 per request (the browser editor offers up to 10).
- Maximum keywords: 30; keyword input text is limited to 2,000 characters.
- Field limits: business name 120 chars, address 240, phone 60, website and GMB URL 500 each, description 2,000.
- Ring custom names (optional `name` field) are limited to 80 characters.

Example:

```bash
curl -X POST http://127.0.0.1:8000/api/generate \
  -H 'Content-Type: application/json' \
  -d '{
    "business_name": "Acme Plumbing",
    "center_lat": 25.7826,
    "center_lng": -80.1341,
    "keywords": "emergency plumber, drain cleaning",
    "description": "Need {keyword}? Call {phone}.",
    "rings": [
      {"min_km": 0, "max_km": 1.5, "count": 150},
      {"min_km": 1.5, "max_km": 4, "count": 100}
    ]
  }' \
  --output acme-citations.zip
```

## Project structure

```text
.
├── app/
│   ├── __init__.py
│   ├── generator.py          # Annulus sampling, KML/CSV/ZIP generation
│   └── main.py               # FastAPI app, validation, streaming download
├── templates/
│   └── index.html            # Dark dashboard (Tailwind CDN + Leaflet CDN)
├── tests/
│   └── test_generator.py     # Unit + API tests
├── conftest.py               # Makes the repo root importable for pytest
├── Dockerfile
├── vercel.json              # Vercel FastAPI function configuration
├── .dockerignore
├── .gitignore
├── requirements.txt
├── LICENSE
└── README.md
```

## Testing

```bash
pytest tests/test_generator.py -q
```

The suite covers:

- annulus radius bounds, area-uniform sampling and longitude cosine correction
- invalid argument handling, balanced keyword allocation and description spinning
- 2,000-pin KML folder chunking (4,500 pins → 2,000 / 2,000 / 500)
- XML validity and escaping
- ZIP contents, CSV row counts, ring breakdown in the upload guide and KML/CSV pin agreement (coordinates, keywords, balloons, ring bounds)
- 20,000-pin / 10-layer ceiling
- KML placement balloons (full NAP details) and the 5 MB size guard with description trimming while CSV backups stay complete
- API preview summary/sample limits, seed reproducibility and validation
- API success, 400 validation errors, oversized input limits, default rings, aliases and filename sanitization

## Design notes

### Why global 2,000-pin chunks?

The KML layer is the unit Google My Maps imports, and each map may have at most 10 layers. Chunking the flattened pin list into global 2,000-pin folders guarantees `ceil(total / 2000) <= 10` for every valid request, even when the ring configuration has many small rings. Ring membership is preserved in the folder labels and in the CSV columns (`ring`, `ring_inner_km`, `ring_outer_km`).

### Balanced keywords

Keyword assignment is deterministic before shuffling: for `N` pins and `K` keywords, each keyword gets `floor(N/K)` pins and the first `N mod K` keywords get one extra. When `N` is at least `K`, every keyword is used and counts differ by at most one; when there are fewer pins than keywords, the first `N` keywords get one pin and the rest get zero. The full list is then shuffled with the generation RNG, so coverage is even without predictable per-pin repetition, and `POST /api/preview` can report exact counts. The CSV backup keeps each pin's assigned keyword.

### Map preview sampling

`POST /api/preview` generates the real point set with a compact placeholder description (so preview memory stays small), then returns up to 300 evenly spaced points from that list. That preserves ring proportions and label/keyword data without transferring 20,000 points to the browser. The dashboard clears the sample layer whenever the center, rings, business name or keyword list changes so stale pins are never shown.

### KML details

- Root namespace: `http://www.opengis.net/kml/2.2`.
- One `<Style id="layer_N_style">` per folder with a distinct Google paddle icon and KML color (`aabbggrr`).
- `<Folder id="layer_N">` contains at most 2,000 `<Placemark>` elements.
- Coordinates are emitted as `longitude,latitude,0` with 7 decimal places.
- All user text is XML-sanitised and escaped by `xml.etree.ElementTree`.
- The document description contains the NAP summary and the google.com/maps/d/ upload link.
- Placemark balloons are chosen adaptively to respect Google's 5 MB unzipped KML limit (`KML_MAX_BYTES = 5 * 1024 * 1024`):
  1. Full balloon (spun description + keyword, business, address, phone, website, GMB URL and ring) when the file fits.
  2. Spun description only, trimmed evenly with `...` to the remaining byte budget when full balloons would exceed 5 MB (typical for 15,000–20,000 verbose pins).
  3. Minimal KML with compact pin names and no descriptions if even spun descriptions cannot fit (never reached for valid <= 20,000-pin requests, because the compact base KML is ~3 MB).
- In every case the complete, untrimmed spun descriptions and full NAP columns are preserved in `csv_layers/layer_N.csv`.

### Security and privacy

- Business name is sanitised to an ASCII slug before entering `Content-Disposition`.
- Invalid XML control characters are stripped before KML output.
- Responses include `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy` and a restrictive `Permissions-Policy`.
- Generation is entirely in memory; no business data is written to disk or sent to a third party by the backend.
- The dashboard loads Tailwind, Leaflet and OpenStreetMap tiles directly in the browser. Review their usage policies for high-traffic public deployments; for very large audiences, self-host or use a tile provider.

### Responsible use

The generated pins are **proximity/citation test points** around a center, not real business locations. Do not create fake Google Business Profiles, misleading listings, or spam. Follow Google's terms and local advertising rules. This project is not affiliated with Google.

## License

MIT. See `LICENSE` if present in the repository.
