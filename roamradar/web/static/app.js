/**
 * RoamRadar Frontend Controller — Focused, Clutter-Free UI
 */

let masterDeals = [];
let allTargets = [];
let wishlistCategoryData = { countries: [], targets: [], deals: [] };
let selectedTargetCategory = 'all'; // 'all' | 'custom' | 'wishlist'
let exploreDealsCache = [];
let exploreLoadedOnce = false;
let lastKnownRunId = null;
let lastSeenPricesById = {};

let selectedDestination = ''; // '' = all, '__PINNED__' = saved, '__WISHLIST__' = Travel Map wishlist, or destination_code
let selectedMonth = '';       // '' = any month, or 'YYYY-MM'
let appOrigin = document.body?.dataset?.origin || 'BUD';
let appAdults = Math.max(1, parseInt(document.body?.dataset?.adults || '1', 10) || 1);

let locationSuggestionsCache = [];
let activeSuggestionIndex = -1;
let locationSuggestTimer = null;
let selectedLocationMeta = null;

const DESTINATION_META = {
  LON: { name: "London", flag: "🇬🇧" },
  STN: { name: "London Stansted", flag: "🇬🇧" },
  LTN: { name: "London Luton", flag: "🇬🇧" },
  FCO: { name: "Rome", flag: "🇮🇹" },
  CIA: { name: "Rome Ciampino", flag: "🇮🇹" },
  PAR: { name: "Paris", flag: "🇫🇷" },
  BVA: { name: "Paris Beauvais", flag: "🇫🇷" },
  BRU: { name: "Brussels", flag: "🇧🇪" },
  CRL: { name: "Brussels Charleroi", flag: "🇧🇪" },
  VCE: { name: "Venice", flag: "🇮🇹" },
  TSF: { name: "Venice Treviso", flag: "🇮🇹" },
  BCN: { name: "Barcelona", flag: "🇪🇸" },
  MAD: { name: "Madrid", flag: "🇪🇸" },
  AMS: { name: "Amsterdam", flag: "🇳🇱" },
  BER: { name: "Berlin", flag: "🇩🇪" },
  MIL: { name: "Milan", flag: "🇮🇹" },
  BGY: { name: "Milan Bergamo", flag: "🇮🇹" },
  MXP: { name: "Milan Malpensa", flag: "🇮🇹" },
  NAP: { name: "Naples", flag: "🇮🇹" },
  BLQ: { name: "Bologna", flag: "🇮🇹" },
  PSA: { name: "Pisa", flag: "🇮🇹" },
  AGP: { name: "Malaga", flag: "🇪🇸" },
  ALC: { name: "Alicante", flag: "🇪🇸" },
  PMI: { name: "Palma de Mallorca", flag: "🇪🇸" },
  DUB: { name: "Dublin", flag: "🇮🇪" },
  LIS: { name: "Lisbon", flag: "🇵🇹" },
  ATH: { name: "Athens", flag: "🇬🇷" },
  PRG: { name: "Prague", flag: "🇨🇿" },
  WAW: { name: "Warsaw", flag: "🇵🇱" },
  STO: { name: "Stockholm", flag: "🇸🇪" },
  ARN: { name: "Stockholm Arlanda", flag: "🇸🇪" },
};

function escapeHtml(val) {
  if (val === null || val === undefined) return '';
  return String(val)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function parseIsoDateUtc(isoStr) {
  if (!isoStr || isoStr.length < 10) return null;
  const [y, m, d] = isoStr.slice(0, 10).split('-').map(Number);
  if (!y || !m || !d) return null;
  return new Date(Date.UTC(y, m - 1, d, 12, 0, 0));
}

function formatShortDate(isoStr) {
  const dt = parseIsoDateUtc(isoStr);
  if (!dt) return isoStr || '';
  return dt.toLocaleDateString('en-US', {
    weekday: 'short',
    month: 'short',
    day: 'numeric',
    timeZone: 'UTC',
  });
}

function formatMonthLabel(ym) {
  if (!ym || ym.length < 7) return ym;
  const dt = parseIsoDateUtc(`${ym}-01`);
  if (!dt) return ym;
  return dt.toLocaleDateString('en-US', { month: 'short', year: 'numeric', timeZone: 'UTC' });
}

function isWeekendTrip(depStr, retStr, nights) {
  const dep = parseIsoDateUtc(depStr);
  const ret = parseIsoDateUtc(retStr);
  if (!dep || !ret) return false;
  const depDay = dep.getUTCDay();
  const retDay = ret.getUTCDay();
  const dur = Number(nights ?? Math.round((ret - dep) / 86400000));
  return (depDay === 4 || depDay === 5 || depDay === 6) && (retDay === 0 || retDay === 1) && dur >= 2 && dur <= 4;
}

function formatRelativeTime(isoStr) {
  if (!isoStr) return '';
  const dt = new Date(isoStr);
  if (Number.isNaN(dt.getTime())) return '';
  const diffSec = Math.max(0, Math.floor((Date.now() - dt.getTime()) / 1000));
  if (diffSec < 60) return 'just now';
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)}m ago`;
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)}h ago`;
  return `${Math.floor(diffSec / 86400)}d ago`;
}

function getDestinationDisplayName(destCode) {
  const target = allTargets.find(t => t.destination_code === destCode);
  if (target?.kind === 'country') return target.destination_name;
  return DESTINATION_META[destCode]?.name || target?.destination_name || destCode;
}

function getDestinationFlag(destCode) {
  const target = allTargets.find(t => t.destination_code === destCode);
  return target?.flag || DESTINATION_META[destCode]?.flag || '✈️';
}

function getWishlistCountryCodes() {
  return new Set((wishlistCategoryData.countries || []).map(c => c.code));
}

function dealMatchesSelectedDestination(deal, destCode) {
  if (!destCode) return true;
  if (destCode === '__PINNED__') return Boolean(deal.is_pinned);
  if (destCode === '__WISHLIST__') {
    if (deal.is_wishlist) return true;
    const wl = getWishlistCountryCodes();
    return Boolean(deal.destination_country_code && wl.has(deal.destination_country_code));
  }
  if (deal.destination === destCode || deal.destination_airport === destCode) return true;
  const target = allTargets.find(t => t.destination_code === destCode);
  if (target && Array.isArray(target.airports)) {
    return target.airports.includes(deal.destination_airport);
  }
  return false;
}

// -------------------------------------------------------------
// Initialization & Global Handlers
// -------------------------------------------------------------
document.addEventListener('DOMContentLoaded', () => {
  initDashboard();
});

document.addEventListener('keydown', (event) => {
  if (event.key === 'Escape') {
    const suggestions = document.getElementById('locationSuggestions');
    if (suggestions && !suggestions.classList.contains('hidden')) {
      hideLocationSuggestions();
      return;
    }
    closeTargetModal();
    closeHistoryModal();
    closeSettingsModal();
  }
});

function onModalBackdropClick(event, modalId) {
  if (event.target && event.target.id === modalId) {
    if (modalId === 'targetModal') closeTargetModal();
    if (modalId === 'historyModal') closeHistoryModal();
    if (modalId === 'settingsModal') closeSettingsModal();
  }
}

async function initDashboard() {
  await Promise.all([
    loadProviderStatus(),
    loadQuota(),
    loadTargets(),
    loadWishlistCategory(),
    loadDeals(),
    loadRuns(),
  ]);
  // Quietly poll every 3 minutes so background auto-scans refresh UI & trigger desktop alerts
  setInterval(pollForBackgroundScanUpdates, 180000);
}

async function loadWishlistCategory() {
  try {
    const res = await fetch('/api/targets/wishlist');
    if (!res.ok) return;
    wishlistCategoryData = await res.json();
    renderTargets();
    renderDeals();
  } catch (err) {
    console.warn('Wishlist category load failed:', err);
  }
}

window.onTravelWishlistChanged = async function () {
  await Promise.all([loadTargets(), loadWishlistCategory(), loadDeals()]);
};

function openWishlistDeals() {
  selectedDestination = '__WISHLIST__';
  selectedMonth = '';
  switchTab('deals');
}

function isDesktopNotifyEnabled() {
  return (
    typeof Notification !== 'undefined' &&
    Notification.permission === 'granted' &&
    localStorage.getItem('roamradar_desktop_notify') === 'true'
  );
}

async function toggleDesktopNotifications() {
  if (typeof Notification === 'undefined') {
    showToast('Desktop notifications are not supported by this browser', true);
    return;
  }

  if (isDesktopNotifyEnabled()) {
    localStorage.setItem('roamradar_desktop_notify', 'false');
    refreshDesktopNotifyUi();
    showToast('Browser notifications turned off');
    return;
  }

  let perm = Notification.permission;
  if (perm !== 'granted') {
    perm = await Notification.requestPermission();
  }
  if (perm === 'granted') {
    localStorage.setItem('roamradar_desktop_notify', 'true');
    refreshDesktopNotifyUi();
    new Notification('RoamRadar alerts enabled', {
      body: `We'll notify you when live deals from ${appOrigin} drop in price.`,
    });
  } else {
    showToast('Notification permission was denied in browser settings', true);
  }
}

function refreshDesktopNotifyUi() {
  const btn = document.getElementById('desktopNotifyToggleBtn');
  const hint = document.getElementById('desktopNotifyHint');
  if (!btn) return;
  if (typeof Notification === 'undefined') {
    btn.textContent = 'Unsupported';
    btn.disabled = true;
    return;
  }
  if (isDesktopNotifyEnabled()) {
    btn.className = 'text-[11px] px-2.5 py-0.5 rounded-full bg-emerald-950 text-emerald-400 border border-emerald-800/60 font-semibold transition';
    btn.textContent = 'On';
    if (hint) hint.textContent = 'Desktop alerts active while this tab is open.';
  } else {
    btn.className = 'text-[11px] px-2.5 py-0.5 rounded-full bg-slate-800 hover:bg-slate-700 text-slate-300 font-medium transition';
    btn.textContent = 'Enable';
    if (hint) hint.textContent = 'Get a desktop notification when a scan finds a new deal or price drop.';
  }
}

function maybeNotifyPriceDrops(previousMap, currentDeals) {
  if (!isDesktopNotifyEnabled() || Object.keys(previousMap).length === 0) return;
  const highlights = [];
  for (const d of currentDeals) {
    const oldP = previousMap[d.id];
    if (oldP === undefined && d.is_verified) {
      highlights.push(`New live deal: ${d.origin_airport || d.origin}→${d.destination_airport || d.destination} €${Number(d.price).toFixed(2)}`);
    } else if (oldP !== undefined && (oldP - d.price) >= 2.0) {
      highlights.push(`Price drop: ${d.origin_airport || d.origin}→${d.destination_airport || d.destination} now €${Number(d.price).toFixed(2)} (was €${Number(oldP).toFixed(2)})`);
    }
  }
  if (highlights.length > 0) {
    new Notification(`RoamRadar: ${highlights.length} flight ${highlights.length === 1 ? 'update' : 'updates'}`, {
      body: highlights.slice(0, 3).join('\n'),
    });
  }
}

async function pollForBackgroundScanUpdates() {
  try {
    const res = await fetch('/api/runs?limit=1');
    if (!res.ok) return;
    const runs = await res.json();
    if (runs.length > 0 && lastKnownRunId !== null && runs[0].id > lastKnownRunId) {
      lastKnownRunId = runs[0].id;
      const prevMap = { ...lastSeenPricesById };
      await Promise.all([loadDeals(), loadRuns(), loadQuota()]);
      maybeNotifyPriceDrops(prevMap, masterDeals);
    }
  } catch (err) {
    // Silent background poll failure
  }
}

