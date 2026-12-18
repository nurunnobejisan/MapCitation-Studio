(function () {
  'use strict';
  const MAX_PINS = 20000;
  const CHUNK_SIZE = 2000;
  const R = 6371.0088;

  function slug(value) {
    return String(value || 'mapcitation').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 40) || 'mapcitation';
  }
  function escXml(s) {
    return String(s || '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;').replace(/'/g,'&apos;');
  }
  function destination(lat, lng, radiusKm, bearingDeg) {
    const lat1 = lat * Math.PI / 180;
    const lon1 = lng * Math.PI / 180;
    const b = bearingDeg * Math.PI / 180;
    const d = radiusKm / R;
    const lat2 = Math.asin(Math.sin(lat1) * Math.cos(d) + Math.cos(lat1) * Math.sin(d) * Math.cos(b));
    const lon2 = lon1 + Math.atan2(Math.sin(b) * Math.sin(d) * Math.cos(lat1), Math.cos(d) - Math.sin(lat1) * Math.sin(lat2));
    return { lat: lat2 * 180 / Math.PI, lng: ((lon2 * 180 / Math.PI + 540) % 360) - 180 };
  }
  function generatePoints(centerLat, centerLng, rings, rng) {
    // rings: [{min_km,max_km,count,name}]
    const points = [];
    let index = 0;
    rings.forEach(function (ring, ringIdx) {
      const count = Math.max(0, Math.floor(Number(ring.count) || 0));
      const radius = Number(ring.max_km);
      const ringName = ring.name || ('Ring ' + (ringIdx + 1) + ' (' + radius + ' km)');
      for (let i = 0; i < count; i += 1) {
        index += 1;
        const bearing = (i * 360 / Math.max(1, count));
        const p = destination(centerLat, centerLng, radius, bearing);
        points.push({
          index: index,
          lat: p.lat,
          lng: p.lng,
          ring: ringIdx + 1,
          ring_name: ringName,
          ring_min_km: Number(ring.min_km),
          ring_max_km: Number(ring.max_km)
        });
      }
    });
    return points;
  }
  function chunk(arr, size) { const out=[]; for(let i=0;i<arr.length;i+=size) out.push(arr.slice(i,i+size)); return out; }

  function buildKml(points, opts) {
    const name = String(opts.business_name || 'Local business').trim() || 'Local business';
    const chunks = chunk(points, CHUNK_SIZE);
    const totalLayers = chunks.length;
    let kml = '<?xml version="1.0" encoding="UTF-8"?>\n';
    kml += '<kml xmlns="http://www.opengis.net/kml/2.2">\n<Document>\n';
    kml += '  <name>' + escXml(name + ' - MapCitation Studio') + '</name>\n';
    kml += '  <description>' + escXml('Planning/test citation points. Not real business locations or Google Business Profiles.') + '</description>\n';
    for (let i = 1; i <= totalLayers; i++) {
      kml += '  <Style id="s' + i + '"><IconStyle><color>ffcc7a00</color><scale>1.0</scale><Icon><href>http://maps.google.com/mapfiles/kml/paddle/blu-blank.png</href></Icon></IconStyle></Style>\n';
    }
    chunks.forEach(function (group, idx) {
      const layerNum = idx + 1;
      const ringName = group[0] ? group[0].ring_name : ('Layer ' + layerNum);
      kml += '  <Folder>\n';
      kml += '    <name>' + escXml('Layer ' + layerNum + ' - ' + ringName + ' (' + group.length + ' pins)') + '</name>\n';
      group.forEach(function (p) {
        kml += '    <Placemark>\n';
        kml += '      <name>' + escXml(name) + '</name>\n';
        kml += '      <description><![CDATA[<div><strong>' + escXml(name) + '</strong></div>]]></description>\n';
        kml += '      <styleUrl>#s' + layerNum + '</styleUrl>\n';
        kml += '      <Point><coordinates>' + Number(p.lng).toFixed(7) + ',' + Number(p.lat).toFixed(7) + ',0</coordinates></Point>\n';
        kml += '    </Placemark>\n';
      });
      kml += '  </Folder>\n';
    });
    kml += '</Document>\n</kml>';
    return kml;
  }

  function buildCsvLayers(points, opts) {
    const name = String(opts.business_name || 'Local business').trim() || 'Local business';
    const chunks = chunk(points, CHUNK_SIZE);
    const files = {};
    chunks.forEach(function (group, idx) {
      const layerNum = idx + 1;
      const rows = [['name','description','latitude','longitude']];
      group.forEach(function (p) {
        rows.push([name, String(opts.description || '').trim() || 'Local business - ' + name + '.', Number(p.lat).toFixed(7), Number(p.lng).toFixed(7)]);
      });
      files['csv_layers/layer_' + layerNum + '.csv'] = rows.map(function(r){ return r.map(csvCell).join(','); }).join('\n') + '\n';
    });
    return files;
  }
  function csvCell(v) {
    const s = String(v == null ? '' : v);
    if (/[",\n\r]/.test(s)) return '"' + s.replace(/"/g,'""') + '"';
    return s;
  }

  function buildGuide(opts, points, rings) {
    const name = String(opts.business_name || 'Local business').trim() || 'Local business';
    const total = points.length;
    const layers = Math.ceil(total / CHUNK_SIZE);
    return [
      'MapCitation Studio - Client Delivery Guide',
      '========================================',
      '',
      'Business: ' + name,
      'Center: ' + Number(opts.center_lat).toFixed(6) + ', ' + Number(opts.center_lng).toFixed(6),
      'Total pins: ' + total,
      'Layers/folders: ' + layers,
      '',
      'Google My Maps import checklist',
      '1. Open https://www.google.com/maps/d/ and create a new map.',
      '2. Click "Add layer" / Import and upload citations-map.kml (or citations-map.kmz).',
      '3. Confirm folder/layer names and pin placement.',
      '4. Set sharing to "Anyone with the link" / "Public on the web" if needed.',
      '5. Share the map URL or embed URL.',
      '',
      'Files included:',
      '- citations-map.kml / citations-map.kmz',
      '- citations-master.csv (+ csv_layers/*)',
      '- client-delivery-guide.html',
      '- quick-setup-readme.txt',
      '',
      'Note: Pins are planning/test points only, not real business locations or Google Business Profiles.'
    ].join('\n');
  }

  function buildHtmlGuide(opts, points) {
    const name = escXml(String(opts.business_name || 'Local business').trim() || 'Local business');
    const lat = Number(opts.center_lat).toFixed(6);
    const lng = Number(opts.center_lng).toFixed(6);
    const total = points.length;
    const jsonLd = {
      '@context': 'https://schema.org',
      '@type': 'LocalBusiness',
      name: String(opts.business_name || '').trim(),
      geo: { '@type': 'GeoCoordinates', latitude: Number(opts.center_lat), longitude: Number(opts.center_lng) }
    };
    return '<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>' + name + ' - Delivery Guide</title>' +
      '<style>body{font-family:"Geist Sans",system-ui,-apple-system,sans-serif;max-width:900px;margin:32px auto;padding:0 16px;line-height:1.55;color:#101828}code,pre{background:#f5f6f8;border-radius:8px}pre{padding:14px;overflow:auto} .box{border:1px solid #e4e7ec;border-radius:12px;padding:16px;margin:16px 0}</style></head><body>' +
      '<h1>' + name + ' — Citation Delivery Guide</h1>' +
      '<div class="box"><p><strong>Center:</strong> ' + lat + ', ' + lng + '<br><strong>Total pins:</strong> ' + total + '</p></div>' +
      '<h2>Google My Maps checklist</h2><ol><li>Open Google My Maps and create a new map.</li><li>Import <code>citations-map.kml</code> or <code>citations-map.kmz</code>.</li><li>Confirm layers/pins and set visibility to Public on the web.</li><li>Share/embed the map URL.</li></ol>' +
      '<h2>LocalBusiness JSON-LD</h2><pre><code>' + escXml('<script type="application/ld+json">\n' + JSON.stringify(jsonLd, null, 2) + '\n<\/script>') + '</code></pre>' +
      '<h2>Embed template</h2><pre><code>' + escXml('<iframe src="https://www.google.com/maps/d/embed?mid=YOUR_MAP_ID" width="640" height="480" style="border:0;width:100%;max-width:100%;" loading="lazy" referrerpolicy="no-referrer-when-downgrade"></iframe>') + '</code></pre>' +
      '<p><small>Planning/test points only. Not real business locations or Google Business Profiles.</small></p></body></html>';
  }

  async function downloadBlob(blob, filename) {
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url; a.download = filename;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(function(){ URL.revokeObjectURL(url); }, 2500);
  }

  function getPayload() {
    // read from existing form globals/inputs
    const $ = function(id){ return document.getElementById(id); };
    const businessName = ($('business_name') && $('business_name').value.trim()) || 'Local business';
    const description = ($('description') && $('description').value.trim()) || ('Local business - ' + businessName + '.');
    const lat = Number(($('center_lat')||{}).value);
    const lng = Number(($('center_lng')||{}).value);
    if (!Number.isFinite(lat) || !Number.isFinite(lng)) throw new Error('Set a valid center location first.');
    // read rings from DOM rows
    const rows = Array.from(document.querySelectorAll('[data-ring-index]'));
    const rings = rows.map(function (row, i) {
      const get = function(field){ const el=row.querySelector('[data-field="'+field+'"]'); return el ? el.value : ''; };
      const max = Number(get('max'));
      const min = Number(get('min'));
      const count = Math.max(0, Math.floor(Number(get('count')) || 0));
      return { min_km: Number.isFinite(min)?min:0, max_km: Number.isFinite(max)?max:(i+1), count: count, name: 'Ring ' + (i+1) + ' (' + (Number.isFinite(max)?max:(i+1)) + ' km)' };
    }).filter(function(r){ return r.count > 0; });
    const total = rings.reduce(function(s,r){ return s + r.count; }, 0);
    if (total < 1) throw new Error('Add at least one pin before exporting.');
    if (total > MAX_PINS) throw new Error('Total pins exceed 20,000.');
    for (const r of rings) if (r.count > CHUNK_SIZE) throw new Error('Each ring/layer is limited to 2,000 pins.');
    return { business_name: businessName, description: description, center_lat: lat, center_lng: lng, rings: rings, total: total };
  }

  function makePoints(payload) { return generatePoints(payload.center_lat, payload.center_lng, payload.rings); }

  async function ensureJSZip() {
    if (window.JSZip) return window.JSZip;
    throw new Error('JSZip did not load. Check your connection and try again.');
  }

  function setBusy(btn, busy, label) {
    if (!btn) return;
    btn.disabled = busy;
    btn.dataset.originalLabel = btn.dataset.originalLabel || btn.textContent;
    btn.textContent = busy ? label : btn.dataset.originalLabel;
  }

  async function exportKml() {
    const btn = document.getElementById('btn-export-kml');
    try {
      setBusy(btn, true, 'Building KML...');
      const payload = getPayload();
      const points = makePoints(payload);
      const kml = buildKml(points, payload);
      await downloadBlob(new Blob([kml], {type:'application/vnd.google-earth.kml+xml'}), slug(payload.business_name) + '-citations-map.kml');
      if (window.showToast) window.showToast('KML downloaded', 'citations-map.kml is ready.');
    } catch (e) { alert(e.message || String(e)); }
    finally { setBusy(btn, false); }
  }

  async function exportKmz() {
    const btn = document.getElementById('btn-export-kmz');
    try {
      setBusy(btn, true, 'Building KMZ...');
      const JSZip = await ensureJSZip();
      const payload = getPayload();
      const points = makePoints(payload);
      const kml = buildKml(points, payload);
      const zip = new JSZip();
      zip.file('doc.kml', kml);
      const blob = await zip.generateAsync({type:'blob', compression:'DEFLATE', compressionOptions:{level:6}});
      await downloadBlob(blob, slug(payload.business_name) + '-citations-map.kmz');
      if (window.showToast) window.showToast('KMZ downloaded', 'citations-map.kmz is ready.');
    } catch (e) { alert(e.message || String(e)); }
    finally { setBusy(btn, false); }
  }

  async function exportClientPack() {
    const btn = document.getElementById('btn-export-pack');
    try {
      setBusy(btn, true, 'Building client pack...');
      const JSZip = await ensureJSZip();
      const payload = getPayload();
      const points = makePoints(payload);
      const kml = buildKml(points, payload);
      const zip = new JSZip();
      zip.file('citations-map.kml', kml);
      const kmzInner = new JSZip();
      kmzInner.file('doc.kml', kml);
      const kmzBlob = await kmzInner.generateAsync({type:'blob', compression:'DEFLATE', compressionOptions:{level:6}});
      zip.file('citations-map.kmz', kmzBlob);
      // master csv
      const masterRows = [['name','description','latitude','longitude']];
      points.forEach(function(p){ masterRows.push([payload.business_name, payload.description, Number(p.lat).toFixed(7), Number(p.lng).toFixed(7)]); });
      zip.file('citations-master.csv', masterRows.map(function(r){ return r.map(csvCell).join(','); }).join('\n') + '\n');
      const csvLayers = buildCsvLayers(points, payload);
      Object.keys(csvLayers).forEach(function(k){ zip.file(k, csvLayers[k]); });
      zip.file('quick-setup-readme.txt', buildGuide(payload, points, payload.rings));
      zip.file('client-delivery-guide.html', buildHtmlGuide(payload, points));
      const blob = await zip.generateAsync({type:'blob', compression:'DEFLATE', compressionOptions:{level:6}});
      await downloadBlob(blob, slug(payload.business_name) + '-citation-pack.zip');
      if (window.showToast) window.showToast('Client pack downloaded', 'Client pack ZIP is ready.');
    } catch (e) { alert(e.message || String(e)); }
    finally { setBusy(btn, false); }
  }

  function init() {
    const k = document.getElementById('btn-export-kml');
    const z = document.getElementById('btn-export-kmz');
    const p = document.getElementById('btn-export-pack');
    if (k) k.addEventListener('click', exportKml);
    if (z) z.addEventListener('click', exportKmz);
    if (p) p.addEventListener('click', exportClientPack);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
})();
