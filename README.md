# MapCitation Studio

**Zero-cost, zero-API-key multi-circle Google My Maps citation generator.**

MapCitation Studio turns a business's NAP details, target keywords and a user-selected map center into a single-upload KML file of up to **20,000 proximity pins** (15,000 by default). The center can come from a **Google My Maps URL** (`ll=latitude,longitude`) or explicit coordinates — there is no hardcoded city default. Pins are distributed evenly across configurable concentric rings, split into KML layers of at most **2,000 pins** per ring, and packaged with per-layer CSV backups and a step-by-step upload guide in one ZIP.

Upload `MASTER_UPLOAD_THIS_FILE.kml` once at [google.com/maps/d/](https://www.google.com/maps/d/) and every layer imports together.

[![CI](https://img.shields.io/github/actions/workflow/status/nurunnobejisan/MapCitation-Studio/ci.yml?branch=main&style=flat-square&logo=githubactions&logoColor=white)](https://github.com/nurunnobejisan/MapCitation-Studio/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.9%2B-3776ab?style=flat-square&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?style=flat-square&logo=fastapi&logoColor=white)
![Version](https://img.shields.io/badge/version-1.3.0-a3d11b?style=flat-square&labelColor=101828)
![Zero API keys](https://img.shields.io/badge/API%20keys-%240-22c55e?style=flat-square)
![MIT license](https://img.shields.io/badge/license-MIT-101828?style=flat-square)
![Live on Vercel](https://img.shields.io/badge/Live%20demo-mapcitation--studio.vercel.app-000000?style=flat-square&logo=vercel&logoColor=white)](https://mapcitation-studio.vercel.app/)
![Design system](https://img.shields.io/badge/design-SEO--Studio-101828?style=flat-square&labelColor=a3d11b)](https://github.com/nurunnobejisan/SEO-Studio)

---

## Features

- **Google My Maps URL center parsing** — paste a My Maps link such as `https://www.google.com/maps/d/u/0/edit?mid=...&ll=39.769659218966375,-86.15861&z=13`; its `ll=latitude,longitude` value becomes the map center. The `mid` map ID and unrelated query values are ignored, and `ll` is checked before other URL patterns. Percent-encoded and HTML-escaped (`&amp;`) URLs are handled.
- **No default city and no silent fallbacks** — the dashboard starts with an empty neutral map, `No center selected`, and no center marker. If a My Maps URL has no usable `ll=` coordinates, enter latitude/longitude explicitly or click the map; addresses are not geocoded. Missing/invalid centers are rejected with a clear 400 error. Unrecognized placeholders such as `{s}` are left intact and warned about, never silently substituted.
- **One authoritative center everywhere** — the resolved center (rounded to 6 decimals) drives the map marker, ring preview, sampled pins, generated points, KML document description, every CSV row (`center_lat`, `center_lng`), the upload guide, and `X-Center-Lat` / `X-Center-Lng` / `X-Center-Source` response headers.
- **Clear map preview before export** — a pulsing center marker and permanent `Citation center` tooltip appear as soon as a center is set; clicking or dragging the map updates the coordinates, draws rings live, and marks a pasted link as stale if you move off its `ll=` point.
- **Circular ring sampling** — each ring uses its outer radius as the pin circle. Pins are evenly spaced around that radius, so every pin has the same great-circle distance from the center. Ring labels show the chosen radius, and KML folder membership and CSV ring columns match the actual distance.
- **Longitude cosine correction** — the spherical destination calculation uses `cos(center_latitude)` so east/west distances are accurate at any latitude.
- **Configurable concentric rings** — 4-ring 15,000-pin and 5-ring 20,000-pin presets, plus add/remove/edit ring controls in the browser.
- **Balanced keyword spinning** — keyword counts are distributed as evenly as possible across pins (differing by at most one), then shuffled. Supported placeholders: `{keyword}`, `{business_name}`, `{address}`, `{phone}`, `{website}`, `{gmb_url}`, `{center_lat}`, `{center_lng}`.
- **Live citation preview** — the dashboard renders a sample pin description as you type, shows per-keyword pin counts, and warns about unrecognized placeholders or an over-limit keyword list.
- **Map pin sampling** — **Preview pins** plots up to 300 sampled pins from the same generation engine, color-coded by ring, with keyword and coordinate popups, and reports the sampled center coordinates. The sample clears automatically when the center, rings or keywords change.
- **Per-ring My Maps-safe layers** — every non-empty ring is exported as one or more layers of at most 2,000 pins; a layer never mixes pins from different rings. Rings larger than 2,000 pins are split into `(part X of Y)` layers, and each layer gets a distinct color-coded paddle icon `<Style>`. Configurations needing more than Google's 10-layer limit are rejected, not truncated.
- **Fits Google's 5 MB KML upload limit** — the builder uses full pin balloons (spun description + NAP details) when they fit, falls back to spun descriptions trimmed evenly with an ellipsis, and guarantees the final KML stays at or below 5 MB. The untrimmed descriptions and all NAP columns remain in the CSV layers.
- **Planning/test-point warning** — the UI, KML document description, and upload guide clearly state that generated pins are synthetic planning/test points, not real business locations or Google Business Profiles, and warn against fake listings.
- **One-click ZIP** — contains:
  - `MASTER_UPLOAD_THIS_FILE.kml` (all ring layers in one file)
  - `csv_layers/layer_1.csv ... layer_N.csv` (backup / individual imports, each matching one KML layer)
  - `HOW_TO_UPLOAD.txt` (upload guide with the center, totals, per-ring layer breakdown, and planning/test-point warning)
- **SEO-Studio themed dashboard** — signed-in-operator aesthetic ported from [nurunnobejisan/SEO-Studio](https://github.com/nurunnobejisan/SEO-Studio): light/dark theme toggle, single lime `#a3d11b` brand accent, Geist Sans/Mono, hairline `#e4e7ec` borders, semantic status colors, reduced-motion support. Tailwind CSS CDN, Leaflet.js CDN, key-free OpenStreetMap tiles, Google My Maps URL/coordinate helper, click-on-map center selection, live ring and pin previews, live pin/layer counters, inline validation and focus management.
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

1. Enter the **business name** (required) plus address, phone, website and GMB/CID URL. The address is used in pin text only and is not geocoded.
2. Enter comma-separated **keywords** (up to 30) and a **spin description** containing `{keyword}`. The live preview shows the rendered copy, keyword distribution and any unrecognized placeholder warnings.
3. Set the **center** in Step 3:
   - Paste a **Google My Maps URL** containing `ll=latitude,longitude` into **Google My Maps link or coordinates** and click **Use** (pasting a My Maps URL into the GMB/CID field also moves it to Step 3). Example Indianapolis URL: `https://www.google.com/maps/d/u/0/edit?mid=1jLG7yieMSdoSgjkAjApYUvrDSbphhrA&ll=39.769659218966375,-86.15861&z=13` resolves to `39.769659, -86.15861`. Map IDs (`mid`) are ignored.
   - Or enter explicit **center latitude / center longitude**, paste `39.769659, -86.15861`, or click the map. The pulsing center marker shows exactly where the export will be centered.
   - If a My Maps URL has no usable `ll=` value, the app does not guess or fall back to a default city: it asks you to enter coordinates or click the map. Short links (`maps.app.goo.gl/...`) cannot be resolved in the browser; open them first and copy the full URL or coordinates.
4. Pick the **15,000 / 4 rings** or **20,000 / 5 rings** preset, or add/remove rings and edit inner km, outer km and pin count. The map redraws the rings live. Each non-empty ring is exported as its own layer(s) of at most 2,000 pins; the defaults need 8 and 10 layers respectively.
5. Optional: click **Preview pins** to plot a sample of up to 300 generated pins with keyword/coordinate popups and the sampled center coordinates.
6. Click **Generate ZIP**. The browser downloads `MapCitation_Studio_<business>.zip`. The success message reports the exported center.
7. Unzip it, open [google.com/maps/d/](https://www.google.com/maps/d/), create a map, click **Import**, and choose `MASTER_UPLOAD_THIS_FILE.kml`. Remember: generated pins are planning/test points only — not real business locations or Google Business Profiles.

### Default rings

| Preset | Ring 1 | Ring 2 | Ring 3 | Ring 4 | Ring 5 | Total | Layers |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 15,000 pins / 4 rings | 0–1.5 km (3,750) | 1.5–4 km (3,750) | 4–8 km (3,750) | 8–15 km (3,750) | — | 15,000 | 8 (2 per ring) |
| 20,000 pins / 5 rings | 0–1.5 km (4,000) | 1.5–4 km (4,000) | 4–8 km (4,000) | 8–12 km (4,000) | 12–18 km (4,000) | 20,000 | 10 (2 per ring) |

### Google My Maps limits

- Maximum **10 layers** and **20,000 pins** per map, and unzipped KML/KMZ uploads must be **5 MB or smaller**.
- Every non-empty ring requires at least one layer. Rings with more than 2,000 pins are split into additional layers of at most 2,000 pins each; a layer never mixes different rings. The 15,000/4 preset uses 8 layers and the 20,000/5 preset uses 10 layers, both inside the limit. Custom configurations that need more than 10 layers are rejected with a clear error rather than truncated.
- If your existing map already has layers, create a new map or delete old layers first.
- If a KML import fails, import each `csv_layers/layer_N.csv` separately. Each CSV matches one KML layer and is capped at 2,000 rows.
- Re-importing the same pins creates duplicates.

## API

### `GET /`

Serves the dashboard.

### `GET /health`

```json
{
  "status": "ok",
  "service": "mapcitation-studio",
  "version": "1.3.0",
  "max_pins": 20000,
  "max_layers": 10,
  "chunk_size": 2000
}
```

### `POST /api/preview`

Accepts the same JSON request body as `POST /api/generate` and validates it with the same rules. Returns summary data without generating a ZIP:

- `total_pins`, `total_layers`, `chunk_size`, `sample_limit` (300), `sample_count`
- `center` (`lat`, `lng`) and `center_source` (`map_url` or `coordinates`) — the same resolved, 6-decimal center used for export
- `keywords`: `[{ "keyword": "...", "count": ... }]` with near-even counts (differing by at most one)
- `rings`: `[{ "index", "name", "min_km", "max_km", "count" }]`
- `sample`: up to 300 evenly spaced pins from the full generated set, each with `lat`, `lng`, `ring`, `ring_name` and `keyword`

The sample uses the same circular ring sampling, keyword allocation, center resolution and per-ring layer counting as the export. Pass the same `seed` to reproduce identical samples across calls. A My Maps URL with `ll=` overrides stale `center_lat`/`center_lng` values; a My Maps URL without usable `ll=` falls back to explicit coordinates or returns 400.

### `POST /api/generate`

Request body (JSON):

```json
{
  "business_name": "Indy Emergency Plumbing",
  "address": "123 Main Street, Indianapolis, IN 46204",
  "phone": "(317) 555-0100",
  "website": "https://example.com",
  "gmb_url": "https://maps.google.com/?cid=1234567890",
  "map_url": "https://www.google.com/maps/d/u/0/edit?mid=1jLG7yieMSdoSgjkAjApYUvrDSbphhrA&ll=39.769659218966375,-86.15861&z=13",
  "center_lat": 39.769659,
  "center_lng": -86.15861,
  "keywords": "emergency plumber, drain cleaning, water heater repair",
  "description": "Need {keyword}? Indy Emergency Plumbing serves the area 24/7. Call {phone}.",
  "rings": [
    { "min_km": 0, "max_km": 1.5, "count": 3750 },
    { "min_km": 1.5, "max_km": 4, "count": 3750 },
    { "min_km": 4, "max_km": 8, "count": 3750 },
    { "min_km": 8, "max_km": 15, "count": 3750 }
  ]
}
```

- `map_url` is optional. When it is a Google My Maps URL containing `ll=latitude,longitude`, that center wins over `center_lat`/`center_lng` (so stale/default coordinates cannot replace the link center). If a My Maps URL has no usable `ll`, explicit `center_lat`/`center_lng` are used when provided; otherwise the request returns 400. Pasting a My Maps URL into `gmb_url` is also recognized as a center source when `map_url` is absent.
- `center_lat` and `center_lng` are required unless a usable `map_url` center is present. They must both be supplied, finite and in `-90..90` / `-180..180`. There is no geocoding and no default city.
- `rings` is optional; omitting it uses the 15,000-pin 4-ring default (8 layers).
- Ring keys `inner_km` / `outer_km` / `pins` are accepted as friendly aliases for `min_km` / `max_km` / `count`.
- `keywords` may be a comma-separated string or an array of strings.
- `seed` is optional and makes generation reproducible (useful for tests).

Success response: `200 OK`, `Content-Type: application/zip`, `Content-Disposition: attachment; filename="MapCitation_Studio_<sanitised-business-name>.zip"`. Response headers report:

- `X-Total-Pins` and `X-Total-Layers` (ring-grouped layers)
- `X-Center-Lat` and `X-Center-Lng` (the exact resolved center, 6 decimals)
- `X-Center-Source` (`map_url` or `coordinates`)

Validation errors return `400 Bad Request` with a JSON body such as:

```json
{ "detail": "Total pins must be between 1 and 20,000. Received 20,001." }
```

Validated rules:

- `business_name` is required.
- A valid center is required: either `map_url` with `ll=latitude,longitude` or both `center_lat` and `center_lng`.
- `center_lat` is `-90..90` and `center_lng` is `-180..180`.
- Every ring has `0 <= min_km < max_km` and `count >= 0`.
- Total pins across all rings is `1..20,000`.
- The resulting per-ring layer count is at most 10 (each non-empty ring needs at least one layer of at most 2,000 pins).
- Non-finite radii or coordinates are rejected.
- Maximum rings: 20 per request (the browser editor offers up to 10).
- Maximum keywords: 30; keyword input text is limited to 2,000 characters.
- Field limits: business name 120 chars, address 240, phone 60, website and GMB URL 500 each, `map_url` 500, description 2,000.
- Ring custom names (optional `name` field) are limited to 80 characters.

Example (URL-supplied center; omit `center_lat`/`center_lng` to prove no fallback is needed):

```bash
curl -sS -D indy.headers -X POST http://127.0.0.1:8000/api/generate \
  -H 'Content-Type: application/json' \
  -d '{
    "business_name": "Indy Plumbing",
    "map_url": "https://www.google.com/maps/d/u/0/edit?mid=1jLG7yieMSdoSgjkAjApYUvrDSbphhrA&ll=39.769659218966375,-86.15861&z=13",
    "keywords": "emergency plumber, drain cleaning",
    "description": "Need {keyword}? Call {phone}.",
    "rings": [
      {"min_km": 0, "max_km": 1.5, "count": 150},
      {"min_km": 1.5, "max_km": 4, "count": 100}
    ]
  }' \
  --output indy-citations.zip

grep -i '^x-center\|^x-total' indy.headers
# x-total-pins: 250
# x-total-layers: 2
# x-center-lat: 39.769659
# x-center-lng: -86.158610
# x-center-source: map_url
```

### Verify an Indianapolis export

1. Start the dashboard with `uvicorn app.main:app --reload` and open <http://127.0.0.1:8000>.
2. Paste the Indianapolis My Maps URL from the example above into **Google My Maps link or coordinates** and click **Use**. Confirm the status reports the parsed `ll=` center `39.769659, -86.15861`, the center display shows `39.769659, -86.158610`, and the pulsing marker sits in Indianapolis.
3. Click **Preview pins**: the sample summary reports `around center 39.769659, -86.158610` and the sampled markers fall within the drawn rings around Indianapolis.
4. Click **Generate ZIP**. Confirm the success message reports `centered on 39.769659, -86.158610`.
5. Inspect the ZIP:

```bash
unzip -p MapCitation_Studio_Indy_Plumbing.zip HOW_TO_UPLOAD.txt | sed -n '1,25p'
unzip -p MapCitation_Studio_Indy_Plumbing.zip MASTER_UPLOAD_THIS_FILE.kml \
  | grep -o 'Center: [0-9., -]*' | head -1
unzip -p MapCitation_Studio_Indy_Plumbing.zip csv_layers/layer_1.csv | head -2
```

`HOW_TO_UPLOAD.txt` should show `Center:   39.769659, -86.158610`, the KML document description should contain `Center: 39.769659, -86.158610`, and CSV rows should carry `center_lat=39.769659` / `center_lng=-86.158610` with pin coordinates inside their labeled ring radii. Also verify each KML folder contains only one ring and its pin distances match the folder's `Ring N (radius km)` label.

## Project structure

```text
.
├── DESIGN.md              # Design tokens and component patterns
├── app/
│   ├── __init__.py
│   ├── generator.py          # Circular ring sampling, KML/CSV/ZIP generation
│   └── main.py               # FastAPI app, validation, streaming download
├── templates/
│   └── index.html            # SEO-Studio themed dashboard (Tailwind CDN + Leaflet CDN)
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

- circular ring sampling (pins evenly spaced on each ring's outer-radius circle), longitude cosine correction
- invalid argument handling, balanced keyword allocation and description spinning
- Google My Maps `ll=latitude,longitude` parsing (including encoded/HTML-escaped URLs), ignoring `mid`, rejecting My Maps URLs without `ll`, and explicit/Google Maps URL coordinate parsing
- regression checks that the dashboard contains no hardcoded Miami/default center and starts with `No center selected`
- Indianapolis URL-center exports: headers, KML document description, placemark balloons, CSV `center_lat`/`center_lng` columns, upload guide, per-ring folder membership and actual distances from the chosen center
- API rejection of missing/partial/invalid centers, placeholder strings such as `"s"`, and My Maps URLs without usable `ll=`
- per-ring layer chunking (e.g. 2,500 + 1,500 pins → 2,000 / 500 / 1,500), part labels, 2,000-pin KML folder cap (4,500 single-ring pins → 2,000 / 2,000 / 500), and 8-layer / 10-layer default preset checks
- XML validity and escaping, unknown placeholder preservation (`{s}` is not substituted), planning/test-point warnings
- ZIP contents, CSV row counts, ring breakdown in the upload guide and KML/CSV pin agreement (coordinates, keywords, balloons, ring bounds)
- 20,000-pin / 10-layer ceiling
- KML placement balloons (full NAP details) and the 5 MB size guard with description trimming while CSV backups stay complete
- API preview summary/sample limits, seed reproducibility and validation
- API success, 400 validation errors, oversized input limits, default rings, aliases and filename sanitization

## Design notes

### Theming: the SEO-Studio design system

Since v1.3.0 the dashboard is skinned with the [SEO-Studio](https://github.com/nurunnobejisan/SEO-Studio) design language. Tokens live in the inline `<style>` block of `templates/index.html` (`--mc-*`) and are mirrored in [`DESIGN.md`](DESIGN.md); the Tailwind CDN config remaps the utility palette (`slate`, `cyan`, `violet`, `amber`, `emerald`, `rose`) onto those tokens so existing markup picks up the theme automatically.

- One chromatic accent: brand lime `#a3d11b` (dark mode `#a8db22`) for the primary CTA, focus rings, progress bar and map center marker. Blue `#2563eb` is reserved for links/info.
- Surfaces: `#f5f6f8` canvas, white cards, `#e4e7ec` hairlines, `#101828` ink; dark mode uses `#090c14` / `#101522`.
- Typography: **Geist Sans** (Fontsource CDN) with system fallback, Geist Mono for coordinates.
- Anti-slop: no gradient buttons or headlines, no blur orbs, no glow shadows, no card hover-lifts. Non-essential motion is disabled under `prefers-reduced-motion`.

### Center resolution and no defaults

The dashboard starts with an empty neutral map view, empty center fields, `No center selected`, and no center marker. It never substitutes a default city.

1. `parse_coordinates` (browser and backend) checks for explicit `lat, lng` first, then reads URL query parameters. For Google My Maps URLs it only accepts `ll=latitude,longitude`; `mid` and unrelated query parameters are ignored, and other URL patterns (`@lat,lng`, `!3d/!4d`) are not used for My Maps links. Percent-encoded values and HTML-escaped `&amp;` separators are decoded. Out-of-range or non-numeric values are rejected.
2. `_resolve_center` in `app/main.py` applies one precedence rule: a usable `map_url` center wins over explicit `center_lat`/`center_lng` (preventing a stale/default pair from overriding the pasted link); if the My Maps URL has no usable `ll`, explicit coordinates are used when provided; if neither is valid, the API returns 400 with a clear message. There is no geocoding and no short-link resolution server-side.
3. The same 6-decimal resolved center is passed to point generation, KML, CSV and the upload guide, returned by `/api/preview`, included in `X-Center-Lat` / `X-Center-Lng` / `X-Center-Source`, and shown in the dashboard marker/messages. The map preview rings and center marker use the same displayed coordinates.
4. In the browser, editing the coordinates after pasting a link marks the link stale and submits the explicit coordinates; the helper only sends `map_url` when it still matches the displayed center. Short `maps.app.goo.gl` links are not resolved in the browser; users are asked to open them and copy the full URL or coordinates.
5. Addresses are text-only NAP fields and are never geocoded or treated as a center source.

### Why per-ring 2,000-pin layers?

Google My Maps imports each KML `<Folder>` as a layer and allows at most 10 layers per map. The exporter groups pins by distance ring and splits each ring into folders of at most 2,000 pins; a folder never mixes two rings. Rings larger than 2,000 pins get `(part X of Y)` labels, for example:

- `Layer 1: Ring 1 (2 km) (part 1 of 2) (2,000 pins)`
- `Layer 2: Ring 1 (2 km) (part 2 of 2) (500 pins)`
- `Layer 3: Ring 2 (5 km) (1,500 pins)`

`layers_needed` and frontend `totalLayerCount` use the same formula: `sum(ceil(ring.count / 2000))` over non-empty rings. The 15,000-pin / 4-ring preset needs 8 layers and the 20,000-pin / 5-ring preset needs exactly 10. Any configuration needing more than 10 layers is rejected during validation and in the dashboard. Folder names, guide ring breakdown, KML placemark `Ring:` details, `csv_layers/layer_N.csv` contents (`ring`, `ring_inner_km`, `ring_outer_km`, `layer`) and the preview all reflect actual ring membership and distances from the chosen center. Ring labels show the chosen radius for each ring (or the optional custom `name`).

### Balanced keywords

Keyword assignment is deterministic before shuffling: for `N` pins and `K` keywords, each keyword gets `floor(N/K)` pins and the first `N mod K` keywords get one extra. When `N` is at least `K`, every keyword is used and counts differ by at most one; when there are fewer pins than keywords, the first `N` keywords get one pin and the rest get zero. The full list is then shuffled with the generation RNG, so coverage is even without predictable per-pin repetition, and `POST /api/preview` can report exact counts. The CSV backup keeps each pin's assigned keyword.

### Map preview sampling

`POST /api/preview` generates the real point set with a compact placeholder description (so preview memory stays small), then returns up to 300 evenly spaced points from that list. That preserves ring proportions and label/keyword data without transferring 20,000 points to the browser. The dashboard clears the sample layer whenever the center, rings, business name or keyword list changes so stale pins are never shown.

### KML details

- Root namespace: `http://www.opengis.net/kml/2.2`.
- One `<Style id="layer_N_style">` per folder with a distinct Google paddle icon and KML color (`aabbggrr`).
- `<Folder id="layer_N">` contains at most 2,000 `<Placemark>` elements and pins from only one ring, with a name such as `Layer 1: Ring 1 (1.5 km) (part 1 of 2) (2,000 pins)`.
- Coordinates are emitted as `longitude,latitude,0` with 7 decimal places, generated around the resolved center.
- All user text is XML-sanitised and escaped by `xml.etree.ElementTree`.
- The document description contains the NAP summary, the resolved `Center: lat, lng`, total pins/layers, the planning/test-point warning, and the google.com/maps/d/ upload link.
- CSV files include `center_lat` and `center_lng` on every row alongside pin coordinates, ring and layer columns.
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

The generated pins are **synthetic planning/test points** around the chosen center. They are not real business locations and are not Google Business Profiles. Do not create fake Google Business Profiles, misleading listings, or spam. Follow Google's terms and local advertising rules. This project is not affiliated with Google. This warning appears in the dashboard, the KML document description, and `HOW_TO_UPLOAD.txt`.

## License

MIT. See `LICENSE` if present in the repository.