async function loadQuota(refresh = false) {
  const indicator = document.getElementById('quotaIndicator');
  try {
    const res = await fetch(`/api/quota${refresh ? '?refresh=true' : ''}`);
    if (!res.ok) return null;
    const data = await res.json();
    const gf = data.google_flights;

    if (indicator && gf && gf.mode === 'live' && gf.monthly_limit) {
      const rem = gf.remaining ?? 0;
      const lim = gf.monthly_limit;
      const pct = lim > 0 ? rem / lim : 1;
      const colorCls = rem === 0
        ? 'text-rose-400'
        : pct <= 0.2
        ? 'text-amber-400'
        : 'text-slate-400';

      indicator.className = `inline-flex items-center space-x-1.5 hover:text-white transition cursor-pointer ${colorCls}`;
      indicator.title = `Google Flights live checks (${gf.plan_name || 'SerpApi'}): ${rem}/${lim} left this month · Max ${gf.per_scan_cap}/scan. Ryanair Live & Aviasales are unlimited.`;
      indicator.innerHTML = `<i class="fa-brands fa-google text-[10px] opacity-80"></i><span>${rem}/${lim} checks left</span>`;
    } else if (indicator) {
      indicator.classList.add('hidden');
    }
    return data;
  } catch (err) {
    console.warn('Quota load failed:', err);
    return null;
  }
}

function syncOriginText(origin) {
  appOrigin = origin;
  const originPill = document.getElementById('originPill');
  if (originPill) {
    originPill.innerHTML = `<span>Origin: ${escapeHtml(origin)}</span><i class="fa-solid fa-chevron-down text-[9px] opacity-60"></i>`;
  }
  document.querySelectorAll('.js-origin-text').forEach(el => {
    el.textContent = origin;
  });
}

function setScanningState(isScanning, message = 'Scanning live flights...') {
  const banner = document.getElementById('scanningBanner');
  const bannerText = document.getElementById('scanningBannerText');
  const scanBtn = document.getElementById('scanBtn');
  const spinner = document.getElementById('scanSpinner');
  const icon = document.getElementById('scanIcon');
  const text = document.getElementById('scanBtnText');

  if (banner && bannerText) {
    bannerText.textContent = message;
    banner.classList.toggle('hidden', !isScanning);
  }
  if (scanBtn) scanBtn.disabled = isScanning;
  if (spinner) spinner.classList.toggle('hidden', !isScanning);
  if (icon) icon.classList.toggle('hidden', isScanning);
  if (text) text.textContent = isScanning ? 'Scanning...' : 'Scan';
}

function syncAdultsUi(adults) {
  appAdults = Math.max(1, Math.min(9, parseInt(adults, 10) || 1));
  const sel = document.getElementById('headerAdultsSelect');
  if (sel) sel.value = String(appAdults);
  const settingsInp = document.getElementById('settingsAdults');
  if (settingsInp) settingsInp.value = String(appAdults);
}

async function onAdultsChanged(val) {
  const newAdults = Math.max(1, Math.min(9, parseInt(val, 10) || 1));
  syncAdultsUi(newAdults);
  try {
    const res = await fetch('/api/settings', {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ adults: newAdults }),
    });
    if (!res.ok) throw new Error('Could not update passenger count');
    await loadDeals();
    if (exploreLoadedOnce) {
      await loadExploreDeals();
    }
    showToast(`Showing total prices & links for ${newAdults} ${newAdults === 1 ? 'adult' : 'adults'}`);
  } catch (err) {
    showToast(err.message || 'Failed to update travelers', true);
  }
}

async function loadProviderStatus() {
  try {
    const res = await fetch('/api/status');
    if (!res.ok) return;
    const data = await res.json();

    if (data.origin) syncOriginText(data.origin);
    if (data.adults) syncAdultsUi(data.adults);

    const demoBadge = document.getElementById('demoModeBadge');
    if (demoBadge) {
      demoBadge.classList.toggle('hidden', data.discovery_mode === 'live');
    }

    if (data.is_scanning) {
      setScanningState(true, 'A flight scan is running in the background...');
    }
  } catch (err) {
    console.warn('Status load failed:', err);
  }
}

// -------------------------------------------------------------
// Tab Switching
// -------------------------------------------------------------
function switchTab(tabName) {
  const tabs = ['deals', 'explore', 'targets', 'runs', 'travel'];
  tabs.forEach(tab => {
    const cap = tab.charAt(0).toUpperCase() + tab.slice(1);
    const btn = document.getElementById(`tab${cap}`);
    const panel = document.getElementById(`panel${cap}`);
    if (!btn || !panel) return;

    if (tab === tabName) {
      btn.className = 'py-2.5 border-b-2 border-cyan-400 text-cyan-400 flex items-center space-x-1.5 font-semibold shrink-0';
      panel.classList.remove('hidden');
    } else {
      btn.className = 'py-2.5 border-b-2 border-transparent text-slate-400 hover:text-slate-200 flex items-center space-x-1.5 shrink-0';
      panel.classList.add('hidden');
    }
  });

  if (tabName === 'deals') renderDeals();
  if (tabName === 'explore' && !exploreLoadedOnce) loadExploreDeals();
  if (tabName === 'targets') { loadTargets(); loadWishlistCategory(); }
  if (tabName === 'runs') loadRuns();
  if (tabName === 'travel' && window.TravelMap) window.TravelMap.onShow();
  if (tabName !== 'travel' && window.TravelMap) window.TravelMap.onHide();
}

// -------------------------------------------------------------
// Toast
// -------------------------------------------------------------
let toastTimer = null;
function showToast(message, isError = false) {
  const toast = document.getElementById('toast');
  const msgEl = document.getElementById('toastMsg');
  const iconEl = document.getElementById('toastIcon');

  clearTimeout(toastTimer);
  msgEl.textContent = message;
  iconEl.className = isError
    ? 'fa-solid fa-triangle-exclamation text-rose-400 shrink-0'
    : 'fa-solid fa-circle-check text-cyan-400 shrink-0';

  toast.classList.remove('translate-y-20', 'opacity-0', 'pointer-events-none');
  toastTimer = setTimeout(() => {
    toast.classList.add('translate-y-20', 'opacity-0', 'pointer-events-none');
  }, 4000);
}

// -------------------------------------------------------------
// Deals Filtering & Rendering
// -------------------------------------------------------------
function setDestinationFilter(dest) {
  selectedDestination = dest;
  renderDeals();
}

function setMonthFilter(month) {
  selectedMonth = month;
  renderDeals();
}

function focusPriceDrops() {
  selectedDestination = '';
  selectedMonth = '';
  const sortEl = document.getElementById('sortOption');
  if (sortEl) sortEl.value = 'drop_desc';
  renderDeals();
}

function getBaseFilteredDeals() {
  const verifiedOnly = Boolean(document.getElementById('filterVerifiedOnly')?.checked);
  const weekendOnly = Boolean(document.getElementById('filterWeekendOnly')?.checked);

  return masterDeals.filter(d => {
    if (verifiedOnly && !d.is_verified) return false;
    if (weekendOnly && !isWeekendTrip(d.departure_date, d.return_date, d.duration_nights)) return false;
    return true;
  });
}

async function loadDeals() {
  try {
    const res = await fetch('/api/deals?limit=500');
    if (!res.ok) throw new Error('Failed to fetch deals');
    masterDeals = await res.json();
    const map = {};
    for (const d of masterDeals) {
      if (d.id) map[d.id] = Number(d.price);
    }
    lastSeenPricesById = map;
    updatePriceDropsBanner();
    renderDeals();
    renderTargets();
  } catch (err) {
    console.error(err);
    showToast('Failed to load deals', true);
  }
}

function updatePriceDropsBanner() {
  const banner = document.getElementById('priceDropsBanner');
  const textEl = document.getElementById('priceDropsText');
  if (!banner || !textEl) return;

  const drops = masterDeals.filter(
    d => d.price_change !== null && d.price_change !== undefined && d.price_change <= -1.0
  );
  if (drops.length === 0) {
    banner.classList.add('hidden');
    return;
  }

  const biggest = drops.reduce((best, d) => (d.price_change < best.price_change ? d : best), drops[0]);
  const destLabel = biggest.destination_airport_name || biggest.destination_airport || biggest.destination;
  textEl.innerHTML = `<i class="fa-solid fa-arrow-trend-down text-emerald-400"></i><span>${drops.length} price ${drops.length === 1 ? 'drop' : 'drops'} — ${escapeHtml(destLabel)} down €${Math.abs(biggest.price_change).toFixed(2)} (now €${Number(biggest.price).toFixed(2)})</span>`;
  banner.classList.remove('hidden');
}

function renderQuickFilterPills(baseDeals) {
  const pillsContainer = document.getElementById('quickFilterPills');
  if (!pillsContainer) return;

  const pinnedCount = masterDeals.filter(d => d.is_pinned).length;
  const wishlistDealsCount = baseDeals.filter(d => dealMatchesSelectedDestination(d, '__WISHLIST__')).length;
  const wishlistCountriesCount = (wishlistCategoryData.countries || []).length;
  const destSet = new Set();
  allTargets.forEach(t => destSet.add(t.destination_code));
  baseDeals.forEach(d => destSet.add(d.destination));

  const destinations = Array.from(destSet).sort((a, b) =>
    getDestinationDisplayName(a).localeCompare(getDestinationDisplayName(b))
  );

  const activeCls = 'bg-cyan-500 text-slate-950 font-bold';
  const idleCls = 'bg-slate-900 border border-slate-800 text-slate-400 hover:text-slate-200 hover:border-slate-700';

  let html = `
    <button onclick="setDestinationFilter('')" class="px-3 py-1.5 rounded-lg transition flex items-center space-x-1.5 shrink-0 ${!selectedDestination ? activeCls : idleCls}">
      <span>All</span>
      <span class="opacity-70 text-[11px]">${baseDeals.length}</span>
    </button>
  `;

  html += `
    <button onclick="setDestinationFilter('__WISHLIST__')" class="px-3 py-1.5 rounded-lg transition flex items-center space-x-1.5 shrink-0 ${selectedDestination === '__WISHLIST__' ? 'bg-violet-500 text-white font-bold' : 'bg-slate-900 border border-violet-900/60 text-violet-300 hover:text-white hover:border-violet-600/70'}" title="Flights to countries marked Wishlist on your Travel Map (${wishlistCountriesCount})">
      <i class="fa-solid fa-star text-[10px] ${selectedDestination === '__WISHLIST__' ? 'text-white' : 'text-violet-400'}"></i>
      <span>Wishlist</span>
      <span class="opacity-80 text-[11px]">${wishlistDealsCount}</span>
    </button>
  `;

  if (pinnedCount > 0 || selectedDestination === '__PINNED__') {
    html += `
      <button onclick="setDestinationFilter('__PINNED__')" class="px-3 py-1.5 rounded-lg transition flex items-center space-x-1.5 shrink-0 ${selectedDestination === '__PINNED__' ? 'bg-amber-400 text-slate-950 font-bold' : idleCls}">
        <i class="fa-solid fa-star text-[10px] ${selectedDestination === '__PINNED__' ? 'text-slate-950' : 'text-amber-400'}"></i>
        <span>Saved</span>
        <span class="opacity-70 text-[11px]">${pinnedCount}</span>
      </button>
    `;
  }

  for (const dest of destinations) {
    const count = baseDeals.filter(d => dealMatchesSelectedDestination(d, dest)).length;
    const name = getDestinationDisplayName(dest);
    const flag = getDestinationFlag(dest);
    const isSelected = selectedDestination === dest;

    html += `
      <button onclick="setDestinationFilter('${escapeHtml(dest)}')" class="px-3 py-1.5 rounded-lg transition flex items-center space-x-1.5 shrink-0 whitespace-nowrap ${isSelected ? activeCls : idleCls}">
        <span>${flag} ${escapeHtml(name)}</span>
        <span class="opacity-70 text-[11px]">${count}</span>
      </button>
    `;
  }

  pillsContainer.innerHTML = html;
}

