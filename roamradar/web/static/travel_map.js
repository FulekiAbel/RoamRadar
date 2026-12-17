/**
 * RoamRadar — Travel Map
 * Unified 3D Globe (globe.gl) + 2D World Map (d3) with passport stats, flight log and country checklist.
 * Loaded after app.js; reuses its globals (escapeHtml, showToast, appOrigin) when available.
 */
(function () {
  'use strict';

  // ---------------------------------------------------------------------------
  // Constants
  // ---------------------------------------------------------------------------
  const COLORS = {
    lived: '#f59e0b',
    visited: '#10b981',
    wishlist: '#8b5cf6',
    land: '#1e293b',
    border: '#334155',
    ocean: '#0b1525',
    arcA: '#22d3ee',
    arcB: '#38bdf8',
    pin: '#e0f7ff',
  };
  const STATUS_LABEL = { lived: 'Lived in', visited: 'Visited', wishlist: 'Wishlist' };
  const WORLD_ATLAS_URL = 'https://cdn.jsdelivr.net/npm/world-atlas@2.0.2/countries-110m.json';
  const CONTINENTS = ['Europe', 'Asia', 'North America', 'South America', 'Africa', 'Oceania'];
  const CONTINENT_VIEWS = {
    Europe: { pov: { lat: 50, lng: 15, altitude: 1.3 }, box: [[-25, 34], [45, 71]] },
    Asia: { pov: { lat: 30, lng: 95, altitude: 2.0 }, box: [[25, -11], [150, 55]] },
    'North America': { pov: { lat: 42, lng: -100, altitude: 1.9 }, box: [[-168, 7], [-52, 72]] },
    'South America': { pov: { lat: -18, lng: -60, altitude: 1.7 }, box: [[-82, -56], [-34, 13]] },
    Africa: { pov: { lat: 3, lng: 20, altitude: 1.8 }, box: [[-18, -35], [52, 38]] },
    Oceania: { pov: { lat: -22, lng: 150, altitude: 1.7 }, box: [[110, -48], [180, 0]] },
  };
  const CONTINENT_ICONS = {
    Europe: 'fa-earth-europe', Asia: 'fa-earth-asia', 'North America': 'fa-earth-americas',
    'South America': 'fa-earth-americas', Africa: 'fa-earth-africa', Oceania: 'fa-earth-oceania',
  };
  const POPULAR_AIRLINES = [
    'Ryanair', 'Wizz Air', 'easyJet', 'Lufthansa', 'British Airways', 'Air France', 'KLM', 'Austrian',
    'SWISS', 'ITA Airways', 'Vueling', 'Eurowings', 'Iberia', 'Norwegian', 'TAP Air Portugal', 'SAS',
    'LOT Polish Airlines', 'Aegean Airlines', 'Transavia', 'Jet2', 'Aer Lingus', 'Finnair',
    'Turkish Airlines', 'Pegasus', 'airBaltic', 'Emirates', 'Qatar Airways', 'Etihad Airways',
    'Delta Air Lines', 'United Airlines', 'American Airlines', 'JetBlue', 'Southwest Airlines',
    'Air Canada', 'WestJet', 'Singapore Airlines', 'Cathay Pacific', 'Japan Airlines', 'ANA',
    'Korean Air', 'Qantas', 'Air New Zealand', 'LATAM', 'Avianca', 'Copa Airlines', 'Ethiopian Airlines',
    'EgyptAir', 'Royal Air Maroc', 'Air India', 'IndiGo', 'Thai Airways', 'Vietnam Airlines',
  ];
  const KM_PER_MI = 1.609344;

  // ---------------------------------------------------------------------------
  // State
  // ---------------------------------------------------------------------------
  const state = {
    summary: null,
    catalog: [],
    byCode: {},
    numericToCode: {},
    nameToCode: {},
    features: null,
    mode: localStorage.getItem('tm_mode') === '2d' ? '2d' : '3d',
    layers: { flights: true, wishlist: true, autoRotate: true },
    unit: localStorage.getItem('tm_unit') === 'mi' ? 'mi' : 'km',
    webgl: detectWebGL(),
    initialized: false,
    initPromise: null,
    visible: false,
    globe: null,
    hoverFeature: null,
    map2d: null,
    lowerTab: 'log',
    inspectorCode: null,
    busy: false,
    resizeObserver: null,
    modal: {
      open: false,
      editingId: null,
      roundTrip: false,
      selected: { origin: null, dest: null },
      suggestions: { origin: [], dest: [] },
      active: { origin: -1, dest: -1 },
      timers: {},
      seq: { origin: 0, dest: 0 },
    },
  };

  // ---------------------------------------------------------------------------
  // Generic helpers
  // ---------------------------------------------------------------------------
  function esc(val) {
    if (typeof window.escapeHtml === 'function') return window.escapeHtml(val);
    if (val === null || val === undefined) return '';
    return String(val).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }

  function toast(msg, isError = false) {
    if (typeof window.showToast === 'function') window.showToast(msg, isError);
    else console[isError ? 'warn' : 'log'](msg);
  }

  async function api(url, options = {}) {
    const opts = { ...options, headers: { 'Content-Type': 'application/json', ...(options.headers || {}) } };
    const res = await fetch(url, opts);
    let data = null;
    try { data = await res.json(); } catch (_) { data = null; }
    if (!res.ok) {
      let detail = data && data.detail;
      if (Array.isArray(detail)) detail = detail.map((d) => d.msg).join('; ');
      throw new Error(detail || `Request failed (${res.status})`);
    }
    return data;
  }

  function detectWebGL() {
    try {
      const canvas = document.createElement('canvas');
      return !!(window.WebGLRenderingContext && (canvas.getContext('webgl2') || canvas.getContext('webgl')));
    } catch (_) {
      return false;
    }
  }

  function normName(s) {
    return String(s || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/[^a-z0-9]/g, '');
  }

  function fmtNum(n, digits = 0) {
    return Number(n || 0).toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits });
  }

  function fmtDist(km, { unit = state.unit, approx = false } = {}) {
    const v = unit === 'mi' ? (km || 0) / KM_PER_MI : (km || 0);
    return `${approx ? '~' : ''}${fmtNum(v)} ${unit}`;
  }

  function fmtDate(iso, opts = { month: 'short', day: 'numeric', year: 'numeric' }) {
    if (!iso) return '';
    const [y, m, d] = iso.split('-').map(Number);
    return new Date(Date.UTC(y, m - 1, d)).toLocaleDateString('en-US', { ...opts, timeZone: 'UTC' });
  }

  function haversineKm(lat1, lon1, lat2, lon2) {
    const R = 6371.0088;
    const toRad = (x) => (x * Math.PI) / 180;
    const dphi = toRad(lat2 - lat1);
    const dlmb = toRad(lon2 - lon1);
    const h = Math.sin(dphi / 2) ** 2 + Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(dlmb / 2) ** 2;
    return 2 * R * Math.asin(Math.min(1, Math.sqrt(h)));
  }

  function hexToRgba(hex, alpha) {
    const h = hex.replace('#', '');
    const n = parseInt(h.length === 3 ? h.split('').map((c) => c + c).join('') : h, 16);
    return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${alpha})`;
  }

  function brighten(hex, k = 0.6) {
    if (window.d3 && d3.color) return d3.color(hex).brighter(k).formatHex();
    return hex;
  }

  function pluralize(n, word) {
    return `${fmtNum(n)} ${word}${Number(n) === 1 ? '' : 's'}`;
  }

  function $(id) { return document.getElementById(id); }

  // ---------------------------------------------------------------------------
  // Country data binding
  // ---------------------------------------------------------------------------
  function indexCatalog(list) {
    state.catalog = list || [];
    state.byCode = {};
    state.numericToCode = {};
    state.nameToCode = {};
    state.catalog.forEach((c) => {
      state.byCode[c.code] = c;
      if (c.iso_numeric) state.numericToCode[String(c.iso_numeric).padStart(3, '0')] = c.code;
      [c.name, ...(c.aliases || [])].forEach((n) => {
        const key = normName(n);
        if (key && !state.nameToCode[key]) state.nameToCode[key] = c.code;
      });
    });
  }

  /** Resolve a world-atlas feature to ISO alpha-2: padded numeric id first, then name-based fallback. */
  function resolveFeatureCode(f) {
    if (!f) return null;
    f.properties = f.properties || {};
    if (f.properties._code !== undefined) return f.properties._code;
    let code = null;
    const rawId = f.id;
    if (rawId !== undefined && rawId !== null && rawId !== '' && /^\d+$/.test(String(rawId))) {
      code = state.numericToCode[String(rawId).padStart(3, '0')] || null;
    }
    if (!code && f.properties.name) code = state.nameToCode[normName(f.properties.name)] || null;
    f.properties._code = code;
    return code;
  }

  function countryMeta(code) {
    return state.byCode[code] || { code, name: code, flag: '', continent: '', is_un_member: false };
  }

  function countryInfo(code) {
    return (state.summary && state.summary.countries && state.summary.countries[code]) || null;
  }

  function countryStatus(code) {
    const info = countryInfo(code);
    return info ? info.status : null;
  }

  function effectiveStatus(code) {
    const s = countryStatus(code);
    if (s === 'wishlist' && !state.layers.wishlist) return null;
    return s;
  }

  function statusColor(status) {
    return COLORS[status] || COLORS.land;
  }

  function countryTooltipHtml(code, fallbackName) {
    const meta = code ? countryMeta(code) : { name: fallbackName, flag: '' };
    const info = code ? countryInfo(code) : null;
    const parts = [];
    parts.push(info && info.status ? STATUS_LABEL[info.status] : 'Not visited');
    if (info && info.flight_count) parts.push(pluralize(info.flight_count, 'flight'));
    const dot = info && info.status ? `<span style="display:inline-block;width:7px;height:7px;border-radius:2px;background:${statusColor(info.status)};margin-right:5px"></span>` : '';
    return `<div class="tm-tip">${esc(meta.flag || '')} <b>${esc(meta.name || fallbackName || 'Unknown')}</b> <span class="tm-sub">· ${dot}${esc(parts.join(' · '))}</span></div>`;
  }

  function routeLabel(r) {
    return r.label || `${r.from.iata} ⇄ ${r.to.iata}`;
  }

  function routeTooltipHtml(r) {
    const airlines = (r.airlines || []).slice(0, 3).join(', ');
    return `<div class="tm-tip"><b>${esc(routeLabel(r))}</b> <span class="tm-sub">· ${pluralize(r.legs, 'flight')} · ${esc(fmtDist(r.distance_km))}</span>
      <div class="tm-sub">${esc(r.from.flag)} ${esc(r.from.city)} — ${esc(r.to.flag)} ${esc(r.to.city)}${airlines ? ' · ' + esc(airlines) : ''}</div></div>`;
  }

  function airportTooltipHtml(a) {
    return `<div class="tm-tip">${esc(a.flag)} <b>${esc(a.iata)}</b> · ${esc(a.city || '')}
      <div class="tm-sub">${esc(a.name || '')} · ${pluralize(a.legs || 0, 'flight')}</div></div>`;
  }

  // ---------------------------------------------------------------------------
  // Data loading
  // ---------------------------------------------------------------------------
  let atlasCache = null;
  async function fetchAtlas() {
    if (atlasCache) return atlasCache;
    const res = await fetch(WORLD_ATLAS_URL);
    if (!res.ok) throw new Error(`World atlas download failed (${res.status})`);
    atlasCache = await res.json();
    return atlasCache;
  }

  async function loadSummary() {
    const data = await api('/api/travel/summary');
    applySummary(data);
    return data;
  }

  function applySummary(summary) {
    if (!summary) return;
    state.summary = summary;
    updateBadge();
    if (state.initialized) refreshAll();
  }

  function updateBadge() {
    const badge = $('tabTravelBadge');
    if (!badge || !state.summary) return;
    const n = state.summary.stats.visited_countries_count;
    badge.textContent = n;
    badge.className = n > 0
      ? 'px-1.5 py-0.2 text-[10px] rounded-full bg-emerald-950/80 text-emerald-300'
      : 'px-1.5 py-0.2 text-[10px] rounded-full bg-slate-900 text-slate-500';
  }

  function refreshAll() {
    refreshGlobe();
    refreshMap2d();
    renderStats();
    renderFlightLog();
    renderCountryChecklist();
    renderInspector();
    updateLayerButtons();
  }

  // ---------------------------------------------------------------------------
  // Lazy initialization
  // ---------------------------------------------------------------------------
  function showLoading(text, isError = false, withRetry = false) {
    const el = $('travelLoading');
    if (!el) return;
    el.classList.remove('hidden');
    el.innerHTML = isError
      ? `<i class="fa-solid fa-triangle-exclamation text-2xl text-amber-400 mb-2"></i>
         <span class="max-w-xs text-center">${esc(text)}</span>
         ${withRetry ? '<button onclick="TravelMap.retryInit()" class="mt-3 px-3 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 pointer-events-auto">Retry</button>' : ''}`
      : `<i class="fa-solid fa-earth-americas fa-spin text-2xl text-cyan-500 mb-2"></i><span>${esc(text)}</span>`;
  }

  function hideLoading() {
    const el = $('travelLoading');
    if (el) el.classList.add('hidden');
  }

  function ensureInit() {
    if (state.initPromise) return state.initPromise;
    state.initPromise = (async () => {
      showLoading('Loading world map…');
      try {
        const [catalog] = await Promise.all([
          state.catalog.length ? Promise.resolve(state.catalog) : api('/api/travel/countries/catalog'),
          state.summary ? Promise.resolve(state.summary) : loadSummary(),
        ]);
        indexCatalog(catalog);
        // Stats & lists don't depend on the map libraries: render them right away
        state.initialized = true;
        renderStats();
        renderFlightLog();
        renderCountryChecklist();
        populateAirlineDatalist();

        if (!window.d3 || !window.topojson) throw new Error('Map libraries failed to load (are you offline?)');
        const topo = await fetchAtlas();
        state.features = topojson.feature(topo, topo.objects.countries).features;
        state.features.forEach(resolveFeatureCode);

        if (!state.webgl || typeof window.Globe === 'undefined') {
          state.webgl = false;
          state.mode = '2d';
        }
        setupResizeObserver();
        hideLoading();
        applyMode();
      } catch (err) {
        console.error('Travel Map init failed:', err);
        state.initPromise = null;
        showLoading(err.message || 'Could not load the world map.', true, true);
      }
    })();
    return state.initPromise;
  }

  function retryInit() {
    state.initPromise = null;
    ensureInit();
  }

  function setupResizeObserver() {
    if (state.resizeObserver || typeof ResizeObserver === 'undefined') {
      if (!state.resizeObserver) window.addEventListener('resize', resizeViews);
      return;
    }
    let raf = null;
    state.resizeObserver = new ResizeObserver(() => {
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(resizeViews);
    });
    state.resizeObserver.observe($('travelCanvas'));
  }

  function resizeViews() {
    const canvas = $('travelCanvas');
    if (!canvas) return;
    const w = canvas.clientWidth;
    const h = canvas.clientHeight;
    if (!w || !h) return; // hidden panel: never collapse views to 0x0
    if (state.globe && state.mode === '3d') state.globe.width(w).height(h);
    if (state.map2d && state.mode === '2d') layoutMap2d();
  }

  // ---------------------------------------------------------------------------
  // Mode & layer controls
  // ---------------------------------------------------------------------------
  function setMode(mode) {
    if (mode === '3d' && !state.webgl) {
      toast('3D globe needs WebGL — showing the 2D map instead', true);
      mode = '2d';
    }
    state.mode = mode;
    localStorage.setItem('tm_mode', mode);
    if (state.features) applyMode();
    else updateModeButtons();
  }

  function applyMode() {
    const globeEl = $('travelGlobe');
    const mapEl = $('travelMap2d');
    const zoomEl = $('travelZoomControls');
    globeEl.classList.toggle('hidden', state.mode !== '3d');
    mapEl.classList.toggle('hidden', state.mode !== '2d');
    zoomEl.classList.toggle('hidden', state.mode !== '2d');
    zoomEl.classList.toggle('flex', state.mode === '2d');
    hideTooltip();

    if (state.mode === '3d') {
      if (!initGlobe()) {
        state.mode = '2d';
        return applyMode();
      }
      resizeViews();
      if (state.visible && state.globe.resumeAnimation) state.globe.resumeAnimation();
      refreshGlobe();
    } else {
      if (state.globe && state.globe.pauseAnimation) state.globe.pauseAnimation();
      initMap2d();
      layoutMap2d();
      refreshMap2d();
    }
    updateModeButtons();
    updateLayerButtons();
  }

  function updateModeButtons() {
    const on = 'px-2.5 py-1 rounded-md font-semibold transition bg-cyan-600 text-white shadow';
    const off = 'px-2.5 py-1 rounded-md font-semibold transition text-slate-400 hover:text-white';
    const b3 = $('travelMode3d');
    const b2 = $('travelMode2d');
    if (!b3 || !b2) return;
    b3.className = state.mode === '3d' ? on : off;
    b2.className = state.mode === '2d' ? on : off;
    if (!state.webgl) {
      b3.className = off + ' opacity-40 cursor-not-allowed';
      b3.title = 'WebGL is not available in this browser';
    }
  }

  function updateLayerButtons() {
    const on = 'px-2.5 py-1 rounded-lg border backdrop-blur transition border-cyan-700/70 bg-cyan-950/70 text-cyan-200';
    const off = 'px-2.5 py-1 rounded-lg border backdrop-blur transition border-slate-800 bg-slate-950/80 text-slate-500 hover:text-slate-300';
    const map = { flights: 'travelLayerFlights', wishlist: 'travelLayerWishlist', autoRotate: 'travelLayerRotate' };
    Object.entries(map).forEach(([key, id]) => {
      const el = $(id);
      if (!el) return;
      el.className = state.layers[key] ? on : off;
      if (key === 'autoRotate') el.classList.toggle('hidden', state.mode !== '3d');
    });
  }

  function toggleLayer(key) {
    state.layers[key] = !state.layers[key];
    updateLayerButtons();
    if (key === 'autoRotate') {
      if (state.globe) state.globe.controls().autoRotate = state.layers.autoRotate;
      return;
    }
    refreshGlobe();
    refreshMap2d();
  }

  function stopAutoRotate() {
    if (!state.layers.autoRotate) return;
    state.layers.autoRotate = false;
    if (state.globe) state.globe.controls().autoRotate = false;
    updateLayerButtons();
  }

  function defaultPov() {
    const top = state.summary && state.summary.airports && state.summary.airports[0];
    if (top && top.lat !== null) return { lat: Math.max(-50, Math.min(60, top.lat - 8)), lng: top.lon, altitude: 2.2 };
    return { lat: 35, lng: 15, altitude: 2.3 };
  }

  function resetView() {
    if (state.mode === '3d' && state.globe) {
      state.globe.pointOfView(defaultPov(), 900);
    } else if (state.map2d) {
      state.map2d.svg.transition().duration(650).call(state.map2d.zoom.transform, d3.zoomIdentity);
    }
  }

  function scrollCanvasIntoView() {
    const el = $('travelCanvas');
    if (!el) return;
    const r = el.getBoundingClientRect();
    if (r.top < 60 || r.bottom > window.innerHeight) el.scrollIntoView({ behavior: 'smooth', block: 'center' });
  }

  // ---------------------------------------------------------------------------
  // 3D Globe (globe.gl)
  // ---------------------------------------------------------------------------
  function polyCapColor(f) {
    const code = resolveFeatureCode(f);
    const base = statusColor(effectiveStatus(code));
    return f === state.hoverFeature ? brighten(base, 0.7) : base;
  }

  function polySideColor(f) {
    const s = effectiveStatus(resolveFeatureCode(f));
    return s ? hexToRgba(statusColor(s), 0.35) : 'rgba(15, 23, 42, 0.55)';
  }

  function polyAltitude(f) {
    if (f === state.hoverFeature) return 0.035;
    const s = effectiveStatus(resolveFeatureCode(f));
    if (s === 'lived') return 0.022;
    if (s === 'visited') return 0.017;
    if (s === 'wishlist') return 0.012;
    return 0.006;
  }

  function initGlobe() {
    if (state.globe) return true;
    if (!state.webgl || typeof window.Globe === 'undefined') return false;
    const el = $('travelGlobe');
    let g = null;
    try {
      const candidate = new window.Globe(el, { animateIn: true });
      g = candidate && typeof candidate.width === 'function' ? candidate : window.Globe({ animateIn: true })(el);
    } catch (_) {
      try {
        g = window.Globe({ animateIn: true })(el);
      } catch (err) {
        console.warn('WebGL globe failed to start, falling back to 2D map:', err);
        state.webgl = false;
        updateModeButtons();
        return false;
      }
    }

    const canvas = $('travelCanvas');
    g.width(canvas.clientWidth || 800)
      .height(canvas.clientHeight || 520)
      .backgroundColor('#020617')
      .showAtmosphere(true)
      .atmosphereColor('#06b6d4')
      .atmosphereAltitude(0.2)
      .showGraticules(true)
      // Countries
      .polygonsData(state.features)
      .polygonCapColor(polyCapColor)
      .polygonSideColor(polySideColor)
      .polygonStrokeColor(() => COLORS.border)
      .polygonAltitude(polyAltitude)
      .polygonsTransitionDuration(300)
      .polygonLabel((f) => countryTooltipHtml(resolveFeatureCode(f), f.properties && f.properties.name))
      .onPolygonHover((f) => {
        state.hoverFeature = f || null;
        el.style.cursor = f ? 'pointer' : 'grab';
        g.polygonCapColor(polyCapColor).polygonAltitude(polyAltitude);
      })
      .onPolygonClick((f) => {
        const code = resolveFeatureCode(f);
        if (code) openInspector(code);
        else toast(`${(f.properties && f.properties.name) || 'This region'} is not in the country catalog`, true);
      })
      .onGlobeClick(() => closeInspector())
      // Flight arcs
      .arcStartLat((r) => r.from.lat)
      .arcStartLng((r) => r.from.lon)
      .arcEndLat((r) => r.to.lat)
      .arcEndLng((r) => r.to.lon)
      .arcColor((r) => {
        const a = Math.min(1, 0.6 + 0.1 * r.legs);
        return [hexToRgba(COLORS.arcA, a), hexToRgba(COLORS.arcB, a)];
      })
      .arcStroke((r) => Math.min(1.3, 0.35 + 0.14 * (r.legs - 1)))
      .arcAltitudeAutoScale(0.42)
      .arcDashLength(0.5)
      .arcDashGap(0.18)
      .arcDashInitialGap(() => Math.random())
      .arcDashAnimateTime((r) => 1800 + Math.min(3500, r.distance_km * 0.35))
      .arcsTransitionDuration(600)
      .arcLabel((r) => routeTooltipHtml(r))
      .onArcClick((r) => focusRoute(r))
      // Airport pins
      .pointLat((a) => a.lat)
      .pointLng((a) => a.lon)
      .pointColor(() => COLORS.pin)
      .pointAltitude(0.014)
      .pointRadius((a) => 0.2 + Math.min(0.3, (a.legs || 1) * 0.03))
      .pointResolution(16)
      .pointsMerge(false)
      .pointLabel((a) => airportTooltipHtml(a))
      .onPointClick((a) => focusAirport(a))
      // Glow rings around airports
      .ringLat((a) => a.lat)
      .ringLng((a) => a.lon)
      .ringColor(() => (t) => `rgba(34, 211, 238, ${Math.max(0, 0.85 - t)})`)
      .ringMaxRadius(1.8)
      .ringPropagationSpeed(1.4)
      .ringRepeatPeriod(1700);

    try {
      const mat = g.globeMaterial();
      if (mat && mat.color) mat.color.set('#0a1830');
      if (mat && mat.emissive) { mat.emissive.set('#06142a'); mat.emissiveIntensity = 0.55; }
      if (mat && 'shininess' in mat) mat.shininess = 12;
    } catch (_) { /* cosmetic only */ }

    const controls = g.controls();
    controls.autoRotate = state.layers.autoRotate;
    controls.autoRotateSpeed = 0.45;
    g.pointOfView(defaultPov(), 0);

    state.globe = g;
    refreshGlobe();
    return true;
  }

  function refreshGlobe() {
    const g = state.globe;
    if (!g || !state.summary) return;
    const flightsOn = state.layers.flights;
    g.polygonCapColor(polyCapColor)
      .polygonSideColor(polySideColor)
      .polygonAltitude(polyAltitude)
      .arcsData(flightsOn ? state.summary.routes.filter((r) => r.from.lat !== null && r.to.lat !== null) : [])
      .pointsData(flightsOn ? state.summary.airports.filter((a) => a.lat !== null) : [])
      .ringsData(flightsOn ? state.summary.airports.filter((a) => a.lat !== null).slice(0, 60) : []);
    g.controls().autoRotate = state.layers.autoRotate;
  }

  // ---------------------------------------------------------------------------
  // 2D World Map (d3)
  // ---------------------------------------------------------------------------
  function routeLine(r) {
    return { type: 'LineString', coordinates: [[r.from.lon, r.from.lat], [r.to.lon, r.to.lat]] };
  }

  function airportRadius(a) {
    return 2.4 + Math.min(2.2, (a.legs || 1) * 0.25);
  }

  function initMap2d() {
    if (state.map2d) return;
    const el = $('travelMap2d');
    const svg = d3.select(el).append('svg').attr('role', 'img').attr('aria-label', 'World map of visited countries');
    const defs = svg.append('defs');
    const glow = defs.append('filter').attr('id', 'tmGlow').attr('x', '-50%').attr('y', '-50%').attr('width', '200%').attr('height', '200%');
    glow.append('feGaussianBlur').attr('stdDeviation', 2.4).attr('result', 'blur');
    const merge = glow.append('feMerge');
    merge.append('feMergeNode').attr('in', 'blur');
    merge.append('feMergeNode').attr('in', 'SourceGraphic');

    const root = svg.append('g');
    const m = {
      el,
      svg,
      root,
      sphere: root.append('path'),
      graticule: root.append('path'),
      gCountries: root.append('g'),
      gArcs: root.append('g'),
      gAirports: root.append('g'),
      projection: d3.geoNaturalEarth1(),
      path: null,
      width: 0,
      height: 0,
      k: 1,
    };
    m.zoom = d3.zoom()
      .scaleExtent([1, 14])
      .on('zoom', (ev) => {
        m.root.attr('transform', ev.transform);
        m.k = ev.transform.k;
        m.gAirports.selectAll('circle').attr('r', (a) => airportRadius(a) / Math.sqrt(m.k));
        hideTooltip();
      });
    svg.call(m.zoom);
    svg.on('click', (ev) => {
      if (ev.target === svg.node() || ev.target === m.sphere.node() || ev.target === m.graticule.node()) closeInspector();
    });
    state.map2d = m;
  }

  function layoutMap2d() {
    const m = state.map2d;
    if (!m) return;
    const w = m.el.clientWidth;
    const h = m.el.clientHeight;
    if (!w || !h) return;
    if (w === m.width && h === m.height && m.path) return;
    m.width = w;
    m.height = h;
    m.svg.attr('viewBox', `0 0 ${w} ${h}`);
    m.projection.fitExtent([[12, 52], [w - 12, h - 12]], { type: 'Sphere' });
    m.path = d3.geoPath(m.projection);
    m.zoom.extent([[0, 0], [w, h]]).translateExtent([[-w * 0.1, -h * 0.1], [w * 1.1, h * 1.1]]);

    m.sphere.datum({ type: 'Sphere' }).attr('d', m.path).attr('fill', COLORS.ocean).attr('stroke', '#1e293b');
    m.graticule.datum(d3.geoGraticule10()).attr('d', m.path)
      .attr('fill', 'none').attr('stroke', 'rgba(51, 65, 85, 0.28)').attr('stroke-width', 0.5)
      .attr('vector-effect', 'non-scaling-stroke');

    m.gCountries.selectAll('path')
      .data(state.features)
      .join('path')
      .attr('class', 'tm-country')
      .attr('d', m.path)
      .attr('stroke', COLORS.border)
      .attr('stroke-width', 0.6)
      .attr('vector-effect', 'non-scaling-stroke')
      .style('cursor', 'pointer')
      .on('mousemove', (ev, f) => showTooltip(ev, countryTooltipHtml(resolveFeatureCode(f), f.properties.name)))
      .on('mouseleave', hideTooltip)
      .on('click', (ev, f) => {
        ev.stopPropagation();
        const code = resolveFeatureCode(f);
        if (code) openInspector(code);
        else toast(`${f.properties.name || 'This region'} is not in the country catalog`, true);
      });

    refreshMap2d();
  }

  function refreshMap2d() {
    const m = state.map2d;
    if (!m || !m.path || !state.summary) return;

    m.gCountries.selectAll('path').attr('fill', (f) => statusColor(effectiveStatus(resolveFeatureCode(f))));

    const routes = state.layers.flights ? state.summary.routes.filter((r) => r.from.lat !== null && r.to.lat !== null) : [];
    const arcs = m.gArcs.selectAll('g.tm-arc')
      .data(routes, (r) => r.key)
      .join((enter) => {
        const g = enter.append('g').attr('class', 'tm-arc');
        g.append('path').attr('class', 'glow');
        g.append('path').attr('class', 'line');
        g.append('path').attr('class', 'hit');
        return g;
      });
    arcs.select('path.glow')
      .attr('d', (r) => m.path(routeLine(r)))
      .attr('fill', 'none')
      .attr('stroke', COLORS.arcA)
      .attr('stroke-opacity', 0.35)
      .attr('stroke-width', (r) => 2.5 + Math.min(3, r.legs * 0.5))
      .attr('stroke-linecap', 'round')
      .attr('filter', 'url(#tmGlow)')
      .attr('vector-effect', 'non-scaling-stroke')
      .style('pointer-events', 'none');
    arcs.select('path.line')
      .attr('d', (r) => m.path(routeLine(r)))
      .attr('class', 'line tm-arc-anim')
      .attr('fill', 'none')
      .attr('stroke', COLORS.arcB)
      .attr('stroke-width', (r) => 1.2 + Math.min(2, r.legs * 0.3))
      .attr('stroke-linecap', 'round')
      .attr('vector-effect', 'non-scaling-stroke')
      .style('pointer-events', 'none');
    arcs.select('path.hit')
      .attr('d', (r) => m.path(routeLine(r)))
      .attr('fill', 'none')
      .attr('stroke', 'transparent')
      .attr('stroke-width', 10)
      .attr('vector-effect', 'non-scaling-stroke')
      .style('cursor', 'pointer')
      .on('mousemove', (ev, r) => showTooltip(ev, routeTooltipHtml(r)))
      .on('mouseleave', hideTooltip)
      .on('click', (ev, r) => { ev.stopPropagation(); focusRoute(r); });

    const airports = state.layers.flights ? state.summary.airports.filter((a) => a.lat !== null) : [];
    m.gAirports.selectAll('circle')
      .data(airports, (a) => a.iata)
      .join('circle')
      .attr('cx', (a) => m.projection([a.lon, a.lat])[0])
      .attr('cy', (a) => m.projection([a.lon, a.lat])[1])
      .attr('r', (a) => airportRadius(a) / Math.sqrt(m.k))
      .attr('fill', COLORS.pin)
      .attr('stroke', COLORS.arcA)
      .attr('stroke-width', 1.2)
      .attr('vector-effect', 'non-scaling-stroke')
      .attr('filter', 'url(#tmGlow)')
      .style('cursor', 'pointer')
      .on('mousemove', (ev, a) => showTooltip(ev, airportTooltipHtml(a)))
      .on('mouseleave', hideTooltip)
      .on('click', (ev, a) => { ev.stopPropagation(); focusAirport(a); });
  }

  function zoomBy(factor) {
    const m = state.map2d;
    if (!m) return;
    m.svg.transition().duration(350).call(m.zoom.scaleBy, factor);
  }

  function zoomToBounds2d(bounds, maxK = 8) {
    const m = state.map2d;
    if (!m || !bounds) return;
    const [[x0, y0], [x1, y1]] = bounds;
    const dx = Math.max(x1 - x0, 24);
    const dy = Math.max(y1 - y0, 24);
    const k = Math.max(1, Math.min(maxK, 0.82 / Math.max(dx / m.width, dy / (m.height - 70))));
    const cx = (x0 + x1) / 2;
    const cy = (y0 + y1) / 2;
    const t = d3.zoomIdentity.translate(m.width / 2, m.height / 2 + 22).scale(k).translate(-cx, -cy);
    m.svg.transition().duration(750).call(m.zoom.transform, t);
  }

  function showTooltip(ev, html) {
    const tip = $('travelTooltip');
    const canvas = $('travelCanvas');
    if (!tip || !canvas) return;
    tip.innerHTML = html;
    tip.classList.remove('hidden');
    const rect = canvas.getBoundingClientRect();
    let x = ev.clientX - rect.left + 14;
    let y = ev.clientY - rect.top + 14;
    const tw = tip.offsetWidth;
    const th = tip.offsetHeight;
    if (x + tw > rect.width - 8) x = ev.clientX - rect.left - tw - 14;
    if (y + th > rect.height - 8) y = ev.clientY - rect.top - th - 14;
    tip.style.left = `${Math.max(4, x)}px`;
    tip.style.top = `${Math.max(4, y)}px`;
  }

  function hideTooltip() {
    const tip = $('travelTooltip');
    if (tip) tip.classList.add('hidden');
  }

  // ---------------------------------------------------------------------------
  // Camera focus (works in both modes)
  // ---------------------------------------------------------------------------
  function focusRoute(r) {
    if (!r || r.from.lat === null || r.to.lat === null) return;
    scrollCanvasIntoView();
    if (state.mode === '3d' && state.globe) {
      stopAutoRotate();
      const a = [r.from.lon, r.from.lat];
      const b = [r.to.lon, r.to.lat];
      const mid = window.d3 ? d3.geoInterpolate(a, b)(0.5) : [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
      const radians = window.d3 ? d3.geoDistance(a, b) : (r.distance_km / 6371);
      state.globe.pointOfView({ lat: mid[1], lng: mid[0], altitude: Math.max(0.7, Math.min(2.8, 0.55 + radians * 1.5)) }, 1200);
    } else if (state.map2d && state.map2d.path) {
      zoomToBounds2d(state.map2d.path.bounds(routeLine(r)), 7);
    }
  }

  function focusAirport(a) {
    if (!a || a.lat === null) return;
    scrollCanvasIntoView();
    if (state.mode === '3d' && state.globe) {
      stopAutoRotate();
      state.globe.pointOfView({ lat: a.lat, lng: a.lon, altitude: 0.9 }, 1100);
    } else if (state.map2d && state.map2d.path) {
      const [x, y] = state.map2d.projection([a.lon, a.lat]);
      zoomToBounds2d([[x - 30, y - 30], [x + 30, y + 30]], 6);
    }
  }

  function focusFlight(id) {
    const f = (state.summary.flights || []).find((x) => x.id === id);
    if (!f) return;
    const [a, b] = [f.origin, f.destination].sort((p, q) => (p.iata < q.iata ? -1 : 1));
    const route = state.summary.routes.find((r) => r.key === `${a.iata}-${b.iata}`) || { from: f.origin, to: f.destination, distance_km: f.distance_km };
    focusRoute(route);
  }

  function focusContinent(name) {
    const view = CONTINENT_VIEWS[name];
    if (!view) return;
    scrollCanvasIntoView();
    if (state.mode === '3d' && state.globe) {
      stopAutoRotate();
      state.globe.pointOfView(view.pov, 1200);
    } else if (state.map2d && state.map2d.path) {
      const [[w, s], [e, n]] = view.box;
      const pts = [];
      for (let i = 0; i <= 4; i++) {
        const lon = w + ((e - w) * i) / 4;
        pts.push([lon, s], [lon, n]);
      }
      pts.push([w, (s + n) / 2], [e, (s + n) / 2]);
      zoomToBounds2d(state.map2d.path.bounds({ type: 'MultiPoint', coordinates: pts }), 6);
    }
  }

  // ---------------------------------------------------------------------------
  // Country inspector popover
  // ---------------------------------------------------------------------------
  function openInspector(code) {
    state.inspectorCode = code;
    renderInspector();
  }

  function closeInspector() {
    state.inspectorCode = null;
    const el = $('travelInspector');
    if (el) el.classList.add('hidden');
  }

  function flightsTouching(code) {
    return (state.summary ? state.summary.flights : []).filter(
      (f) => f.origin.country_code === code || f.destination.country_code === code,
    );
  }

  function statusButtonsHtml(code, current, size = 'md') {
    const opts = [
      ['visited', 'Visited', 'fa-check'],
      ['lived', 'Lived in', 'fa-house'],
      ['wishlist', 'Wishlist', 'fa-star'],
      ['none', 'Clear', 'fa-xmark'],
    ];
    const pad = size === 'sm' ? 'px-2 py-1 text-[11px]' : 'px-2 py-1.5';
    return opts.map(([value, label, icon]) => {
      const active = value === 'none' ? false : current === value;
      const color = COLORS[value];
      const style = active ? `style="background:${hexToRgba(color, 0.22)};border-color:${hexToRgba(color, 0.7)};color:${brighten(color, 0.5)}"` : '';
      const cls = active
        ? `${pad} rounded-lg border font-semibold transition`
        : `${pad} rounded-lg border border-slate-700 bg-slate-800/70 text-slate-300 hover:text-white hover:border-slate-500 transition`;
      const disabled = value === 'none' && !current ? 'disabled' : '';
      return `<button type="button" ${disabled} onclick="TravelMap.setCountryStatus('${code}', '${value}')" class="${cls} disabled:opacity-40 disabled:cursor-not-allowed" ${style} title="${label}">
        <i class="fa-solid ${icon} mr-1 text-[10px]"></i>${label}</button>`;
    }).join('');
  }

  function renderInspector() {
    const el = $('travelInspector');
    const code = state.inspectorCode;
    if (!el) return;
    if (!code) { el.classList.add('hidden'); return; }
    const meta = countryMeta(code);
    const info = countryInfo(code);
    const status = info && info.status;
    const flights = flightsTouching(code);
    const flightCount = (info && info.flight_count) || 0;

    let statusLine;
    if (status) {
      statusLine = `<span class="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[11px] font-semibold" style="background:${hexToRgba(statusColor(status), 0.18)};color:${brighten(statusColor(status), 0.5)}">
        <span class="w-1.5 h-1.5 rounded-full" style="background:${statusColor(status)}"></span>${STATUS_LABEL[status]}</span>
        <span class="text-slate-500 text-[11px]">${info.source === 'auto_flight' ? 'auto-marked from flights' : 'marked manually'}</span>`;
    } else {
      statusLine = '<span class="text-slate-400 text-[11px]">Not on your map yet</span>';
    }

    const flightItems = flights.slice(0, 4).map((f) => `
      <button type="button" onclick="TravelMap.focusFlight(${f.id})" class="w-full flex items-center justify-between gap-2 px-2 py-1.5 rounded-lg hover:bg-slate-800/80 text-left">
        <span class="font-semibold text-slate-200">${esc(f.origin_iata)} ${f.is_round_trip ? '⇄' : '→'} ${esc(f.destination_iata)}</span>
        <span class="text-slate-500 text-[11px] truncate">${f.flight_date ? esc(fmtDate(f.flight_date, { month: 'short', year: 'numeric' })) : esc(fmtDist(f.distance_km))}</span>
      </button>`).join('');

    el.innerHTML = `
      <div class="flex items-start justify-between gap-2">
        <div class="flex items-center gap-2.5 min-w-0">
          <span class="text-3xl leading-none">${esc(meta.flag || '🏳️')}</span>
          <div class="min-w-0">
            <div class="text-sm font-bold text-white truncate">${esc(meta.name)}</div>
            <div class="text-[11px] text-slate-400">${esc(meta.continent || '')}${meta.is_un_member ? '' : ' · Territory'}</div>
          </div>
        </div>
        <button onclick="TravelMap.closeInspector()" class="text-slate-500 hover:text-white p-1 -mr-1 -mt-1" title="Close"><i class="fa-solid fa-xmark"></i></button>
      </div>
      <div class="mt-2.5 flex flex-wrap items-center gap-2">${statusLine}</div>
      ${flightCount ? `<div class="mt-1.5 text-[11px] text-cyan-300"><i class="fa-solid fa-plane mr-1"></i>Via ${pluralize(flightCount, 'flight')}${!status ? ' — cleared manually' : ''}</div>` : ''}
      <div class="mt-3 grid grid-cols-2 gap-1.5">${statusButtonsHtml(code, status)}</div>
      ${flights.length ? `<div class="mt-3 pt-2.5 border-t border-slate-800">
          <div class="text-[11px] uppercase tracking-wide text-slate-500 font-semibold mb-1">Logged flights</div>
          <div class="space-y-0.5">${flightItems}</div>
          ${flights.length > 4 ? `<div class="text-[11px] text-slate-500 px-2 pt-1">+${flights.length - 4} more in the Flight Log</div>` : ''}
        </div>` : ''}
      ${status === 'wishlist' ? `<button type="button" onclick="if (typeof openWishlistDeals === 'function') openWishlistDeals()" class="mt-2.5 w-full py-1.5 rounded-lg bg-violet-600/25 hover:bg-violet-600/40 text-violet-200 border border-violet-500/40 font-semibold transition">
        <i class="fa-solid fa-star mr-1 text-[10px]"></i>View Wishlist Flights
      </button>` : ''}
      <button type="button" onclick="TravelMap.logFlightForCountry('${code}')" class="mt-2 w-full py-1.5 rounded-lg bg-cyan-600/20 hover:bg-cyan-600/35 text-cyan-200 border border-cyan-500/30 font-semibold transition">
        <i class="fa-solid fa-plus mr-1 text-[10px]"></i>Log flight to/from here
      </button>`;
    el.classList.remove('hidden');
  }

  async function setCountryStatus(code, status) {
    if (state.busy) return;
    state.busy = true;
    const prevInfo = countryInfo(code);
    try {
      const res = await api(`/api/travel/countries/${encodeURIComponent(code)}`, {
        method: 'PUT',
        body: JSON.stringify({ status: status === 'none' ? null : status }),
      });
      applySummary(res.summary);
      if (typeof window.onTravelWishlistChanged === 'function') window.onTravelWishlistChanged();
      const meta = countryMeta(code);
      if (status === 'none') {
        const fc = prevInfo && prevInfo.flight_count;
        toast(fc ? `${meta.flag} ${meta.name} cleared — it still has ${pluralize(fc, 'logged flight')}` : `${meta.flag} ${meta.name} cleared`);
      } else {
        toast(`${meta.flag} ${meta.name} marked as ${STATUS_LABEL[status]}`);
      }
    } catch (err) {
      toast(err.message || 'Could not update country', true);
    } finally {
      state.busy = false;
    }
  }

  function logFlightForCountry(code) {
    const meta = countryMeta(code);
    openFlightModal({ destQuery: meta.name });
  }

  // ---------------------------------------------------------------------------
  // Passport stats, continents & highlights
  // ---------------------------------------------------------------------------
  function kpiCard(icon, iconColor, label, body) {
    return `<div class="bg-slate-900/70 border border-slate-800 rounded-xl p-4 flex flex-col gap-1.5 min-w-0">
      <div class="flex items-center justify-between text-[11px] uppercase tracking-wide text-slate-500 font-semibold">
        <span>${label}</span><i class="fa-solid ${icon} ${iconColor}"></i>
      </div>${body}</div>`;
  }

  function renderStats() {
    if (!state.summary) return;
    const s = state.summary.stats;

    const unitToggle = ['km', 'mi'].map((u) => `<button onclick="TravelMap.setUnit('${u}')" class="px-1.5 py-0.5 rounded ${state.unit === u ? 'bg-slate-700 text-white' : 'text-slate-500 hover:text-slate-300'}">${u}</button>`).join('');

    $('travelKpis').innerHTML = [
      kpiCard('fa-passport', 'text-emerald-400', 'Countries visited', `
        <div class="flex items-baseline gap-1.5"><span class="text-2xl font-bold text-white">${s.visited_countries_count}</span><span class="text-sm text-slate-500">/ ${s.total_un_countries}</span></div>
        <div class="text-xs text-emerald-300 font-medium">${s.world_percentage.toFixed(1)}% of the world</div>
        <div class="h-1.5 rounded-full bg-slate-800 overflow-hidden"><div class="h-full rounded-full" style="width:${Math.min(100, s.world_percentage)}%;background:linear-gradient(90deg,#10b981,#22d3ee)"></div></div>
        <div class="flex flex-wrap gap-1.5 text-[10px] mt-0.5">
          <span class="px-1.5 py-0.5 rounded-full bg-amber-950/60 text-amber-300 border border-amber-800/40">Lived ${s.lived_count}</span>
          <span class="px-1.5 py-0.5 rounded-full bg-violet-950/60 text-violet-300 border border-violet-800/40">Wishlist ${s.wishlist_count}</span>
          ${s.territories_count ? `<span class="px-1.5 py-0.5 rounded-full bg-slate-800 text-slate-300">+${s.territories_count} territories</span>` : ''}
        </div>`),
      kpiCard('fa-plane-up', 'text-cyan-400', 'Total flights', `
        <div class="text-2xl font-bold text-white">${fmtNum(s.total_flights)}</div>
        <div class="text-xs text-slate-400">${pluralize(s.total_entries, 'logged trip')} · round-trips count as 2 legs</div>`),
      kpiCard('fa-route', 'text-sky-400', 'Distance flown', `
        <div class="flex items-baseline justify-between gap-2">
          <span class="text-2xl font-bold text-white truncate">${fmtNum(state.unit === 'mi' ? s.total_distance_mi : s.total_distance_km)} <span class="text-sm font-medium text-slate-400">${state.unit}</span></span>
          <span class="inline-flex text-[10px] bg-slate-950/70 border border-slate-800 rounded-md p-0.5 shrink-0">${unitToggle}</span>
        </div>
        <div class="text-xs text-sky-300">${s.earth_circumferences.toFixed(2)}× around the Earth</div>`),
      kpiCard('fa-compass', 'text-violet-400', 'Airports & routes', `
        <div class="flex items-baseline gap-4">
          <div><span class="text-2xl font-bold text-white">${s.unique_airports_count}</span> <span class="text-xs text-slate-400">airports</span></div>
          <div><span class="text-2xl font-bold text-white">${s.unique_routes_count}</span> <span class="text-xs text-slate-400">routes</span></div>
        </div>
        <div class="text-xs text-slate-400">Unique airports visited & routes flown</div>`),
    ].join('');

    $('travelContinents').innerHTML = s.continents.map((c) => `
      <button onclick="TravelMap.focusContinent('${c.name}')" class="w-full text-left group px-2.5 py-2 rounded-lg hover:bg-slate-800/60 transition">
        <div class="flex items-center justify-between text-xs">
          <span class="flex items-center gap-2 text-slate-200 font-medium"><i class="fa-solid ${CONTINENT_ICONS[c.name] || 'fa-earth-americas'} text-slate-500 group-hover:text-cyan-400 w-3.5"></i>${esc(c.name)}</span>
          <span class="text-slate-400"><span class="text-white font-semibold">${c.visited}</span> / ${c.total} · <span class="${c.visited ? 'text-emerald-300' : 'text-slate-500'}">${c.percentage.toFixed(1)}%</span></span>
        </div>
        <div class="mt-1.5 h-1.5 rounded-full bg-slate-800 overflow-hidden"><div class="h-full rounded-full transition-all duration-500" style="width:${Math.min(100, c.percentage)}%;background:linear-gradient(90deg,#10b981,#22d3ee)"></div></div>
      </button>`).join('');

    renderHighlights();
  }

  function highlightCard(icon, iconColor, title, inner) {
    return `<div class="bg-slate-900/70 border border-slate-800 rounded-xl p-4 min-w-0">
      <div class="flex items-center gap-2 text-[11px] uppercase tracking-wide text-slate-500 font-semibold mb-2.5"><i class="fa-solid ${icon} ${iconColor}"></i>${title}</div>
      ${inner}</div>`;
  }

  function emptyHighlight(text) {
    return `<p class="text-xs text-slate-500 py-2">${text}</p>`;
  }

  function renderHighlights() {
    const s = state.summary.stats;
    const rowCls = 'w-full flex items-center justify-between gap-2 px-2 py-1 -mx-2 rounded-lg hover:bg-slate-800/60 text-xs text-left';

    const airports = s.top_airports.length
      ? s.top_airports.map((a, i) => `
        <button onclick="TravelMap.focusAirportCode('${a.iata}')" class="${rowCls}">
          <span class="min-w-0 truncate"><span class="text-slate-600 mr-1.5">${i + 1}</span>${esc(a.flag)} <b class="text-white">${esc(a.iata)}</b> <span class="text-slate-400">${esc(a.city || '')}</span></span>
          <span class="text-cyan-300 shrink-0">${pluralize(a.legs, 'flight')}</span>
        </button>`).join('')
      : emptyHighlight('Log flights to see your busiest airports.');

    const routes = s.top_routes.length
      ? s.top_routes.map((r, i) => `
        <button onclick="TravelMap.focusRouteKey('${r.key}')" class="${rowCls}">
          <span class="min-w-0 truncate"><span class="text-slate-600 mr-1.5">${i + 1}</span><b class="text-white">${esc(r.label)}</b> <span class="text-slate-500">${esc(fmtDist(r.distance_km))}</span></span>
          <span class="text-cyan-300 shrink-0">${pluralize(r.legs, 'flight')}</span>
        </button>`).join('')
      : emptyHighlight('Your most flown routes will appear here.');

    const airlines = s.top_airlines.length
      ? s.top_airlines.map((a, i) => `
        <div class="flex items-center justify-between gap-2 py-1 text-xs">
          <span class="truncate"><span class="text-slate-600 mr-1.5">${i + 1}</span><span class="text-slate-200">${esc(a.name)}</span></span>
          <span class="text-cyan-300 shrink-0">${pluralize(a.legs, 'flight')}</span>
        </div>`).join('')
      : emptyHighlight('Add an airline when logging flights.');

    const lf = s.longest_flight;
    const longest = lf
      ? `<button onclick="TravelMap.focusFlight(${lf.id})" class="w-full text-left rounded-lg hover:bg-slate-800/40 -m-1 p-1">
          <div class="flex items-center gap-2 text-lg font-bold text-white">${esc(lf.origin_iata)} <i class="fa-solid fa-plane text-cyan-400 text-xs"></i> ${esc(lf.destination_iata)}</div>
          <div class="text-xs text-slate-400 truncate">${esc(lf.origin.flag)} ${esc(lf.origin.city)} → ${esc(lf.destination.flag)} ${esc(lf.destination.city)}</div>
          <div class="mt-1.5 text-sm text-sky-300 font-semibold">${esc(fmtDist(lf.distance_km))}</div>
          <div class="text-[11px] text-slate-500">${lf.flight_date ? esc(fmtDate(lf.flight_date)) : 'Date unknown'}${lf.airline ? ' · ' + esc(lf.airline) : ''}</div>
        </button>`
      : emptyHighlight('Your longest flight will be highlighted here.');

    $('travelHighlights').innerHTML = [
      highlightCard('fa-location-dot', 'text-cyan-400', 'Top airports', airports),
      highlightCard('fa-arrows-left-right', 'text-sky-400', 'Most flown routes', routes),
      highlightCard('fa-plane', 'text-violet-400', 'Top airlines', airlines),
      highlightCard('fa-ruler-horizontal', 'text-amber-400', 'Longest flight', longest),
    ].join('');
  }

  function setUnit(unit) {
    state.unit = unit === 'mi' ? 'mi' : 'km';
    localStorage.setItem('tm_unit', state.unit);
    renderStats();
    renderFlightLog();
    renderInspector();
  }

  function focusAirportCode(iata) {
    const a = (state.summary.airports || []).find((x) => x.iata === iata);
    if (a) focusAirport(a);
  }

  function focusRouteKey(key) {
    const r = (state.summary.routes || []).find((x) => x.key === key);
    if (r) focusRoute(r);
  }

  // ---------------------------------------------------------------------------
  // Lower section: Flight Log & Countries Checklist
  // ---------------------------------------------------------------------------
  function setLowerTab(tab) {
    state.lowerTab = tab;
    const on = 'pb-2.5 border-b-2 border-cyan-400 text-cyan-400 font-semibold';
    const off = 'pb-2.5 border-b-2 border-transparent text-slate-400 hover:text-slate-200';
    $('travelLowerTabLog').className = tab === 'log' ? on : off;
    $('travelLowerTabCountries').className = tab === 'countries' ? on : off;
    $('travelLowerLog').classList.toggle('hidden', tab !== 'log');
    $('travelLowerCountries').classList.toggle('hidden', tab !== 'countries');
    if (tab === 'countries') renderCountryChecklist();
  }

  function renderFlightLog() {
    const list = $('travelFlightList');
    if (!list || !state.summary) return;
    const flights = state.summary.flights || [];
    $('travelLogCount').textContent = flights.length;

    if (!flights.length) {
      list.innerHTML = `
        <div class="py-10 text-center">
          <div class="w-12 h-12 mx-auto rounded-full bg-cyan-950/60 border border-cyan-800/50 flex items-center justify-center mb-3"><i class="fa-solid fa-plane-departure text-cyan-400"></i></div>
          <p class="text-sm text-slate-200 font-medium">No flights logged yet</p>
          <p class="text-xs text-slate-500 mt-1 mb-4">Log past trips to draw your routes on the globe and fill in your passport stats.</p>
          <button onclick="TravelMap.openFlightModal()" class="px-3.5 py-1.5 rounded-lg bg-cyan-600 hover:bg-cyan-500 text-white text-xs font-semibold transition"><i class="fa-solid fa-plus mr-1.5 text-[10px]"></i>Log your first flight</button>
        </div>`;
      return;
    }

    const q = normName($('travelLogSearch').value);
    const filtered = q
      ? flights.filter((f) => normName([
        f.origin_iata, f.destination_iata, f.origin.city, f.destination.city, f.origin.name, f.destination.name,
        f.origin.country_name, f.destination.country_name, f.airline, f.notes, f.flight_date,
      ].join(' ')).includes(q))
      : flights;

    if (!filtered.length) {
      list.innerHTML = '<p class="py-8 text-center text-xs text-slate-500">No flights match your search.</p>';
      return;
    }

    list.innerHTML = filtered.map((f) => {
      const dates = f.flight_date
        ? `${esc(fmtDate(f.flight_date))}${f.is_round_trip && f.return_date ? ' – ' + esc(fmtDate(f.return_date)) : ''}`
        : 'Date unknown';
      const distance = f.is_round_trip
        ? `${esc(fmtDist(f.total_distance_km))} <span class="text-slate-600">(2 × ${esc(fmtDist(f.distance_km))})</span>`
        : esc(fmtDist(f.distance_km));
      return `
      <div class="p-3 rounded-xl bg-slate-950/50 border border-slate-800 hover:border-slate-700 transition flex items-center gap-3">
        <div class="flex-1 min-w-0 space-y-0.5">
          <div class="flex items-center flex-wrap gap-2">
            <span class="text-sm font-bold text-white tracking-wide">${esc(f.origin_iata)} <span class="text-cyan-400 font-normal">${f.is_round_trip ? '⇄' : '→'}</span> ${esc(f.destination_iata)}</span>
            <span class="px-1.5 py-0.5 rounded-full text-[10px] ${f.is_round_trip ? 'bg-sky-950/70 text-sky-300 border border-sky-800/40' : 'bg-slate-800 text-slate-400'}">${f.is_round_trip ? 'Round-trip' : 'One-way'}</span>
          </div>
          <div class="text-xs text-slate-300 truncate">${esc(f.origin.flag)} ${esc(f.origin.city)} <span class="text-slate-600">${f.is_round_trip ? '⇄' : '→'}</span> ${esc(f.destination.flag)} ${esc(f.destination.city)}</div>
          <div class="text-[11px] text-slate-500 flex flex-wrap gap-x-3 gap-y-0.5">
            <span><i class="fa-regular fa-calendar mr-1"></i>${dates}</span>
            ${f.airline ? `<span><i class="fa-solid fa-plane mr-1"></i>${esc(f.airline)}</span>` : ''}
            <span><i class="fa-solid fa-route mr-1"></i>${distance}</span>
          </div>
          ${f.notes ? `<div class="text-[11px] text-slate-400 italic truncate" title="${esc(f.notes)}">“${esc(f.notes)}”</div>` : ''}
        </div>
        <div class="flex items-center gap-1 shrink-0">
          <button onclick="TravelMap.focusFlight(${f.id})" class="w-8 h-8 rounded-lg text-slate-400 hover:text-cyan-300 hover:bg-slate-800 transition" title="Focus on map"><i class="fa-solid fa-location-crosshairs"></i></button>
          <button onclick="TravelMap.editFlight(${f.id})" class="w-8 h-8 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 transition" title="Edit"><i class="fa-solid fa-pen text-xs"></i></button>
          <button onclick="TravelMap.deleteFlight(${f.id})" class="w-8 h-8 rounded-lg text-slate-400 hover:text-rose-400 hover:bg-slate-800 transition" title="Delete"><i class="fa-solid fa-trash text-xs"></i></button>
        </div>
      </div>`;
    }).join('');
  }

  function renderCountryChecklist() {
    const list = $('travelCountryList');
    if (!list || !state.catalog.length || state.lowerTab !== 'countries') return;
    const q = normName($('travelCountrySearch').value);
    const continent = $('travelCountryContinent').value;
    const statusFilter = $('travelCountryStatusFilter').value;

    const rows = state.catalog.filter((c) => {
      if (c.continent === 'Antarctica' && continent) return false;
      if (continent && c.continent !== continent) return false;
      const s = countryStatus(c.code);
      if (statusFilter === 'been' && !(s === 'visited' || s === 'lived')) return false;
      if (statusFilter === 'wishlist' && s !== 'wishlist') return false;
      if (statusFilter === 'none' && s) return false;
      if (q && !normName([c.name, c.code, ...(c.aliases || [])].join(' ')).includes(q)) return false;
      return true;
    });

    if (!rows.length) {
      list.innerHTML = '<p class="py-8 text-center text-xs text-slate-500">No countries match.</p>';
      return;
    }

    list.innerHTML = rows.map((c) => {
      const info = countryInfo(c.code);
      const s = info && info.status;
      const swatch = s ? `<span class="w-2 h-2 rounded-full shrink-0" style="background:${statusColor(s)}"></span>` : '<span class="w-2 h-2 rounded-full shrink-0 bg-slate-700"></span>';
      return `
        <div class="py-2 flex flex-wrap sm:flex-nowrap items-center justify-between gap-2">
          <button onclick="TravelMap.openInspector('${c.code}')" class="flex items-center gap-2.5 min-w-0 text-left">
            ${swatch}
            <span class="text-lg leading-none">${esc(c.flag)}</span>
            <span class="min-w-0">
              <span class="block text-xs font-medium text-slate-200 truncate">${esc(c.name)}</span>
              <span class="block text-[10px] text-slate-500">${esc(c.continent)}${c.is_un_member ? '' : ' · Territory'}${info && info.flight_count ? ` · <span class="text-cyan-400">Via ${pluralize(info.flight_count, 'flight')}</span>` : ''}</span>
            </span>
          </button>
          <div class="flex items-center gap-1 shrink-0">${statusButtonsHtml(c.code, s, 'sm')}</div>
        </div>`;
    }).join('');
  }

  // ---------------------------------------------------------------------------
  // Flight CRUD
  // ---------------------------------------------------------------------------
  function editFlight(id) {
    const f = (state.summary.flights || []).find((x) => x.id === id);
    if (f) openFlightModal({ flight: f });
  }

  async function deleteFlight(id) {
    const f = (state.summary.flights || []).find((x) => x.id === id);
    const label = f ? `${f.origin_iata} ${f.is_round_trip ? '⇄' : '→'} ${f.destination_iata}` : 'this flight';
    if (!window.confirm(`Delete ${label} from your flight log?`)) return;
    try {
      const res = await api(`/api/travel/flights/${id}`, { method: 'DELETE' });
      applySummary(res.summary);
      if (typeof window.onTravelWishlistChanged === 'function') window.onTravelWishlistChanged();
      toast(`Deleted ${label}`);
    } catch (err) {
      toast(err.message || 'Could not delete flight', true);
    }
  }

  // ---------------------------------------------------------------------------
  // Add / Edit Flight modal
  // ---------------------------------------------------------------------------
  function airportInputLabel(a) {
    return a ? `${a.iata} — ${a.city || a.name}` : '';
  }

  function populateAirlineDatalist() {
    const dl = $('travelAirlineList');
    if (!dl) return;
    const own = (state.summary ? state.summary.flights : []).map((f) => f.airline).filter(Boolean);
    const all = Array.from(new Set([...own, ...POPULAR_AIRLINES]));
    dl.innerHTML = all.map((a) => `<option value="${esc(a)}"></option>`).join('');
  }

  async function lookupAirport(code) {
    if (!code) return null;
    try {
      const results = await api(`/api/travel/airports/search?q=${encodeURIComponent(code)}&limit=5`);
      return results.find((a) => a.iata === String(code).toUpperCase()) || null;
    } catch (_) {
      return null;
    }
  }

  async function openFlightModal(opts = {}) {
    const m = state.modal;
    const f = opts.flight || null;
    m.open = true;
    m.editingId = f ? f.id : null;
    m.selected = { origin: f ? f.origin : null, dest: f ? f.destination : null };
    m.suggestions = { origin: [], dest: [] };
    m.active = { origin: -1, dest: -1 };

    $('travelFlightModalTitle').textContent = f ? 'Edit Flight' : 'Log Flight';
    $('travelFlightSubmit').textContent = f ? 'Save Changes' : 'Save Flight';
    $('travelOriginInput').value = airportInputLabel(m.selected.origin);
    $('travelDestInput').value = airportInputLabel(m.selected.dest);
    $('travelFlightDate').value = f && f.flight_date ? f.flight_date : '';
    $('travelReturnDate').value = f && f.return_date ? f.return_date : '';
    $('travelAirline').value = f && f.airline ? f.airline : '';
    $('travelNotes').value = f && f.notes ? f.notes : '';
    hideSuggestions('origin');
    hideSuggestions('dest');
    setTripType(f ? f.is_round_trip : false);
    populateAirlineDatalist();
    $('travelFlightModal').classList.remove('hidden');
    updatePreview();

    if (!f) {
      // Pre-fill origin with RoamRadar's configured departure airport
      const originCode = (typeof appOrigin !== 'undefined' && appOrigin) || document.body.dataset.origin || '';
      const origin = await lookupAirport(originCode);
      if (origin && state.modal.open && !state.modal.selected.origin && !$('travelOriginInput').value) {
        state.modal.selected.origin = origin;
        $('travelOriginInput').value = airportInputLabel(origin);
        updatePreview();
      }
      const destInput = $('travelDestInput');
      if (opts.destQuery) {
        destInput.value = opts.destQuery;
        destInput.focus();
        onAirportInput('dest');
      } else {
        destInput.focus();
      }
    }
  }

  function closeFlightModal() {
    state.modal.open = false;
    $('travelFlightModal').classList.add('hidden');
    hideSuggestions('origin');
    hideSuggestions('dest');
  }

  function onModalBackdrop(ev) {
    if (ev.target && ev.target.id === 'travelFlightModal') closeFlightModal();
  }

  function setTripType(isRound) {
    state.modal.roundTrip = !!isRound;
    const on = 'px-3 py-1 rounded-md font-semibold transition bg-cyan-600 text-white';
    const off = 'px-3 py-1 rounded-md font-semibold transition text-slate-400 hover:text-white';
    $('travelTripOneWay').className = isRound ? off : on;
    $('travelTripRound').className = isRound ? on : off;
    $('travelReturnDateWrap').classList.toggle('hidden', !isRound);
    updatePreview();
  }

  function inputFor(which) { return $(which === 'origin' ? 'travelOriginInput' : 'travelDestInput'); }
  function boxFor(which) { return $(which === 'origin' ? 'travelOriginSuggestions' : 'travelDestSuggestions'); }

  function hideSuggestions(which) {
    const box = boxFor(which);
    if (box) box.classList.add('hidden');
  }

  function onAirportInput(which) {
    const m = state.modal;
    const value = inputFor(which).value.trim();
    if (m.selected[which] && value !== airportInputLabel(m.selected[which])) {
      m.selected[which] = null;
      updatePreview();
    }
    clearTimeout(m.timers[which]);
    if (!value || (m.selected[which] && value === airportInputLabel(m.selected[which]))) {
      hideSuggestions(which);
      return;
    }
    m.timers[which] = setTimeout(async () => {
      const seq = ++m.seq[which];
      try {
        const results = await api(`/api/travel/airports/search?q=${encodeURIComponent(value)}`);
        if (seq !== m.seq[which]) return; // stale response
        m.suggestions[which] = results;
        m.active[which] = results.length ? 0 : -1;
        renderSuggestions(which);
      } catch (_) { /* ignore */ }
    }, 140);
  }

  function renderSuggestions(which) {
    const m = state.modal;
    const box = boxFor(which);
    const items = m.suggestions[which];
    if (!items.length) {
      box.innerHTML = '<div class="px-3 py-2.5 text-slate-500">No airports found</div>';
    } else {
      box.innerHTML = items.map((a, i) => `
        <button type="button" onmousedown="event.preventDefault(); TravelMap.selectAirport('${which}', ${i})"
          class="w-full text-left px-3 py-2 flex items-center gap-2.5 ${i === m.active[which] ? 'bg-slate-800' : 'hover:bg-slate-800/70'}">
          <span class="text-base leading-none">${esc(a.flag)}</span>
          <span class="font-bold text-cyan-300 w-9 shrink-0">${esc(a.iata)}</span>
          <span class="min-w-0">
            <span class="block text-slate-100 truncate">${esc(a.city || a.name)}</span>
            <span class="block text-[10px] text-slate-500 truncate">${esc(a.name)} · ${esc(a.country_name)}</span>
          </span>
        </button>`).join('');
    }
    box.classList.remove('hidden');
  }

  function onAirportKeydown(ev, which) {
    const m = state.modal;
    const box = boxFor(which);
    const open = !box.classList.contains('hidden') && m.suggestions[which].length;
    if (ev.key === 'ArrowDown' && open) {
      ev.preventDefault();
      m.active[which] = (m.active[which] + 1) % m.suggestions[which].length;
      renderSuggestions(which);
    } else if (ev.key === 'ArrowUp' && open) {
      ev.preventDefault();
      m.active[which] = (m.active[which] - 1 + m.suggestions[which].length) % m.suggestions[which].length;
      renderSuggestions(which);
    } else if (ev.key === 'Enter' && open) {
      ev.preventDefault();
      selectAirport(which, Math.max(0, m.active[which]));
    } else if (ev.key === 'Escape' && open) {
      ev.preventDefault();
      ev.stopPropagation();
      hideSuggestions(which);
    }
  }

  function selectAirport(which, idx) {
    const m = state.modal;
    const a = m.suggestions[which][idx];
    if (!a) return;
    m.selected[which] = a;
    inputFor(which).value = airportInputLabel(a);
    hideSuggestions(which);
    updatePreview();
    if (which === 'origin' && !m.selected.dest) inputFor('dest').focus();
  }

  function updatePreview() {
    const el = $('travelFlightPreview');
    if (!el) return;
    const { origin, dest } = state.modal.selected;
    if (!origin || !dest) { el.classList.add('hidden'); return; }
    if (origin.iata === dest.iata) {
      el.innerHTML = '<i class="fa-solid fa-triangle-exclamation text-amber-400 mr-1.5"></i>Origin and destination must be different.';
      el.classList.remove('hidden');
      return;
    }
    const km = haversineKm(origin.lat, origin.lon, dest.lat, dest.lon);
    const total = state.modal.roundTrip ? km * 2 : km;
    const codes = Array.from(new Set([origin.country_code, dest.country_code]));
    const newOnes = codes.filter((c) => !['visited', 'lived'].includes(countryStatus(c)));
    const chip = (c) => { const meta = countryMeta(c); return `<span class="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-full bg-emerald-950/70 text-emerald-300 border border-emerald-800/40">${esc(meta.flag)} ${esc(meta.name)}</span>`; };
    el.innerHTML = `
      <div class="flex items-center justify-between gap-2">
        <span class="font-semibold">${esc(origin.iata)} ${state.modal.roundTrip ? '⇄' : '→'} ${esc(dest.iata)}</span>
        <span class="px-2 py-0.5 rounded-full bg-cyan-600/30 text-cyan-100 font-semibold">${esc(fmtDist(total, { approx: true }))}${state.modal.roundTrip ? ' <span class="font-normal text-cyan-300">(2 legs)</span>' : ''}</span>
      </div>
      <div class="mt-1.5 text-[11px] text-cyan-200/80 flex flex-wrap items-center gap-1.5">
        ${newOnes.length ? `<span>Will mark as visited:</span>${newOnes.map(chip).join('')}` : '<span>Both countries are already on your map.</span>'}
      </div>`;
    el.classList.remove('hidden');
  }

  function resolveTypedIata(which) {
    const sel = state.modal.selected[which];
    if (sel) return sel.iata;
    const match = inputFor(which).value.trim().match(/^([A-Za-z]{3})\b/);
    return match ? match[1].toUpperCase() : '';
  }

  async function submitFlight(ev) {
    ev.preventDefault();
    const origin = resolveTypedIata('origin');
    const dest = resolveTypedIata('dest');
    if (!origin || !dest) {
      toast('Pick both airports from the suggestions', true);
      return;
    }
    const roundTrip = state.modal.roundTrip;
    const payload = {
      origin_iata: origin,
      destination_iata: dest,
      is_round_trip: roundTrip,
      flight_date: $('travelFlightDate').value || null,
      return_date: roundTrip ? ($('travelReturnDate').value || null) : null,
      airline: $('travelAirline').value.trim() || null,
      notes: $('travelNotes').value.trim() || null,
    };
    const btn = $('travelFlightSubmit');
    btn.disabled = true;
    const editingId = state.modal.editingId;
    try {
      const res = await api(editingId ? `/api/travel/flights/${editingId}` : '/api/travel/flights', {
        method: editingId ? 'PUT' : 'POST',
        body: JSON.stringify(payload),
      });
      closeFlightModal();
      applySummary(res.summary);
      if (typeof window.onTravelWishlistChanged === 'function') window.onTravelWishlistChanged();
      const f = res.flight;
      toast(`${editingId ? 'Updated' : 'Logged'} ${f.origin_iata} ${f.is_round_trip ? '⇄' : '→'} ${f.destination_iata} · ${fmtDist(f.total_distance_km)}`);
      if (state.visible && state.features) setTimeout(() => focusFlight(f.id), 250);
    } catch (err) {
      toast(err.message || 'Could not save flight', true);
    } finally {
      btn.disabled = false;
    }
  }

  // ---------------------------------------------------------------------------
  // Tab lifecycle
  // ---------------------------------------------------------------------------
  function onShow() {
    state.visible = true;
    ensureInit().then(() => {
      if (!state.visible || !state.features) return;
      resizeViews();
      if (state.mode === '3d' && state.globe && state.globe.resumeAnimation) state.globe.resumeAnimation();
    });
  }

  function onHide() {
    state.visible = false;
    hideTooltip();
    if (state.globe && state.globe.pauseAnimation) state.globe.pauseAnimation();
  }

  // Global listeners
  document.addEventListener('keydown', (ev) => {
    if (ev.key !== 'Escape') return;
    if (state.modal.open) closeFlightModal();
    else if (state.inspectorCode) closeInspector();
  });

  document.addEventListener('click', (ev) => {
    ['origin', 'dest'].forEach((which) => {
      const input = inputFor(which);
      const box = boxFor(which);
      if (input && box && !input.contains(ev.target) && !box.contains(ev.target)) hideSuggestions(which);
    });
  });

  // Initial UI state + lightweight summary fetch for the tab badge
  updateModeButtons();
  updateLayerButtons();
  setLowerTab('log');
  loadSummary().catch((err) => console.warn('Travel summary load failed:', err));

  // Public API for inline handlers
  window.TravelMap = {
    onShow,
    onHide,
    reloadSummary: loadSummary,
    retryInit,
    setMode,
    toggleLayer,
    resetView,
    zoomBy,
    focusContinent,
    focusFlight,
    focusAirportCode,
    focusRouteKey,
    openInspector,
    closeInspector,
    setCountryStatus,
    logFlightForCountry,
    setUnit,
    setLowerTab,
    renderFlightLog,
    renderCountryChecklist,
    openFlightModal,
    closeFlightModal,
    onModalBackdrop,
    setTripType,
    onAirportInput,
    onAirportKeydown,
    selectAirport,
    submitFlight,
    editFlight,
    deleteFlight,
    _state: state,
  };
})();
