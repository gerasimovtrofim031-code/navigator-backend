from fastapi import APIRouter
from fastapi.responses import HTMLResponse

router = APIRouter(tags=["web"])

HTML_PAGE = """<!doctype html>
<html lang="ru">
<head>
  <meta charset="utf-8" />
  <title>Навигатор Сочи — Веб-стенд (демо)</title>
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" />
  <style>
    * { box-sizing: border-box; font-family: system-ui, -apple-system, sans-serif; }
    body { margin: 0; display: flex; height: 100vh; background: #0f172a; color: #e2e8f0; }
    .sidebar { width: 390px; padding: 16px; overflow-y: auto; background: #1e293b; border-right: 1px solid #334155; }
    #map { flex: 1; height: 100%; cursor: crosshair; }
    h1 { font-size: 18px; margin: 0 0 12px; }
    label { display: block; font-size: 12px; color: #94a3b8; margin-top: 10px; margin-bottom: 4px; }
    select, input, button { width: 100%; padding: 8px 10px; border-radius: 8px; border: 1px solid #475569; background: #0f172a; color: #f8fafc; font-size: 14px; }
    .row { display: flex; gap: 8px; }
    .row > div { flex: 1; }
    .mode-btns { display: flex; gap: 8px; margin-top: 8px; }
    .mode-btns button { margin-top: 0; background: #334155; font-size: 13px; }
    .mode-btns button.active { background: #2563eb; }
    button { background: #2563eb; border: none; font-weight: 600; cursor: pointer; margin-top: 12px; }
    button:hover { background: #1d4ed8; }
    button.secondary { background: #334155; margin-top: 6px; font-size: 13px; }
    .hint { font-size: 12px; color: #94a3b8; margin-top: 6px; line-height: 1.4; }
    .badge { display: inline-block; padding: 3px 8px; border-radius: 999px; font-size: 12px; font-weight: 600; margin-top: 8px; }
    .fresh { background: #14532d; color: #86efac; }
    .stale { background: #7f1d1d; color: #fca5a5; }
    .card { background: #0f172a; border: 1px solid #334155; border-radius: 10px; padding: 10px; margin-top: 12px; font-size: 13px; }
    .step { padding: 6px 0; border-bottom: 1px solid #1e293b; }
    .step:last-child { border-bottom: none; }
    .error { color: #fca5a5; font-size: 13px; margin-top: 8px; }
  </style>
</head>
<body>
  <div class="sidebar">
    <h1>Навигатор Сочи (демо)</h1>
    <div class="hint">Демо-стенд работает на /demo-эндпоинтах и доступен только при APP_ENV=dev. Контрактный API — /docs.</div>
    <div id="status-box">Загрузка статуса...</div>
    <button class="secondary" onclick="setDataFreshness('refresh')">Пометить данные FRESH</button>
    <button class="secondary" onclick="setDataFreshness('simulate-stale')">Симулировать STALE</button>

    <label>Клик по карте ставит:</label>
    <div class="mode-btns">
      <button id="btn-mode-start" class="active" onclick="setClickMode('start')">Точку А (старт)</button>
      <button id="btn-mode-dest" onclick="setClickMode('dest')">Точку Б (финиш)</button>
    </div>
    <div class="hint">Кликай в любое место на карте, выбирай готовое место ниже или впиши координаты вручную.</div>

    <label>Быстрый поиск места в Сочи</label>
    <input id="search-input" placeholder="Например: вокзал, аэропорт, поляна..." oninput="filterPlaces()" />

    <div class="row">
      <div>
        <label>Готовый старт</label>
        <select id="start-select" onchange="applyPreset('start')"></select>
      </div>
      <div>
        <label>Готовый финиш</label>
        <select id="dest-select" onchange="applyPreset('dest')"></select>
      </div>
    </div>

    <label>Координаты точки А (широта, долгота)</label>
    <div class="row">
      <div><input id="start-lat" type="number" step="0.0001" placeholder="lat" onchange="syncMarkersFromInputs()" /></div>
      <div><input id="start-lon" type="number" step="0.0001" placeholder="lon" onchange="syncMarkersFromInputs()" /></div>
    </div>

    <label>Координаты точки Б (широта, долгота)</label>
    <div class="row">
      <div><input id="dest-lat" type="number" step="0.0001" placeholder="lat" onchange="syncMarkersFromInputs()" /></div>
      <div><input id="dest-lon" type="number" step="0.0001" placeholder="lon" onchange="syncMarkersFromInputs()" /></div>
    </div>

    <button onclick="buildRoute()">Построить маршрут</button>
    <div id="error-box" class="error"></div>

    <div id="route-summary" class="card" style="display:none;"></div>
    <div id="maneuvers" class="card" style="display:none;"></div>
  </div>
  <div id="map"></div>

  <script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
  <script>
    const map = L.map('map').setView([43.5855, 39.7231], 11);
    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: '&copy; OpenStreetMap'
    }).addTo(map);

    let places = [];
    let clickMode = 'start';
    let startMarker = null;
    let destMarker = null;
    let routeLayer = null;
    let overlaysLayer = L.layerGroup().addTo(map);

    function setClickMode(mode) {
      clickMode = mode;
      document.getElementById('btn-mode-start').classList.toggle('active', mode === 'start');
      document.getElementById('btn-mode-dest').classList.toggle('active', mode === 'dest');
    }

    function setPoint(which, lat, lon, autoSwitch = true) {
      const latFixed = Number(lat).toFixed(6);
      const lonFixed = Number(lon).toFixed(6);
      document.getElementById(`${which}-lat`).value = latFixed;
      document.getElementById(`${which}-lon`).value = lonFixed;

      const latlng = [Number(latFixed), Number(lonFixed)];
      if (which === 'start') {
        if (!startMarker) {
          startMarker = L.circleMarker(latlng, { radius: 8, color: '#22c55e', fillColor: '#4ade80', fillOpacity: 1 })
            .bindPopup('Точка А (старт)').addTo(map);
        } else {
          startMarker.setLatLng(latlng);
        }
        if (autoSwitch) setClickMode('dest');
      } else {
        if (!destMarker) {
          destMarker = L.circleMarker(latlng, { radius: 8, color: '#ef4444', fillColor: '#f87171', fillOpacity: 1 })
            .bindPopup('Точка Б (финиш)').addTo(map);
        } else {
          destMarker.setLatLng(latlng);
        }
        if (autoSwitch) setClickMode('start');
      }
    }

    function syncMarkersFromInputs() {
      const sLat = parseFloat(document.getElementById('start-lat').value);
      const sLon = parseFloat(document.getElementById('start-lon').value);
      const dLat = parseFloat(document.getElementById('dest-lat').value);
      const dLon = parseFloat(document.getElementById('dest-lon').value);
      if (!Number.isNaN(sLat) && !Number.isNaN(sLon)) setPoint('start', sLat, sLon, false);
      if (!Number.isNaN(dLat) && !Number.isNaN(dLon)) setPoint('dest', dLat, dLon, false);
    }

    map.on('click', (e) => {
      setPoint(clickMode, e.latlng.lat, e.latlng.lng, true);
    });

    async function loadPlaces() {
      const res = await fetch('/demo/search?query=&lang=ru');
      const data = await res.json();
      places = data.items || [];
      renderPlaceSelects(places);
      if (places.length >= 2) {
        const start = places[0].location;
        const dest = (places[6] || places[1]).location;
        setPoint('start', start.lat, start.lon, false);
        setPoint('dest', dest.lat, dest.lon, false);
        setClickMode('start');
      }
    }

    function renderPlaceSelects(list) {
      const sSel = document.getElementById('start-select');
      const dSel = document.getElementById('dest-select');
      sSel.innerHTML = '';
      dSel.innerHTML = '';
      list.forEach((p, idx) => {
        sSel.add(new Option(p.title, idx));
        dSel.add(new Option(p.title, idx));
      });
      if (list.length > 6) dSel.selectedIndex = 6;
    }

    function applyPreset(which) {
      const idx = Number(document.getElementById(`${which}-select`).value || 0);
      const loc = places[idx]?.location;
      if (loc) setPoint(which, loc.lat, loc.lon, false);
    }

    async function filterPlaces() {
      const q = document.getElementById('search-input').value;
      const res = await fetch(`/demo/search?query=${encodeURIComponent(q)}&lang=ru`);
      const data = await res.json();
      places = data.items || [];
      renderPlaceSelects(places);
    }

    async function loadHealthAndOverlays() {
      const hRes = await fetch('/demo/health');
      const h = await hRes.json();
      const fresh = h.dataSource?.freshness === 'FRESH';
      document.getElementById('status-box').innerHTML = `
        <div>Регион: <b>${h.region}</b></div>
        <span class="badge ${fresh ? 'fresh' : 'stale'}">${h.dataSource?.freshness || 'UNKNOWN'}</span>
      `;

      overlaysLayer.clearLayers();
      const tRes = await fetch('/demo/traffic');
      const t = await tRes.json();
      (t.segments || []).forEach(seg => {
        const coords = (seg.geometry || []).map(pt => [pt.lat, pt.lon]);
        let color = '#64748b';
        if (seg.coverage === 'FULL' && seg.speedKph != null) {
          color = seg.speedKph < 25 ? '#ef4444' : '#22c55e';
        }
        L.polyline(coords, { color, weight: 6, opacity: 0.85, dashArray: seg.coverage === 'NONE' ? '6,8' : null })
          .bindPopup(`Сегмент ${seg.segmentId}<br/>Покрытие: ${seg.coverage}<br/>Скорость: ${seg.speedKph ?? 'нет данных'} км/ч`)
          .addTo(overlaysLayer);
      });

      const eRes = await fetch('/demo/events');
      const e = await eRes.json();
      (e.events || []).forEach(ev => {
        const pt = ev.geometry?.[0];
        if (!pt) return;
        L.circleMarker([pt.lat, pt.lon], { radius: 8, color: '#f59e0b', fillColor: '#fbbf24', fillOpacity: 0.9 })
          .bindPopup(`<b>${ev.type}</b> (${ev.severity})<br/>${ev.description || ''}`)
          .addTo(overlaysLayer);
      });
    }

    async function setDataFreshness(mode) {
      await fetch(`/demo/traffic/${mode}`, { method: 'POST' });
      await loadHealthAndOverlays();
    }

    async function buildRoute() {
      const errBox = document.getElementById('error-box');
      errBox.textContent = '';

      const sLat = parseFloat(document.getElementById('start-lat').value);
      const sLon = parseFloat(document.getElementById('start-lon').value);
      const dLat = parseFloat(document.getElementById('dest-lat').value);
      const dLon = parseFloat(document.getElementById('dest-lon').value);

      if ([sLat, sLon, dLat, dLon].some(Number.isNaN)) {
        errBox.textContent = 'Укажи координаты обеих точек (кликом по карте, пресетом или в полях ввода).';
        return;
      }

      const res = await fetch('/demo/routes', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          start: { lat: sLat, lon: sLon },
          destination: { lat: dLat, lon: dLon },
          options: { alternativesCount: 0 }
        })
      });
      const data = await res.json();
      const route = data.routes?.[0];
      if (!route || !route.geometry?.length) {
        errBox.textContent = data.error?.message || 'Не удалось построить маршрут между этими точками.';
        return;
      }

      if (routeLayer) map.removeLayer(routeLayer);
      const latlngs = route.geometry.map(pt => [pt.lat, pt.lon]);
      routeLayer = L.polyline(latlngs, { color: '#38bdf8', weight: 5 }).addTo(map);
      map.fitBounds(routeLayer.getBounds(), { padding: [30, 30] });

      const km = (route.distanceMeters / 1000).toFixed(1);
      const mins = Math.round(route.durationSeconds / 60);
      const sumBox = document.getElementById('route-summary');
      sumBox.style.display = 'block';
      sumBox.innerHTML = `<b>Маршрут:</b> ${km} км • ~${mins} мин`;

      const manBox = document.getElementById('maneuvers');
      manBox.style.display = 'block';
      manBox.innerHTML = '<b>Шаги маршрута:</b>' + (route.maneuvers || []).map(m => `
        <div class="step">${m.instruction} <span style="color:#94a3b8;">(${Math.round(m.distanceToNextMeters)} м)</span></div>
      `).join('');
    }

    (async () => {
      await loadPlaces();
      await loadHealthAndOverlays();
    })();
  </script>
</body>
</html>
"""


@router.get("/", response_class=HTMLResponse)
async def index_page() -> HTMLResponse:
    return HTMLResponse(content=HTML_PAGE)