function updateMonthDropdown(destFilteredDeals) {
  const select = document.getElementById('filterMonth');
  if (!select) return;

  const monthCounts = {};
  for (const d of destFilteredDeals) {
    const ym = (d.departure_date || '').slice(0, 7);
    if (ym) monthCounts[ym] = (monthCounts[ym] || 0) + 1;
  }
  const months = Object.keys(monthCounts).sort();

  if (selectedMonth && !monthCounts[selectedMonth]) {
    selectedMonth = '';
  }

  let html = '<option value="">Any month</option>';
  for (const ym of months) {
    html += `<option value="${escapeHtml(ym)}" ${selectedMonth === ym ? 'selected' : ''}>${escapeHtml(formatMonthLabel(ym))} (${monthCounts[ym]})</option>`;
  }
  select.innerHTML = html;
  select.value = selectedMonth;
}

async function togglePinDeal(dealId) {
  try {
    const res = await fetch(`/api/deals/${dealId}/pin`, { method: 'PATCH' });
    if (!res.ok) throw new Error('Could not update saved trip');
    const updated = await res.json();
    const idx = masterDeals.findIndex(d => d.id === dealId);
    if (idx !== -1) masterDeals[idx] = updated;
    renderDeals();
    showToast(updated.is_pinned ? 'Saved to ★ Watchlist' : 'Removed from Saved');
  } catch (err) {
    showToast(err.message || 'Failed to update saved trip', true);
  }
}

async function verifySingleDeal(dealId) {
  const btn = document.getElementById(`verifyBtn-${dealId}`);
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = '<i class="fa-solid fa-circle-notch fa-spin text-[10px]"></i> Checking...';
  }

  try {
    const res = await fetch(`/api/deals/${dealId}/verify`, { method: 'POST' });
    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.detail || 'Verification failed');
    }

    const result = await res.json();
    if (result.deal) {
      const idx = masterDeals.findIndex(d => d.id === dealId);
      if (idx !== -1) {
        const updatedDeal = { ...result.deal };
        if (result.status_label) updatedDeal.status_label = result.status_label;
        if (result.old_price) updatedDeal.old_price = result.old_price;
        masterDeals[idx] = updatedDeal;
      }
      updatePriceDropsBanner();
      renderDeals();
      loadQuota(true);
      showToast(result.message || 'Checked live price', !result.verified);
    } else {
      showToast(result.message || 'Could not verify deal live', true);
      if (btn) {
        btn.disabled = false;
        btn.textContent = 'Check live';
      }
    }
  } catch (err) {
    showToast(err.message || 'Verification error', true);
    if (btn) {
      btn.disabled = false;
      btn.textContent = 'Check live';
    }
  }
}

function isAirportAlreadyTracked(airportCode) {
  return allTargets.some(
    t => t.destination_code === airportCode || (Array.isArray(t.airports) && t.airports.includes(airportCode))
  );
}

function renderDealCard(deal, options = {}) {
  const isExplore = Boolean(options.isExplore);
  const isPriceIncreased = deal.status === 'price_increased' || deal.status_label === 'price_increased';
  const origAp = deal.origin_airport || deal.origin;
  const destAp = deal.destination_airport || deal.destination;
  const airportSub = deal.destination_airport_name && deal.destination_airport_name !== destAp
    ? deal.destination_airport_name
    : '';
  const weekend = isWeekendTrip(deal.departure_date, deal.return_date, deal.duration_nights);

  // Price block: bold total price for this target/deal's passenger count (+ per-person breakdown if > 1)
  const pax = Math.max(1, parseInt(deal.adults || 1, 10));
  const displayPrice = deal.total_price != null ? Number(deal.total_price) : Number(deal.price) * pax;
  const perPersonPrice = Number(deal.price);
  const perPersonNote = pax > 1
    ? `<div class="text-[10px] text-slate-500">€${perPersonPrice.toFixed(2)}/pp · ${pax} adults</div>`
    : '';

  let priceHtml = '';
  if (isPriceIncreased) {
    const oldP = (deal.old_price || deal.previous_price || deal.price) * pax;
    priceHtml = `
      <div class="flex items-baseline justify-end gap-1.5">
        <span class="line-through text-slate-500 text-xs">€${Number(oldP).toFixed(0)}</span>
        <span class="text-rose-400 font-bold text-lg">€${displayPrice.toFixed(2)}</span>
      </div>
      ${perPersonNote}
    `;
  } else {
    const priceColor = deal.is_verified ? 'text-emerald-400' : 'text-white';
    let delta = '';
    if (deal.price_change !== null && deal.price_change !== undefined && Math.abs(deal.price_change) >= 1.0) {
      const totalDelta = Math.abs(deal.price_change * pax);
      delta = deal.price_change < 0
        ? `<span class="text-[10px] font-semibold text-emerald-400">↓€${totalDelta.toFixed(0)}</span>`
        : `<span class="text-[10px] font-semibold text-rose-400">↑€${totalDelta.toFixed(0)}</span>`;
    }
    priceHtml = `
      <div class="flex items-baseline justify-end gap-1.5">
        ${delta}
        <span class="text-lg font-extrabold ${priceColor}">€${displayPrice.toFixed(2)}</span>
      </div>
      ${perPersonNote}
    `;
  }

  // Minimal trust indicator (only show exceptions / actions)
  let trustHtml = '';
  if (isPriceIncreased) {
    trustHtml = `<span class="text-[11px] text-rose-400">Price jumped</span>`;
  } else if (deal.is_verified) {
    trustHtml = `<span class="text-[11px] text-emerald-400/90 inline-flex items-center gap-1"><span class="w-1.5 h-1.5 rounded-full bg-emerald-400"></span>Live</span>`;
  } else {
    trustHtml = deal.id
      ? `<span class="text-[11px] text-amber-300/90">Est.</span> · <button onclick="verifySingleDeal(${deal.id})" id="verifyBtn-${deal.id}" class="text-[11px] text-cyan-400 hover:text-cyan-300 underline cursor-pointer">Check live</button>`
      : `<span class="text-[11px] text-amber-300/90">Estimate</span>`;
  }

  // Only show historical low if current price is meaningfully higher
  const showBestLow = deal.lowest_price !== null && deal.lowest_price !== undefined && (deal.price - deal.lowest_price) >= 2.0;
  const stopsNote = !deal.is_direct ? ` · <span class="text-amber-300">${Math.max(deal.transfers || 0, deal.return_transfers || 0)} stop</span>` : '';
  const timeNote = deal.outbound_departure_time ? ` · ${escapeHtml(deal.outbound_departure_time)}` : '';
  const lowNote = showBestLow ? ` · Low €${Number(deal.lowest_price).toFixed(0)}` : '';
  const belowTypicalNote =
    deal.typical_month_price && deal.vs_typical_pct !== null && deal.vs_typical_pct <= -15
      ? ` · <span class="text-emerald-400/85" title="Typical ${escapeHtml(formatMonthLabel((deal.departure_date || '').slice(0, 7)))} median for ${escapeHtml(origAp)}→${escapeHtml(destAp)} is ~€${Number(deal.typical_month_price).toFixed(0)} (${deal.typical_sample_count || 0} trips)">${Math.abs(deal.vs_typical_pct)}% below typical</span>`
      : '';

  const depFormatted = formatShortDate(deal.departure_date);
  const retFormatted = formatShortDate(deal.return_date);
  const weekendTag = weekend
    ? `<span class="px-1.5 py-0.5 rounded text-[10px] font-medium bg-purple-950/70 text-purple-300 border border-purple-800/50">Weekend</span>`
    : '';

  // Headline: Airport pair (or Flag + City for Explore)
  const headlineHtml = isExplore
    ? `
      <div class="flex items-center gap-1.5 min-w-0">
        <span>${deal.destination_flag || '✈️'}</span>
        <span class="text-sm font-bold text-white truncate">${escapeHtml(deal.destination_city_name || airportSub || destAp)}</span>
      </div>
      <p class="text-[11px] text-slate-400 mt-0.5">${escapeHtml(origAp)} → ${escapeHtml(destAp)}</p>
    `
    : `
      <div class="flex items-center gap-1.5">
        <span class="text-sm font-bold text-white">${escapeHtml(origAp)}</span>
        <span class="text-cyan-500 text-xs">→</span>
        <span class="text-sm font-bold text-cyan-300">${escapeHtml(destAp)}</span>
      </div>
      ${airportSub ? `<p class="text-[11px] text-slate-400 truncate mt-0.5">${escapeHtml(airportSub)}</p>` : ''}
    `;

  // Single primary action + minimal icon buttons
  const isRyanair = deal.source === 'ryanair_direct' && deal.booking_url;
  const primaryBtn = isRyanair
    ? `<a href="${escapeHtml(deal.booking_url)}" target="_blank" rel="noopener noreferrer" class="flex-1 text-center py-1.5 px-3 rounded-lg bg-emerald-600/20 hover:bg-emerald-600/35 text-emerald-300 font-semibold text-xs border border-emerald-500/30 transition">Book on Ryanair</a>`
    : `<a href="${escapeHtml(deal.google_flights_url || '#')}" target="_blank" rel="noopener noreferrer" class="flex-1 text-center py-1.5 px-3 rounded-lg bg-blue-600/20 hover:bg-blue-600/35 text-blue-300 font-semibold text-xs border border-blue-500/30 transition">Google Flights</a>`;

  const secondaryLink = isRyanair
    ? `<a href="${escapeHtml(deal.google_flights_url || '#')}" target="_blank" rel="noopener noreferrer" class="py-1.5 px-2.5 rounded-lg bg-slate-800/80 hover:bg-slate-700 text-slate-400 hover:text-white text-xs transition" title="Open on Google Flights"><i class="fa-brands fa-google text-[11px]"></i></a>`
    : '';

  const pinBtn = !isExplore && deal.id
    ? `<button onclick="togglePinDeal(${deal.id})" class="py-1.5 px-2.5 rounded-lg ${deal.is_pinned ? 'bg-amber-500/20 text-amber-300' : 'bg-slate-800/80 hover:bg-slate-700 text-slate-400 hover:text-amber-300'} text-xs transition" title="${deal.is_pinned ? 'Unsave trip' : 'Save trip'}"><i class="${deal.is_pinned ? 'fa-solid' : 'fa-regular'} fa-star"></i></button>`
    : '';

  const historyBtn = !isExplore && deal.id
    ? `<button onclick="openPriceHistory(${deal.id})" class="py-1.5 px-2.5 rounded-lg bg-slate-800/80 hover:bg-slate-700 text-slate-400 hover:text-cyan-300 text-xs transition" title="Price history"><i class="fa-solid fa-chart-line"></i></button>`
    : '';

  const alreadyTracked = isExplore && isAirportAlreadyTracked(destAp);
  const trackBtn = isExplore
    ? alreadyTracked
      ? `<span class="py-1.5 px-2.5 rounded-lg bg-emerald-950/60 text-emerald-400 text-xs" title="Tracked"><i class="fa-solid fa-check"></i></span>`
      : `<button onclick="quickTrackExploreDestination('${escapeHtml(destAp)}', '${escapeHtml(deal.destination_city_name || airportSub || destAp)}', ${Math.ceil(deal.price + 10)})" class="py-1.5 px-2.5 rounded-lg bg-slate-800 hover:bg-cyan-900 text-cyan-300 text-xs transition" title="Track this city"><i class="fa-solid fa-plus"></i></button>`
    : '';

  const borderCls = isPriceIncreased
    ? 'border-rose-950/60 opacity-75'
    : deal.is_pinned
    ? 'border-amber-500/40'
    : 'border-slate-800/90 hover:border-slate-700';

  return `
    <div class="bg-slate-900/75 border ${borderCls} rounded-xl p-3.5 transition flex flex-col justify-between space-y-3">
      <div class="flex items-start justify-between gap-2">
        <div class="min-w-0">${headlineHtml}</div>
        <div class="text-right shrink-0">
          ${priceHtml}
          <div class="mt-0.5">${trustHtml}</div>
        </div>
      </div>

      <div class="space-y-1 text-xs">
        <div class="flex items-center justify-between gap-2">
          <span class="text-slate-200 font-medium">${escapeHtml(depFormatted)} → ${escapeHtml(retFormatted)}</span>
          <div class="flex items-center gap-1.5 shrink-0">
            ${weekendTag}
            <span class="text-slate-400 font-medium">${deal.duration_nights}n</span>
          </div>
        </div>
        <p class="text-[11px] text-slate-500 truncate">
          ${escapeHtml(deal.airline)}${timeNote}${stopsNote}${belowTypicalNote}${lowNote}
        </p>
      </div>

      <div class="flex items-center gap-1.5 pt-0.5">
        ${primaryBtn}
        ${secondaryLink}
        ${pinBtn}
        ${historyBtn}
        ${trackBtn}
      </div>
    </div>
  `;
}

function sortDealsList(deals, sortOption) {
  return [...deals].sort((a, b) => {
    if (sortOption === 'best_live') {
      if (Boolean(a.is_verified) !== Boolean(b.is_verified)) return a.is_verified ? -1 : 1;
      return a.price - b.price;
    }
    if (sortOption === 'price_asc') return a.price - b.price;
    if (sortOption === 'date_asc') return a.departure_date.localeCompare(b.departure_date);
    if (sortOption === 'duration_asc') return a.duration_nights - b.duration_nights;
    if (sortOption === 'drop_desc') return (a.price_change ?? 9999) - (b.price_change ?? 9999);
    return 0;
  });
}

function buildWishlistBannerHtml(showDealsAction = false) {
  const countries = wishlistCategoryData.countries || [];
  if (countries.length === 0) {
    return `
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex items-center gap-2 text-violet-200">
          <i class="fa-solid fa-star text-violet-400"></i>
          <span>No countries are on your Travel Map <strong>Wishlist</strong> yet. Mark countries as Wishlist on the Travel Map to automatically track flights here.</span>
        </div>
        <button onclick="switchTab('travel')" class="px-2.5 py-1 rounded-lg bg-violet-600/30 hover:bg-violet-600/50 text-violet-100 border border-violet-500/40 font-semibold transition shrink-0">
          <i class="fa-solid fa-earth-europe mr-1"></i>Open Travel Map
        </button>
      </div>
    `;
  }

  const chips = countries.map(c => {
    const noAp = !c.has_airports;
    return `
      <span class="inline-flex items-center gap-1 px-2 py-0.5 rounded-full ${noAp ? 'bg-slate-900/70 text-slate-400 border border-slate-800' : 'bg-violet-950/80 text-violet-200 border border-violet-700/50'}" title="${noAp ? 'No commercial airport in dataset' : `Airports: ${(c.airports || []).join(', ')}`}">
        <span>${escapeHtml(c.flag || '✈️')}</span>
        <span>${escapeHtml(c.name)}</span>
        ${c.deals_count > 0 ? `<span class="text-emerald-300 font-semibold">· ${c.deals_count}</span>` : (noAp ? '<span class="text-slate-500 text-[10px]">(no airport)</span>' : '')}
      </span>
    `;
  }).join('');

  return `
    <div class="flex flex-wrap items-center justify-between gap-2.5">
      <div class="flex flex-wrap items-center gap-1.5 min-w-0">
        <span class="text-violet-300 font-semibold flex items-center gap-1.5 mr-1">
          <i class="fa-solid fa-star text-violet-400"></i>
          <span>Travel Map Wishlist (${countries.length}):</span>
        </span>
        ${chips}
      </div>
      <div class="flex items-center gap-2 shrink-0">
        <button onclick="scanWishlistTargets()" class="px-2.5 py-1 rounded-lg bg-violet-600 hover:bg-violet-500 text-white font-semibold transition">
          <i class="fa-solid fa-rotate mr-1 text-[10px]"></i>Scan Wishlist
        </button>
        ${showDealsAction ? `<button onclick="openWishlistDeals()" class="px-2.5 py-1 rounded-lg bg-slate-900 hover:bg-slate-800 text-violet-200 border border-violet-800/60 font-medium transition">View in Deals</button>` : ''}
        <button onclick="switchTab('travel')" class="px-2.5 py-1 rounded-lg bg-slate-900 hover:bg-slate-800 text-slate-300 border border-slate-800 transition">
          Edit on Map
        </button>
      </div>
    </div>
  `;
}

function renderDeals() {
  const container = document.getElementById('dealsContainer');
  const sortOption = document.getElementById('sortOption')?.value || 'best_live';

  const baseDeals = getBaseFilteredDeals();
  renderQuickFilterPills(baseDeals);

  const wlBanner = document.getElementById('wishlistDealsBanner');
  if (wlBanner) {
    if (selectedDestination === '__WISHLIST__') {
      wlBanner.innerHTML = buildWishlistBannerHtml(false);
      wlBanner.classList.remove('hidden');
    } else {
      wlBanner.classList.add('hidden');
    }
  }

  const destFiltered = selectedDestination === '__PINNED__'
    ? masterDeals.filter(d => d.is_pinned)
    : baseDeals.filter(d => dealMatchesSelectedDestination(d, selectedDestination));

  updateMonthDropdown(destFiltered);

  const visibleDeals = selectedMonth
    ? destFiltered.filter(d => (d.departure_date || '').startsWith(selectedMonth))
    : destFiltered;

  const badge = document.getElementById('tabDealsBadge');
  if (badge) badge.textContent = visibleDeals.length;

  if (visibleDeals.length === 0) {
    if (selectedDestination === '__WISHLIST__') {
      const wlCountries = wishlistCategoryData.countries || [];
      if (wlCountries.length === 0) {
        container.innerHTML = `
          <div class="py-14 text-center text-slate-400 bg-slate-900/30 rounded-xl border border-violet-900/40 space-y-2.5">
            <i class="fa-solid fa-star text-2xl text-violet-400"></i>
            <p class="text-sm text-slate-200 font-medium">Your Travel Map Wishlist is empty</p>
            <p class="text-xs text-slate-500 max-w-md mx-auto">Click any country on the Travel Map and mark it as <span class="text-violet-300 font-medium">Wishlist</span> to automatically track flight deals to it here.</p>
            <button onclick="switchTab('travel')" class="mt-2 px-3.5 py-1.5 rounded-lg bg-violet-600 hover:bg-violet-500 text-white text-xs font-semibold transition">
              <i class="fa-solid fa-earth-europe mr-1.5"></i>Open Travel Map
            </button>
          </div>
        `;
      } else {
        const hasSubFilters = Boolean(
          selectedMonth ||
          document.getElementById('filterWeekendOnly')?.checked ||
          document.getElementById('filterVerifiedOnly')?.checked
        );
        container.innerHTML = `
          <div class="py-14 text-center text-slate-400 bg-slate-900/30 rounded-xl border border-violet-900/40 space-y-2.5">
            <i class="fa-solid fa-plane-departure text-2xl text-violet-400"></i>
            <p class="text-sm text-slate-200 font-medium">No flights found yet for your Wishlist countries</p>
            <p class="text-xs text-slate-500">Run a scan to fetch live fares for your ${wlCountries.length} wishlist ${wlCountries.length === 1 ? 'country' : 'countries'}.</p>
            <div class="flex items-center justify-center gap-2 pt-1">
              <button onclick="scanWishlistTargets()" class="px-3.5 py-1.5 rounded-lg bg-violet-600 hover:bg-violet-500 text-white text-xs font-semibold transition">
                <i class="fa-solid fa-rotate mr-1.5"></i>Scan Wishlist Now
              </button>
              ${hasSubFilters ? `<button onclick="resetDealFilters()" class="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-cyan-300 text-xs font-medium transition">Reset filters</button>` : ''}
            </div>
          </div>
        `;
      }
      return;
    }

    const hasFilters = Boolean(
      selectedDestination ||
      selectedMonth ||
      document.getElementById('filterWeekendOnly')?.checked ||
      document.getElementById('filterVerifiedOnly')?.checked
    );
    container.innerHTML = `
      <div class="py-14 text-center text-slate-500 bg-slate-900/30 rounded-xl border border-slate-800/80">
        <p class="text-sm text-slate-400">No deals match your current filters.</p>
        ${hasFilters ? `<button onclick="resetDealFilters()" class="mt-2.5 px-3 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-cyan-300 text-xs font-medium transition">Reset filters</button>` : ''}
      </div>
    `;
    return;
  }

  const groups = {};
  for (const deal of visibleDeals) {
    const groupKey = selectedDestination && selectedDestination !== '__PINNED__' && selectedDestination !== '__WISHLIST__'
      ? selectedDestination
      : deal.destination;
    if (!groups[groupKey]) groups[groupKey] = [];
    groups[groupKey].push(deal);
  }

  const destKeys = Object.keys(groups).sort((a, b) =>
    getDestinationDisplayName(a).localeCompare(getDestinationDisplayName(b))
  );

  let html = '';
  for (const destCode of destKeys) {
    const deals = sortDealsList(groups[destCode], sortOption);
    const target = allTargets.find(t => t.destination_code === destCode);
    const destName = getDestinationDisplayName(destCode);
    const flag = getDestinationFlag(destCode);
    const verifiedDeals = deals.filter(d => d.is_verified);
    const bestPool = verifiedDeals.length > 0 ? verifiedDeals : deals;
    const targetPax = Math.max(1, parseInt(target?.adults || bestPool[0]?.adults || 1, 10));
    const cheapestPrice = Math.min(...bestPool.map(d => d.price)) * targetPax;
    const countryHint = target?.kind === 'country' && target?.cities_summary
      ? `<span class="text-xs text-slate-500 font-normal">· ${escapeHtml(target.cities_summary)}</span>`
      : '';

    // Pick season-matched monthly median when a month filter is active, otherwise overall median across months
    let typicalPrice = target?.typical_median ?? null;
    let typicalLabel = 'typical';
    if (selectedMonth && Array.isArray(target?.monthly_baselines)) {
      const mEntry = target.monthly_baselines.find(b => b.month === selectedMonth);
      if (mEntry) {
        typicalPrice = mEntry.median_price;
        typicalLabel = `${formatMonthLabel(selectedMonth).split(' ')[0]} median`;
      }
    }
    const typicalTotal = typicalPrice ? typicalPrice * targetPax : null;
    const paxTag = targetPax > 1 ? ` (${targetPax} adults)` : '';
    const typicalBadge = typicalTotal
      ? `<span class="text-xs text-slate-400" title="Unfiltered monthly median round-trip fare for ${targetPax} ${targetPax === 1 ? 'adult' : 'adults'}">· ${escapeHtml(typicalLabel)} ~€${Number(typicalTotal).toFixed(0)}</span>`
      : '';

    html += `
      <div class="space-y-3">
        <div class="flex items-baseline justify-between gap-2 border-b border-slate-800/70 pb-2">
          <div class="flex items-baseline gap-2 flex-wrap">
            <span class="text-base">${flag}</span>
            <h2 class="text-sm font-bold text-white">${escapeHtml(destName)}</h2>
            ${countryHint}
            <span class="text-xs font-semibold text-emerald-400">from €${cheapestPrice.toFixed(2)}${escapeHtml(paxTag)}</span>
            ${typicalBadge}
            <button onclick="openRouteTrend('${escapeHtml(destCode)}')" class="text-[11px] text-slate-400 hover:text-cyan-300 transition inline-flex items-center gap-1" title="View monthly medians &amp; 30-day route price trend">
              <i class="fa-solid fa-chart-area text-[10px]"></i>
              <span>Trend</span>
            </button>
          </div>
          <span class="text-[11px] text-slate-500 shrink-0">
            ${deals.length} ${deals.length === 1 ? 'deal' : 'deals'}${target ? ` · limit €${Number(target.max_price).toFixed(0)}` : ''}
          </span>
        </div>

        <div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3.5">
          ${deals.map(d => renderDealCard(d)).join('')}
        </div>
      </div>
    `;
  }

  container.innerHTML = html;
}

function resetDealFilters() {
  selectedDestination = '';
  selectedMonth = '';
  const wk = document.getElementById('filterWeekendOnly');
  const vf = document.getElementById('filterVerifiedOnly');
  if (wk) wk.checked = false;
  if (vf) vf.checked = false;
  renderDeals();
}

// -------------------------------------------------------------
// Explore Anywhere
// -------------------------------------------------------------
async function loadExploreDeals() {
  exploreLoadedOnce = true;
  const container = document.getElementById('exploreContainer');
  const btn = document.getElementById('exploreBtn');
  const maxPrice = document.getElementById('exploreMaxPrice')?.value || 60;
  const minNights = document.getElementById('exploreMinNights')?.value || 2;
  const maxNights = document.getElementById('exploreMaxNights')?.value || 7;
  const months = document.getElementById('exploreMonths')?.value || 3;

  if (btn) btn.disabled = true;
  container.innerHTML = `
    <div class="col-span-full py-12 text-center text-slate-400 text-xs">
      <i class="fa-solid fa-circle-notch fa-spin text-lg text-emerald-400 mb-2"></i>
      <p>Searching live Ryanair fares from ${escapeHtml(appOrigin)}...</p>
    </div>
  `;

  try {
    const exploreAdults = document.getElementById('exploreAdults')?.value || '1';
    const params = new URLSearchParams({
      max_price: maxPrice,
      min_nights: minNights,
      max_nights: maxNights,
      months: months,
      adults: String(exploreAdults),
    });
    const res = await fetch(`/api/explore?${params.toString()}`);
    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.detail || 'Explore failed');
    }
    const data = await res.json();
    exploreDealsCache = data.deals || [];
    renderExploreDeals();
  } catch (err) {
    showToast(err.message || 'Explore failed', true);
    container.innerHTML = `<div class="col-span-full py-10 text-center text-rose-400 text-xs">${escapeHtml(err.message)}</div>`;
  } finally {
    if (btn) btn.disabled = false;
  }
}

function renderExploreDeals() {
  const container = document.getElementById('exploreContainer');
  if (!container) return;
  const weekendOnly = Boolean(document.getElementById('exploreWeekendOnly')?.checked);
  const maxPrice = document.getElementById('exploreMaxPrice')?.value || 60;

  const filtered = weekendOnly
    ? exploreDealsCache.filter(d => isWeekendTrip(d.departure_date, d.return_date, d.duration_nights))
    : exploreDealsCache;

  if (filtered.length === 0) {
    container.innerHTML = `
      <div class="col-span-full py-12 text-center text-slate-500 bg-slate-900/30 rounded-xl border border-slate-800/80 text-xs">
        No live round-trips found${weekendOnly ? ' on weekends' : ''} under €${escapeHtml(maxPrice)}.
      </div>
    `;
    return;
  }

  container.innerHTML = filtered.map(d => renderDealCard(d, { isExplore: true })).join('');
}

async function quickTrackExploreDestination(code, name, maxPrice) {
  const exploreAdults = Math.max(1, parseInt(document.getElementById('exploreAdults')?.value || '1', 10));
  try {
    const res = await fetch('/api/targets', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        query: name || code,
        max_price: maxPrice,
        adults: exploreAdults,
        min_nights: 2,
        max_nights: 7,
        window_months: 6,
        direct_only: true,
        enabled: true,
      }),
    });
    if (!res.ok) throw new Error('Could not save target');
    const saved = await res.json();
    await loadTargets();
    renderExploreDeals();
    showToast(`Tracking ${saved.destination_name} (≤ €${maxPrice}) — scanning...`);
    await runSingleTargetScan(saved.id, saved.destination_name, false);
  } catch (err) {
    showToast(err.message || 'Failed to add target', true);
  }
}

// -------------------------------------------------------------
// Price History Modal
// -------------------------------------------------------------
async function openPriceHistory(dealId) {
  const modal = document.getElementById('historyModal');
  const title = document.getElementById('historyTitle');
  const subtitle = document.getElementById('historySubtitle');
  const chartBox = document.getElementById('historyChartContainer');
  const tbody = document.getElementById('historyTableBody');

  modal.classList.remove('hidden');
  chartBox.innerHTML = '<p class="text-xs text-slate-400 text-center py-6"><i class="fa-solid fa-spinner fa-spin mr-1"></i> Loading...</p>';
  tbody.innerHTML = '';

  try {
    const res = await fetch(`/api/deals/${dealId}/history`);
    if (!res.ok) throw new Error('Failed to load price history');
    const data = await res.json();
    const deal = data.deal;
    const history = data.history || [];

    title.textContent = `${deal.origin_airport || deal.origin} → ${deal.destination_airport || deal.destination} · ${deal.airline}`;
    subtitle.textContent = `${formatShortDate(deal.departure_date)} → ${formatShortDate(deal.return_date)} (${deal.duration_nights}n) · €${Number(deal.price).toFixed(2)}`;

    chartBox.innerHTML = renderPriceSparkline(history);

    if (history.length === 0) {
      tbody.innerHTML = '<tr><td colspan="3" class="px-3 py-4 text-center text-slate-500">No snapshots yet.</td></tr>';
    } else {
      tbody.innerHTML = [...history].reverse().map(s => `
        <tr>
          <td class="px-3 py-2 text-slate-300">${escapeHtml(new Date(s.recorded_at).toLocaleString())}</td>
          <td class="px-3 py-2 text-slate-400">${escapeHtml(s.source)}</td>
          <td class="px-3 py-2 text-right font-semibold text-white">€${Number(s.price).toFixed(2)}</td>
        </tr>
      `).join('');
    }
  } catch (err) {
    chartBox.innerHTML = `<p class="text-xs text-rose-400 text-center py-4">${escapeHtml(err.message)}</p>`;
  }
}

function renderPriceSparkline(history) {
  if (!history || history.length === 0) {
    return '<p class="text-xs text-slate-500 text-center py-4">Not enough data points yet.</p>';
  }

  const prices = history.map(h => Number(h.price));
  const minP = Math.min(...prices);
  const maxP = Math.max(...prices);
  const w = 380;
  const h = 95;
  const padX = 18;
  const padY = 16;
  const span = maxP - minP || 1;

  const points = history.map((pt, idx) => {
    const x = history.length === 1 ? w / 2 : padX + (idx / (history.length - 1)) * (w - padX * 2);
    const y = h - padY - ((Number(pt.price) - minP) / span) * (h - padY * 2);
    return { x, y, price: Number(pt.price), verified: pt.is_verified };
  });

  const polyline = points.map(p => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' ');
  const dots = points.map(p =>
    `<circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="4" fill="${p.verified ? '#34d399' : '#fbbf24'}" stroke="#0f172a" stroke-width="1.5"><title>€${p.price.toFixed(2)}</title></circle>`
  ).join('');

  const hint = history.length === 1
    ? `<p class="text-[11px] text-slate-500 text-center mt-1.5">Tracking started — future scans will plot price changes here automatically.</p>`
    : '';

  return `
    <div class="flex items-center justify-between text-[11px] text-slate-400 mb-1">
      <span>Low <strong class="text-emerald-400">€${minP.toFixed(2)}</strong></span>
      <span>High <strong class="text-slate-200">€${maxP.toFixed(2)}</strong></span>
    </div>
    <svg viewBox="0 0 ${w} ${h}" class="w-full h-24 overflow-visible">
      <line x1="${padX}" y1="${h - padY}" x2="${w - padX}" y2="${h - padY}" stroke="#1e293b" stroke-dasharray="3 3" />
      <line x1="${padX}" y1="${padY}" x2="${w - padX}" y2="${padY}" stroke="#1e293b" stroke-dasharray="3 3" />
      ${points.length > 1 ? `<polyline fill="none" stroke="#22d3ee" stroke-width="2" stroke-linejoin="round" points="${polyline}" />` : ''}
      ${dots}
    </svg>
    ${hint}
  `;
}

function closeHistoryModal() {
  document.getElementById('historyModal')?.classList.add('hidden');
}

async function openRouteTrend(destCode) {
  const modal = document.getElementById('historyModal');
  const title = document.getElementById('historyTitle');
  const subtitle = document.getElementById('historySubtitle');
  const chartBox = document.getElementById('historyChartContainer');
  const tbody = document.getElementById('historyTableBody');

  modal.classList.remove('hidden');
  title.textContent = `${getDestinationFlag(destCode)} ${getDestinationDisplayName(destCode)} — 30-Day Trend`;
  subtitle.textContent = 'Loading route price trend...';
  chartBox.innerHTML = '<p class="text-xs text-slate-400 text-center py-6"><i class="fa-solid fa-spinner fa-spin mr-1"></i> Loading...</p>';
  tbody.innerHTML = '';

  try {
    const res = await fetch(`/api/routes/${encodeURIComponent(destCode)}/trend?days=30`);
    if (!res.ok) throw new Error('Failed to load route trend');
    const data = await res.json();
    const series = data.series || [];
    const baselines = data.monthly_baselines || [];

    const bestTxt = data.current_best != null ? `Now €${Number(data.current_best).toFixed(2)}` : 'No active deals';
    subtitle.textContent = [data.verdict, bestTxt].filter(Boolean).join(' · ');

    // Prefer plotting monthly medians across the year when we have multiple months, else daily scan series
    if (baselines.length >= 2) {
      const sparkInput = baselines.map(b => ({
        price: b.median_price,
        is_verified: true,
      }));
      chartBox.innerHTML = `<p class="text-[10px] uppercase tracking-wider text-slate-500 mb-1">Typical Monthly Median (${escapeHtml(formatMonthLabel(baselines[0].month))} – ${escapeHtml(formatMonthLabel(baselines[baselines.length - 1].month))})</p>` + renderPriceSparkline(sparkInput);
    } else {
      const sparkInput = series.map(s => ({
        price: s.verified_min ?? s.min_price,
        is_verified: s.verified_min != null,
      }));
      chartBox.innerHTML = renderPriceSparkline(sparkInput);
    }

    if (baselines.length > 0) {
      tbody.innerHTML = baselines.map(b => `
        <tr>
          <td class="px-3 py-2 text-slate-200 font-medium">${escapeHtml(formatMonthLabel(b.month))}</td>
          <td class="px-3 py-2 text-slate-400">Lowest €${Number(b.min_price).toFixed(2)} (${b.sample_count} trips)</td>
          <td class="px-3 py-2 text-right font-semibold text-cyan-300">~€${Number(b.median_price).toFixed(0)}</td>
        </tr>
      `).join('');
    } else if (series.length === 0) {
      tbody.innerHTML = '<tr><td colspan="3" class="px-3 py-4 text-center text-slate-500">No route baseline recorded yet. Run a scan to compute monthly medians.</td></tr>';
    } else {
      tbody.innerHTML = [...series].reverse().map(s => `
        <tr>
          <td class="px-3 py-2 text-slate-300">${escapeHtml(s.date)}</td>
          <td class="px-3 py-2 text-slate-400">Avg €${Number(s.avg_price).toFixed(2)} (${s.samples} samples)</td>
          <td class="px-3 py-2 text-right font-semibold text-emerald-400">€${Number(s.min_price).toFixed(2)}</td>
        </tr>
      `).join('');
    }
  } catch (err) {
    chartBox.innerHTML = `<p class="text-xs text-rose-400 text-center py-4">${escapeHtml(err.message)}</p>`;
  }
}

// -------------------------------------------------------------
// Targets Management
// -------------------------------------------------------------
function setTargetCategory(category) {
  selectedTargetCategory = category;
  renderTargets();
}

async function scanWishlistTargets() {
  const count = (wishlistCategoryData.countries || []).length;
  setScanningState(true, count ? `Scanning flights for ${count} wishlist ${count === 1 ? 'country' : 'countries'}...` : 'Scanning wishlist countries...');
  try {
    const res = await fetch('/api/targets/wishlist/scan', { method: 'POST' });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || 'Wishlist scan failed');
    }
    const result = await res.json();
    await Promise.all([loadTargets(), loadWishlistCategory(), loadDeals(), loadRuns(), loadProviderStatus()]);
    if (result.status === 'no_wishlist_countries') {
      showToast('Mark countries as Wishlist on the Travel Map first', true);
    } else if (result.status === 'no_scannable_targets') {
      showToast('No enabled wishlist targets with commercial airports to scan', true);
    } else {
      showToast(`Wishlist scan complete: found ${result.deals_found || 0} deals across ${result.routes_scanned || 0} targets`);
    }
  } catch (err) {
    showToast(err.message || 'Wishlist scan failed', true);
  } finally {
    setScanningState(false);
  }
}

async function loadTargets() {
  try {
    const res = await fetch('/api/targets');
    if (!res.ok) throw new Error('Failed to fetch targets');
    allTargets = await res.json();
    renderTargets();
    renderDeals();
  } catch (err) {
    console.error(err);
    showToast('Failed to load targets', true);
  }
}

function renderTargets() {
  const container = document.getElementById('targetsContainer');
  const pillsEl = document.getElementById('targetCategoryPills');
  const wlBanner = document.getElementById('wishlistTargetsBanner');
  const wlFlightsEl = document.getElementById('wishlistTargetsFlights');
  const scanWlBtn = document.getElementById('scanWishlistTargetsBtn');

  const activeCount = allTargets.filter(t => t.enabled).length;
  const badge = document.getElementById('tabTargetsBadge');
  if (badge) badge.textContent = activeCount;

  const customTargets = allTargets.filter(t => t.category !== 'wishlist');
  const wishlistTargets = allTargets.filter(t => t.is_wishlist || t.category === 'wishlist');
  const wlDeals = masterDeals.filter(d => dealMatchesSelectedDestination(d, '__WISHLIST__'));

  if (scanWlBtn) {
    scanWlBtn.classList.toggle('hidden', (wishlistCategoryData.countries || []).length === 0);
  }

  if (pillsEl) {
    const pillCls = (active, violet = false) => active
      ? (violet ? 'bg-violet-500 text-white font-bold' : 'bg-cyan-500 text-slate-950 font-bold')
      : (violet ? 'bg-slate-900 border border-violet-900/60 text-violet-300 hover:text-white hover:border-violet-600/70' : 'bg-slate-900 border border-slate-800 text-slate-400 hover:text-slate-200 hover:border-slate-700');
    pillsEl.innerHTML = `
      <button onclick="setTargetCategory('all')" class="px-3 py-1.5 rounded-lg transition inline-flex items-center gap-1.5 ${pillCls(selectedTargetCategory === 'all')}">
        <span>All</span><span class="opacity-75 text-[11px]">${allTargets.length}</span>
      </button>
      <button onclick="setTargetCategory('custom')" class="px-3 py-1.5 rounded-lg transition inline-flex items-center gap-1.5 ${pillCls(selectedTargetCategory === 'custom')}">
        <span>Custom</span><span class="opacity-75 text-[11px]">${customTargets.length}</span>
      </button>
      <button onclick="setTargetCategory('wishlist')" class="px-3 py-1.5 rounded-lg transition inline-flex items-center gap-1.5 ${pillCls(selectedTargetCategory === 'wishlist', true)}">
        <i class="fa-solid fa-star text-[10px]"></i>
        <span>Wishlist</span><span class="opacity-80 text-[11px]">${wishlistTargets.length}</span>
      </button>
    `;
  }

  if (wlBanner) {
    if (selectedTargetCategory === 'wishlist') {
      wlBanner.innerHTML = buildWishlistBannerHtml(true);
      wlBanner.classList.remove('hidden');
    } else {
      wlBanner.classList.add('hidden');
    }
  }

  const visibleTargets = selectedTargetCategory === 'wishlist'
    ? wishlistTargets
    : (selectedTargetCategory === 'custom' ? customTargets : allTargets);

  if (!visibleTargets || visibleTargets.length === 0) {
    if (selectedTargetCategory === 'wishlist') {
      container.innerHTML = `
        <div class="col-span-full py-10 text-center text-slate-400 bg-slate-900/30 rounded-xl border border-violet-900/40 space-y-2">
          <i class="fa-solid fa-star text-xl text-violet-400"></i>
          <p class="text-sm text-slate-200 font-medium">No Wishlist country targets yet</p>
          <p class="text-xs text-slate-500">Mark countries as <span class="text-violet-300 font-medium">Wishlist</span> on the Travel Map and they will appear here automatically.</p>
          <button onclick="switchTab('travel')" class="mt-1 px-3 py-1.5 rounded-lg bg-violet-600 hover:bg-violet-500 text-white text-xs font-semibold transition">
            <i class="fa-solid fa-earth-europe mr-1.5"></i>Open Travel Map
          </button>
        </div>
      `;
    } else {
      container.innerHTML = `
        <div class="col-span-full py-12 text-center text-slate-500 text-xs">
          No destinations tracked yet. Click "Add Destination" to pick a city or country.
        </div>
      `;
    }
  } else {
    const sorted = [...visibleTargets].sort((a, b) => a.destination_name.localeCompare(b.destination_name));

    container.innerHTML = sorted.map(t => {
      const isCountry = t.kind === 'country';
      const sub = isCountry ? `Top cities: ${t.cities_summary}` : `${t.destination_code}`;
      const windowStr = (t.date_from || t.date_to)
        ? `${t.date_from ? formatShortDate(t.date_from) : 'Now'} – ${t.date_to ? formatShortDate(t.date_to) : `+${t.window_months}m`}`
        : `${t.window_months}m`;
      const wkNote = t.weekends_only ? ' · Weekends' : '';
      const tPax = Math.max(1, parseInt(t.adults || 1, 10));
      const paxNote = tPax > 1 ? ` · ${tPax} adults` : '';
      const typicalNote = t.typical_median ? ` · typical ~€${Number(t.typical_median).toFixed(0)}/pp` : '';
      const targetDeals = masterDeals.filter(d => dealMatchesSelectedDestination(d, t.destination_code));
      const cheapest = targetDeals.length ? Math.min(...targetDeals.map(d => d.price)) * tPax : null;
      const wlBadge = t.is_wishlist
        ? `<span class="px-1.5 py-0.5 rounded-full text-[10px] font-semibold bg-violet-950/80 text-violet-300 border border-violet-700/50 inline-flex items-center gap-1 shrink-0"><i class="fa-solid fa-star text-[8px]"></i>Wishlist</span>`
        : '';
      return `
        <div class="bg-slate-900/75 border ${t.is_wishlist && t.enabled ? 'border-violet-800/60' : (t.enabled ? 'border-slate-800' : 'border-slate-900 opacity-55')} rounded-xl p-4 flex flex-col justify-between space-y-3">
          <div class="flex items-start justify-between gap-2">
            <div class="min-w-0">
              <div class="flex items-center gap-1.5 flex-wrap">
                <span>${t.flag || '✈️'}</span>
                <span class="text-sm font-bold text-white truncate">${escapeHtml(t.destination_name)}</span>
                ${wlBadge}
              </div>
              <p class="text-[11px] text-slate-500 mt-0.5 truncate">${escapeHtml(sub)}${escapeHtml(typicalNote)}</p>
            </div>
            <button onclick="toggleTarget(${t.id})" class="${t.enabled ? 'text-cyan-400' : 'text-slate-600'} hover:text-cyan-300 transition shrink-0" title="${t.enabled ? 'Pause tracking' : 'Resume tracking'}">
              <i class="fa-solid ${t.enabled ? 'fa-toggle-on' : 'fa-toggle-off'} text-lg"></i>
            </button>
          </div>

          <div class="flex items-center justify-between gap-2 text-xs">
            <p class="text-slate-300">
              <span class="font-semibold text-emerald-400">≤ €${Number(t.max_price).toFixed(0)}/pp</span>${escapeHtml(paxNote)}
              <span class="text-slate-600 mx-1">·</span>
              ${t.min_nights}–${t.max_nights}n
              <span class="text-slate-600 mx-1">·</span>
              ${escapeHtml(windowStr)}${wkNote}${t.direct_only ? '' : ' · any stops'}
            </p>
            ${cheapest !== null ? `<button onclick="setDestinationFilter('${escapeHtml(t.destination_code)}'); switchTab('deals');" class="shrink-0 px-2 py-0.5 rounded-full bg-emerald-950/70 hover:bg-emerald-900/70 text-emerald-300 border border-emerald-800/50 text-[11px] font-semibold transition" title="View discovered deals">${targetDeals.length} · from €${cheapest.toFixed(0)}</button>` : ''}
          </div>

          <div class="flex items-center justify-between pt-2 border-t border-slate-800/80 text-xs">
            <div class="flex items-center space-x-3">
              <button onclick="runSingleTargetScan(${t.id}, '${escapeHtml(t.destination_name)}', true)" class="text-cyan-400 hover:text-cyan-300 transition">
                Scan
              </button>
              <button onclick="runGoogleCalendarScan(${t.id}, '${escapeHtml(t.destination_name)}')" class="text-blue-400 hover:text-blue-300 transition" title="Spend 1 Google credit to pull 60 days of live all-airline fares (Wizz Air, Ryanair, etc.)">
                Google Cal (1cr)
              </button>
            </div>
            <div class="flex items-center space-x-3">
              <button onclick="openTargetModalById(${t.id})" class="text-slate-400 hover:text-white transition">Edit</button>
              <button onclick="deleteTarget(${t.id})" class="text-rose-400/80 hover:text-rose-400 transition">Remove</button>
            </div>
          </div>
        </div>
      `;
    }).join('');
  }

  // When viewing the Wishlist category inside Targets, display discovered flights for wishlist countries right below
  if (wlFlightsEl) {
    if (selectedTargetCategory === 'wishlist' && (wishlistCategoryData.countries || []).length > 0) {
      wlFlightsEl.classList.remove('hidden');
      const sortedWlDeals = sortDealsList(wlDeals, 'best_live');
      if (sortedWlDeals.length === 0) {
        wlFlightsEl.innerHTML = `
          <div class="flex items-center justify-between">
            <h3 class="text-xs font-semibold uppercase tracking-wide text-violet-300 flex items-center gap-1.5">
              <i class="fa-solid fa-plane-up text-violet-400"></i>
              <span>Flights to Wishlist Countries</span>
            </h3>
          </div>
          <div class="py-8 text-center text-xs text-slate-400 bg-slate-900/30 rounded-xl border border-slate-800/80 space-y-2">
            <p>No flights discovered for your wishlist countries yet.</p>
            <button onclick="scanWishlistTargets()" class="px-3 py-1.5 rounded-lg bg-violet-600 hover:bg-violet-500 text-white font-semibold transition">
              <i class="fa-solid fa-rotate mr-1.5 text-[10px]"></i>Scan Wishlist Now
            </button>
          </div>
        `;
      } else {
        const previewDeals = sortedWlDeals.slice(0, 12);
        wlFlightsEl.innerHTML = `
          <div class="flex items-center justify-between gap-2">
            <h3 class="text-xs font-semibold uppercase tracking-wide text-violet-300 flex items-center gap-1.5">
              <i class="fa-solid fa-plane-up text-violet-400"></i>
              <span>Flights to Wishlist Countries</span>
              <span class="px-1.5 py-0.5 rounded-full bg-violet-950/80 text-violet-200 text-[10px]">${sortedWlDeals.length}</span>
            </h3>
            <button onclick="openWishlistDeals()" class="text-xs text-cyan-400 hover:text-cyan-300 font-medium transition">
              Open full Wishlist filter in Deals &rarr;
            </button>
          </div>
          <div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3.5">
            ${previewDeals.map(d => renderDealCard(d)).join('')}
          </div>
        `;
      }
    } else {
      wlFlightsEl.classList.add('hidden');
      wlFlightsEl.innerHTML = '';
    }
  }
}

async function runGoogleCalendarScan(targetId, label) {
  setScanningState(true, `Running 60-day Google Flights Calendar scan for ${label} (1 credit)...`);
  try {
    const res = await fetch(`/api/targets/${targetId}/calendar-scan`, { method: 'POST' });
    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.detail || 'Google Calendar scan failed');
    }
    const result = await res.json();
    await Promise.all([loadDeals(), loadQuota(true)]);
    if (result.destination_code) {
      selectedDestination = result.destination_code;
      selectedMonth = '';
      switchTab('deals');
    }
    showToast(`Google Calendar: found ${result.deals_found || 0} live all-airline deals for ${label} (1 credit used)`);
  } catch (err) {
    showToast(err.message || 'Google Calendar scan failed', true);
  } finally {
    setScanningState(false);
  }
}

async function runSingleTargetScan(targetId, label, switchToDealsAfter = false) {
  setScanningState(true, `Scanning live flights for ${label}...`);
  try {
    const res = await fetch(`/api/targets/${targetId}/scan`, { method: 'POST' });
    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.detail || 'Target scan failed');
    }
    const result = await res.json();
    await Promise.all([loadDeals(), loadRuns(), loadProviderStatus()]);
    if (switchToDealsAfter && result.destination_code) {
      selectedDestination = result.destination_code;
      selectedMonth = '';
      switchTab('deals');
    }
    showToast(`Found ${result.deals_found || 0} deals for ${label}`);
  } catch (err) {
    showToast(err.message || `Scan failed for ${label}`, true);
  } finally {
    setScanningState(false);
  }
}

async function toggleTarget(id) {
  try {
    const res = await fetch(`/api/targets/${id}/toggle`, { method: 'PATCH' });
    if (!res.ok) throw new Error('Failed to toggle target');
    loadTargets();
  } catch (err) {
    showToast('Failed to update target', true);
  }
}

async function deleteTarget(id) {
  const target = allTargets.find(t => t.id === id);
  const promptMsg = target?.category === 'wishlist'
    ? `Remove ${target.destination_name} from Wishlist targets and your Travel Map wishlist?`
    : 'Remove this destination target?';
  if (!confirm(promptMsg)) return;
  try {
    const res = await fetch(`/api/targets/${id}`, { method: 'DELETE' });
    if (!res.ok) throw new Error('Failed to remove target');
    const result = await res.json().catch(() => ({}));
    if (selectedDestination) selectedDestination = '';
    await Promise.all([loadTargets(), loadWishlistCategory(), loadDeals()]);
    if (result.removed_from_wishlist && window.TravelMap?.reloadSummary) {
      window.TravelMap.reloadSummary();
    }
    showToast(result.removed_from_wishlist ? 'Removed from Wishlist targets & Travel Map' : 'Destination removed');
  } catch (err) {
    showToast('Failed to remove target', true);
  }
}

// -------------------------------------------------------------
// Target Modal & Autocomplete
// -------------------------------------------------------------
document.addEventListener('click', (event) => {
  const wrapper = document.getElementById('locationAutocompleteWrapper');
  if (wrapper && !wrapper.contains(event.target)) hideLocationSuggestions();
});

function hideLocationSuggestions() {
  document.getElementById('locationSuggestions')?.classList.add('hidden');
  activeSuggestionIndex = -1;
}

function onLocationSearchFocus() {
  const input = document.getElementById('targetSearchInput');
  if (!input || input.readOnly) return;
  fetchLocationSuggestions(input.value.trim());
}

function onLocationSearchInput(value) {
  const codeEl = document.getElementById('targetCode');
  const nameEl = document.getElementById('targetName');
  if (selectedLocationMeta && value.trim() !== selectedLocationMeta.name) {
    selectedLocationMeta = null;
    if (codeEl) codeEl.value = '';
    if (nameEl) nameEl.value = '';
    renderSelectedLocationSummary(null);
  }
  clearTimeout(locationSuggestTimer);
  locationSuggestTimer = setTimeout(() => fetchLocationSuggestions(value.trim()), 120);
}

async function fetchLocationSuggestions(query) {
  const box = document.getElementById('locationSuggestions');
  if (!box) return;
  try {
    const res = await fetch(`/api/locations/suggest?q=${encodeURIComponent(query)}&limit=8`);
    if (!res.ok) return;
    locationSuggestionsCache = await res.json();
    activeSuggestionIndex = -1;
    renderLocationSuggestions();
  } catch (err) {
    console.warn('Location suggestions failed:', err);
  }
}

function renderLocationSuggestions() {
  const box = document.getElementById('locationSuggestions');
  if (!box) return;

  if (!locationSuggestionsCache.length) {
    box.innerHTML = `<div class="px-3 py-3 text-xs text-slate-400">No matching city or country found.</div>`;
    box.classList.remove('hidden');
    return;
  }

  box.innerHTML = locationSuggestionsCache.map((item, idx) => {
    const badge = item.kind === 'country'
      ? `<span class="px-1.5 py-0.5 rounded text-[10px] font-semibold bg-purple-950 text-purple-300 shrink-0">Country · 3 cities</span>`
      : `<span class="px-1.5 py-0.5 rounded text-[10px] bg-slate-800 text-cyan-300 shrink-0">City</span>`;
    return `
      <button type="button" onmousedown="selectLocationSuggestion(${idx})" class="w-full text-left px-3 py-2 flex items-start justify-between gap-2 transition ${idx === activeSuggestionIndex ? 'bg-slate-800' : 'hover:bg-slate-800/70'}">
        <div class="min-w-0">
          <div class="flex items-center gap-1.5">
            <span>${item.flag || '✈️'}</span>
            <span class="font-semibold text-white text-xs truncate">${escapeHtml(item.name)}</span>
          </div>
          <p class="text-[11px] text-slate-400 mt-0.5 truncate">${escapeHtml(item.subtitle || '')}</p>
        </div>
        ${badge}
      </button>
    `;
  }).join('');

  box.classList.remove('hidden');
}

function selectLocationSuggestion(idx) {
  const item = locationSuggestionsCache[idx];
  if (!item) return;
  selectedLocationMeta = item;
  document.getElementById('targetSearchInput').value = item.name;
  document.getElementById('targetCode').value = item.code;
  document.getElementById('targetName').value = item.name;
  renderSelectedLocationSummary(item);
  hideLocationSuggestions();
}

function clearSelectedLocation() {
  selectedLocationMeta = null;
  const input = document.getElementById('targetSearchInput');
  if (input && !input.readOnly) {
    input.value = '';
    input.focus();
  }
  document.getElementById('targetCode').value = '';
  document.getElementById('targetName').value = '';
  renderSelectedLocationSummary(null);
}

function renderSelectedLocationSummary(item, locked = false) {
  const box = document.getElementById('selectedLocationSummary');
  if (!box) return;
  if (!item) {
    box.classList.add('hidden');
    box.innerHTML = '';
    return;
  }
  const clearBtn = locked
    ? ''
    : `<button type="button" onclick="clearSelectedLocation()" class="text-slate-400 hover:text-white px-1"><i class="fa-solid fa-xmark"></i></button>`;
  box.innerHTML = `
    <div class="min-w-0">
      <div class="flex items-center gap-1.5">
        <span>${item.flag || '✈️'}</span>
        <span class="font-semibold text-cyan-200 truncate">${escapeHtml(item.name)}</span>
      </div>
      <p class="text-[11px] text-slate-400 mt-0.5 truncate">${escapeHtml(item.subtitle || '')}</p>
    </div>
    ${clearBtn}
  `;
  box.classList.remove('hidden');
}

function onLocationSearchKeydown(event) {
  const box = document.getElementById('locationSuggestions');
  if (!box || box.classList.contains('hidden')) return;
  const count = locationSuggestionsCache.length;
  if (!count) return;
  if (event.key === 'ArrowDown') {
    event.preventDefault();
    activeSuggestionIndex = (activeSuggestionIndex + 1) % count;
    renderLocationSuggestions();
  } else if (event.key === 'ArrowUp') {
    event.preventDefault();
    activeSuggestionIndex = (activeSuggestionIndex - 1 + count) % count;
    renderLocationSuggestions();
  } else if (event.key === 'Enter' && activeSuggestionIndex >= 0) {
    event.preventDefault();
    selectLocationSuggestion(activeSuggestionIndex);
  }
}

function openTargetModalById(targetId) {
  openTargetModal(allTargets.find(t => t.id === targetId) || null);
}

function openTargetModal(targetData = null) {
  const modal = document.getElementById('targetModal');
  const title = document.getElementById('modalTitle');
  const submitBtn = document.getElementById('targetSubmitBtn');
  const isEditEl = document.getElementById('targetIsEdit');
  const searchInput = document.getElementById('targetSearchInput');
  const code = document.getElementById('targetCode');
  const name = document.getElementById('targetName');
  const price = document.getElementById('targetMaxPrice');
  const adultsEl = document.getElementById('targetAdults');
  const minN = document.getElementById('targetMinNights');
  const maxN = document.getElementById('targetMaxNights');
  const winM = document.getElementById('targetWindowMonths');
  const dateFrom = document.getElementById('targetDateFrom');
  const dateTo = document.getElementById('targetDateTo');
  const weekendsOnly = document.getElementById('targetWeekendsOnly');
  const directOnly = document.getElementById('targetDirectOnly');
  const enabled = document.getElementById('targetEnabled');

  hideLocationSuggestions();

  if (targetData) {
    title.textContent = 'Edit Destination';
    submitBtn.textContent = 'Save';
    isEditEl.value = 'true';
    isEditEl.dataset.prevAdults = String(targetData.adults || 1);
    code.value = targetData.destination_code;
    name.value = targetData.destination_name;
    searchInput.value = targetData.destination_name;
    searchInput.readOnly = true;
    selectedLocationMeta = {
      code: targetData.destination_code,
      name: targetData.destination_name,
      kind: targetData.kind || 'city',
      flag: targetData.flag || '✈️',
      subtitle: targetData.subtitle || targetData.destination_code,
    };
    renderSelectedLocationSummary(selectedLocationMeta, true);
    price.value = targetData.max_price;
    if (adultsEl) adultsEl.value = String(targetData.adults || 1);
    minN.value = targetData.min_nights;
    maxN.value = targetData.max_nights;
    winM.value = String(targetData.window_months);
    if (dateFrom) dateFrom.value = targetData.date_from || '';
    if (dateTo) dateTo.value = targetData.date_to || '';
    if (weekendsOnly) weekendsOnly.checked = Boolean(targetData.weekends_only);
    directOnly.checked = targetData.direct_only !== false;
    enabled.checked = targetData.enabled;
  } else {
    title.textContent = 'Add Destination';
    submitBtn.textContent = 'Save & Scan';
    isEditEl.value = 'false';
    isEditEl.dataset.prevAdults = '1';
    code.value = '';
    name.value = '';
    searchInput.value = '';
    searchInput.readOnly = false;
    selectedLocationMeta = null;
    renderSelectedLocationSummary(null);
    price.value = 75;
    if (adultsEl) adultsEl.value = '1';
    minN.value = 2;
    maxN.value = 7;
    winM.value = '6';
    if (dateFrom) dateFrom.value = '';
    if (dateTo) dateTo.value = '';
    if (weekendsOnly) weekendsOnly.checked = false;
    directOnly.checked = true;
    enabled.checked = true;
  }

  modal.classList.remove('hidden');
  if (!targetData) setTimeout(() => searchInput.focus(), 50);
}

function closeTargetModal() {
  hideLocationSuggestions();
  document.getElementById('targetModal')?.classList.add('hidden');
}

async function handleTargetFormSubmit(event) {
  event.preventDefault();
  const isEditEl = document.getElementById('targetIsEdit');
  const isEdit = isEditEl?.value === 'true';
  const prevAdults = parseInt(isEditEl?.dataset?.prevAdults || '1', 10);
  const searchVal = document.getElementById('targetSearchInput').value.trim();
  const codeVal = document.getElementById('targetCode').value.trim().toUpperCase();
  const nameVal = document.getElementById('targetName').value.trim();

  const dfVal = document.getElementById('targetDateFrom')?.value || null;
  const dtVal = document.getElementById('targetDateTo')?.value || null;
  const adultsVal = Math.max(1, Math.min(9, parseInt(document.getElementById('targetAdults')?.value || '1', 10)));
  const payload = {
    max_price: parseFloat(document.getElementById('targetMaxPrice').value),
    adults: adultsVal,
    min_nights: parseInt(document.getElementById('targetMinNights').value, 10),
    max_nights: parseInt(document.getElementById('targetMaxNights').value, 10),
    window_months: parseInt(document.getElementById('targetWindowMonths').value, 10),
    date_from: dfVal,
    date_to: dtVal,
    weekends_only: Boolean(document.getElementById('targetWeekendsOnly')?.checked),
    direct_only: Boolean(document.getElementById('targetDirectOnly')?.checked ?? true),
    enabled: Boolean(document.getElementById('targetEnabled')?.checked ?? true),
  };

  if (codeVal) {
    payload.destination_code = codeVal;
    payload.destination_name = nameVal || searchVal;
  } else {
    payload.query = searchVal;
  }

  try {
    const res = await fetch('/api/targets', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    if (!res.ok) {
      const errData = await res.json();
      throw new Error(errData.detail || 'Failed to save destination');
    }

    const saved = await res.json();
    closeTargetModal();
    await loadTargets();

    // Auto-scan newly added targets, OR when passenger count changed (to fetch exact live multi-seat bucket fares!)
    if ((!isEdit || adultsVal !== prevAdults) && saved.enabled) {
      await runSingleTargetScan(saved.id, saved.destination_name, true);
    } else {
      showToast(`Updated ${saved.destination_name}`);
      await loadDeals();
    }
  } catch (err) {
    showToast(err.message, true);
  }
}

// -------------------------------------------------------------
// Settings Modal
// -------------------------------------------------------------
async function openSettingsModal() {
  document.getElementById('settingsModal')?.classList.remove('hidden');
  refreshDesktopNotifyUi();
  try {
    const [res, quotaData] = await Promise.all([
      fetch('/api/settings'),
      loadQuota(true),
    ]);
    if (!res.ok) throw new Error('Could not load settings');
    const data = await res.json();

    document.getElementById('settingsOrigin').value = data.origin || appOrigin;
    const settingsAdultsEl = document.getElementById('settingsAdults');
    if (settingsAdultsEl) settingsAdultsEl.value = String(data.adults || appAdults);
    document.getElementById('settingsInterval').value = String(data.scan_interval_minutes || 360);
    document.getElementById('settingsVerifCap').value = data.max_verifications_per_scan || 5;

    // Populate API Quota breakdown
    const planEl = document.getElementById('settingsQuotaPlan');
    const quotaText = document.getElementById('settingsGoogleQuotaText');
    const quotaBar = document.getElementById('settingsGoogleQuotaBar');
    const gf = quotaData?.google_flights;
    if (gf && gf.mode === 'live' && gf.monthly_limit) {
      const rem = gf.remaining ?? 0;
      const lim = gf.monthly_limit;
      const pct = Math.max(0, Math.min(100, Math.round((rem / lim) * 100)));
      if (planEl) planEl.textContent = gf.plan_name || 'SerpApi';
      if (quotaText) quotaText.textContent = `${rem} / ${lim} left this month`;
      if (quotaBar) {
        quotaBar.style.width = `${pct}%`;
        quotaBar.className = `h-full rounded-full transition-all ${rem === 0 ? 'bg-rose-500' : pct <= 20 ? 'bg-amber-400' : 'bg-cyan-500'}`;
      }
    } else {
      if (planEl) planEl.textContent = '';
      if (quotaText) quotaText.textContent = gf?.configured ? 'Unavailable' : 'Not configured';
      if (quotaBar) quotaBar.style.width = '0%';
    }

    const tgStatus = document.getElementById('settingsTelegramStatus');
    const tgHint = document.getElementById('settingsTelegramHint');
    const tgBtn = document.getElementById('settingsTestAlertBtn');

    if (data.telegram_configured) {
      tgStatus.className = 'text-[11px] px-2 py-0.5 rounded-full bg-emerald-950 text-emerald-400 font-semibold';
      tgStatus.textContent = 'Connected';
      tgHint.textContent = 'Automatic alerts enabled for new deals and price drops ≥ €2.';
      tgBtn.classList.remove('hidden');
    } else {
      tgStatus.className = 'text-[11px] px-2 py-0.5 rounded-full bg-slate-800 text-slate-400';
      tgStatus.textContent = 'Off';
      tgHint.textContent = 'Add TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID to .env to enable phone alerts.';
      tgBtn.classList.add('hidden');
    }
  } catch (err) {
    showToast(err.message || 'Failed to load settings', true);
  }
}

function closeSettingsModal() {
  document.getElementById('settingsModal')?.classList.add('hidden');
}

async function handleSettingsFormSubmit(event) {
  event.preventDefault();
  const payload = {
    origin: document.getElementById('settingsOrigin').value.trim(),
    scan_interval_minutes: parseInt(document.getElementById('settingsInterval').value, 10),
    max_verifications_per_scan: parseInt(document.getElementById('settingsVerifCap').value, 10),
  };

  try {
    const res = await fetch('/api/settings', {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.detail || 'Could not save settings');
    }
    const updated = await res.json();
    const originChanged = updated.origin !== appOrigin;
    syncOriginText(updated.origin);
    closeSettingsModal();
    await loadProviderStatus();
    if (originChanged) {
      exploreLoadedOnce = false;
      showToast(`Origin changed to ${updated.origin}. Click Scan to refresh deals.`);
    } else {
      showToast('Settings saved');
    }
  } catch (err) {
    showToast(err.message || 'Failed to save settings', true);
  }
}

// -------------------------------------------------------------
// Scan History & Alerts
// -------------------------------------------------------------
async function loadRuns() {
  try {
    const res = await fetch('/api/runs?limit=20');
    if (!res.ok) return;
    const runs = await res.json();
    renderRuns(runs);

    const lastEl = document.getElementById('lastScanCompact');
    if (lastEl && runs.length > 0) {
      lastKnownRunId = runs[0].id;
      lastEl.textContent = `Updated ${formatRelativeTime(runs[0].started_at)}`;
    }
  } catch (err) {
    console.error(err);
  }
}

function renderRuns(runs) {
  const tbody = document.getElementById('runsTableBody');
  if (!runs || runs.length === 0) {
    tbody.innerHTML = `<tr><td colspan="5" class="px-4 py-8 text-center text-slate-500">No scans yet.</td></tr>`;
    return;
  }

  tbody.innerHTML = runs.map(r => {
    const badge = r.status === 'completed'
      ? `<span class="text-emerald-400">Completed</span>`
      : r.status === 'running'
      ? `<span class="text-cyan-400">Running</span>`
      : `<span class="text-rose-400">Failed</span>`;
    return `
      <tr class="hover:bg-slate-800/30">
        <td class="px-4 py-2.5 text-slate-200">${escapeHtml(new Date(r.started_at).toLocaleString())}</td>
        <td class="px-4 py-2.5 text-center font-medium">${badge}</td>
        <td class="px-4 py-2.5 text-right text-slate-300">${r.routes_scanned}</td>
        <td class="px-4 py-2.5 text-right font-semibold text-white">${r.deals_found}</td>
        <td class="px-4 py-2.5 text-slate-500 truncate max-w-xs">${escapeHtml(r.error_message || '—')}</td>
      </tr>
    `;
  }).join('');
}

async function sendTestAlert() {
  try {
    const res = await fetch('/api/alerts/test', { method: 'POST' });
    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.detail || 'Test alert failed');
    }
    showToast('Telegram test alert sent');
  } catch (err) {
    showToast(err.message || 'Failed to send test alert', true);
  }
}

// -------------------------------------------------------------
// Manual Full Scan
// -------------------------------------------------------------
async function triggerManualScan() {
  const shouldVerify = Boolean(document.getElementById('scanVerifyCheckbox')?.checked);
  setScanningState(true, `Scanning active targets from ${appOrigin}...`);

  const prevMap = { ...lastSeenPricesById };
  try {
    const res = await fetch(`/api/scan?verify=${shouldVerify}`, { method: 'POST' });
    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.detail || 'Scan failed');
    }
    const result = await res.json();
    showToast(`Scan complete — ${result.deals_found || 0} deals found`);
    await Promise.all([loadDeals(), loadRuns(), loadTargets(), loadProviderStatus(), loadQuota(shouldVerify)]);
    maybeNotifyPriceDrops(prevMap, masterDeals);
  } catch (err) {
    showToast(err.message || 'Scan failed', true);
  } finally {
    setScanningState(false);
  }
}
