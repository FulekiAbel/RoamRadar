/**
 * RoamRadar Frontend Controller
 */

let allDeals = [];
let allTargets = [];

const DESTINATION_META = {
  LON: { name: "London", flag: "🇬🇧" },
  FCO: { name: "Rome", flag: "🇮🇹" },
  PAR: { name: "Paris", flag: "🇫🇷" },
  BRU: { name: "Brussels", flag: "🇧🇪" },
  VCE: { name: "Venice", flag: "🇮🇹" },
  BCN: { name: "Barcelona", flag: "🇪🇸" },
  MAD: { name: "Madrid", flag: "🇪🇸" },
  AMS: { name: "Amsterdam", flag: "🇳🇱" },
  BER: { name: "Berlin", flag: "🇩🇪" },
  MXP: { name: "Milan", flag: "🇮🇹" },
};

// Initialize dashboard on load
document.addEventListener('DOMContentLoaded', () => {
  initDashboard();
});

async function initDashboard() {
  await Promise.all([
    loadProviderStatus(),
    loadTargets(),
    loadDeals(),
    loadRuns(),
  ]);
}

async function loadProviderStatus() {
  const pill = document.getElementById('providerStatusPill');
  if (!pill) return;
  try {
    const res = await fetch('/api/status');
    if (!res.ok) throw new Error('Status request failed');
    const data = await res.json();
    if (data.discovery_mode === 'live') {
      pill.className = 'px-2.5 py-0.5 text-xs font-semibold rounded-full bg-emerald-950/70 text-emerald-400 border border-emerald-800/80 flex items-center space-x-1.5';
      pill.title = 'Connected to Travelpayouts live data API';
      pill.innerHTML = '<span class="inline-block w-2 h-2 rounded-full bg-emerald-400 animate-pulse"></span><span>Live Flight Data</span>';
    } else {
      pill.className = 'px-2.5 py-0.5 text-xs font-semibold rounded-full bg-amber-950/70 text-amber-400 border border-amber-800/80 flex items-center space-x-1.5 cursor-help';
      pill.title = 'No API keys configured in .env. Showing simulated test flights.';
      pill.innerHTML = '<i class="fa-solid fa-triangle-exclamation text-amber-400 text-[10px]"></i><span>Demo / Mock Data</span>';
    }
  } catch (err) {
    console.warn('Could not load provider status:', err);
  }
}

// -------------------------------------------------------------
// Tab Switching
// -------------------------------------------------------------
function switchTab(tabName) {
  const tabs = ['deals', 'targets', 'runs'];
  tabs.forEach(tab => {
    const btn = document.getElementById(`tab${tab.charAt(0).toUpperCase() + tab.slice(1)}`);
    const panel = document.getElementById(`panel${tab.charAt(0).toUpperCase() + tab.slice(1)}`);

    if (tab === tabName) {
      btn.className = 'pb-3 border-b-2 border-cyan-400 text-cyan-400 flex items-center space-x-2 font-semibold';
      panel.classList.remove('hidden');
    } else {
      btn.className = 'pb-3 border-b-2 border-transparent text-slate-400 hover:text-slate-200 flex items-center space-x-2';
      panel.classList.add('hidden');
    }
  });

  if (tabName === 'deals') loadDeals();
  if (tabName === 'targets') loadTargets();
  if (tabName === 'runs') loadRuns();
}

// -------------------------------------------------------------
// Toast Notification
// -------------------------------------------------------------
let toastTimer = null;
function showToast(message, isError = false) {
  const toast = document.getElementById('toast');
  const msgEl = document.getElementById('toastMsg');
  const iconEl = document.getElementById('toastIcon');

  clearTimeout(toastTimer);
  msgEl.textContent = message;

  if (isError) {
    iconEl.className = 'fa-solid fa-triangle-exclamation text-rose-400';
  } else {
    iconEl.className = 'fa-solid fa-circle-check text-cyan-400';
  }

  toast.classList.remove('translate-y-20', 'opacity-0', 'pointer-events-none');

  toastTimer = setTimeout(() => {
    toast.classList.add('translate-y-20', 'opacity-0', 'pointer-events-none');
  }, 4000);
}

// -------------------------------------------------------------
// Deals Management, Grouping & Rendering
// -------------------------------------------------------------
function setDestinationFilter(dest) {
  const select = document.getElementById('filterDestination');
  if (select) select.value = dest;
  loadDeals();
}

function onDestinationSelectChange() {
  loadDeals();
}

async function loadDeals() {
  const destSelect = document.getElementById('filterDestination');
  const destFilter = destSelect ? destSelect.value : '';

  let url = `/api/deals?limit=500`;
  if (destFilter) url += `&destination=${encodeURIComponent(destFilter)}`;

  try {
    const res = await fetch(url);
    if (!res.ok) throw new Error('Failed to fetch deals');
    allDeals = await res.json();
    renderDeals();
    updateDealsMetrics();
  } catch (err) {
    console.error('Error fetching deals:', err);
    showToast('Failed to load deals', true);
  }
}

function renderQuickFilterPills() {
  const pillsContainer = document.getElementById('quickFilterPills');
  if (!pillsContainer) return;

  const currentFilter = document.getElementById('filterDestination').value;

  // Count deals per destination
  const counts = {};
  for (const deal of allDeals) {
    counts[deal.destination] = (counts[deal.destination] || 0) + 1;
  }

  // Collect destination codes from targets and deals
  const destSet = new Set(Object.keys(counts));
  allTargets.forEach(t => destSet.add(t.destination_code));
  const destinations = Array.from(destSet).sort();

  const allActive = !currentFilter
    ? 'bg-cyan-500 text-white font-bold shadow-sm shadow-cyan-500/20'
    : 'bg-slate-900 border border-slate-800 text-slate-400 hover:text-slate-200 hover:border-slate-700';

  let html = `
    <button onclick="setDestinationFilter('')" class="px-3 py-1.5 rounded-lg text-xs transition flex items-center space-x-1.5 shrink-0 ${allActive}">
      <span>All Flights</span>
      <span class="px-1.5 py-0.2 rounded-full text-[10px] bg-slate-800/80 text-cyan-200">${allDeals.length}</span>
    </button>
  `;

  for (const dest of destinations) {
    const meta = DESTINATION_META[dest];
    const target = allTargets.find(t => t.destination_code === dest);
    const name = meta?.name || target?.destination_name || dest;
    const flag = meta?.flag || '✈️';
    const count = counts[dest] || 0;
    const isSelected = currentFilter === dest;
    const pillClass = isSelected
      ? 'bg-cyan-500 text-white font-bold shadow-sm shadow-cyan-500/20'
      : 'bg-slate-900 border border-slate-800 text-slate-400 hover:text-slate-200 hover:border-slate-700';

    html += `
      <button onclick="setDestinationFilter('${dest}')" class="px-3 py-1.5 rounded-lg text-xs transition flex items-center space-x-1.5 shrink-0 whitespace-nowrap ${pillClass}">
        <span>${flag} ${name}</span>
        <span class="px-1.5 py-0.2 rounded-full text-[10px] bg-slate-800/80 text-cyan-200">${count}</span>
      </button>
    `;
  }

  pillsContainer.innerHTML = html;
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
      throw new Error(err.detail || 'Verification request failed');
    }

    const result = await res.json();
    if (result.deal) {
      const idx = allDeals.findIndex(d => d.id === dealId);
      if (idx !== -1) {
        const updatedDeal = { ...result.deal };
        if (result.status_label) updatedDeal.status_label = result.status_label;
        if (result.old_price) updatedDeal.old_price = result.old_price;
        allDeals[idx] = updatedDeal;
      }
      renderDeals();
      updateDealsMetrics();

      if (result.verified) {
        showToast(result.message || 'Deal verified live on Google Flights!');
      } else if (result.status_label === 'price_increased') {
        showToast(result.message, true);
      } else {
        showToast(result.message || 'Could not verify deal live', true);
      }
    } else {
      showToast(result.message || 'Could not verify deal live', true);
      if (btn) {
        btn.disabled = false;
        btn.textContent = 'Check Live';
      }
    }
  } catch (err) {
    console.error(err);
    showToast(err.message || 'Verification error', true);
    if (btn) {
      btn.disabled = false;
      btn.textContent = 'Check Live';
    }
  }
}

function renderDealCard(deal) {
  const isVerified = deal.is_verified;
  const isPriceIncreased = deal.status_label === 'price_increased' || (deal.old_price && deal.price > deal.old_price * 1.15);

  let badgeHtml = '';
  let priceHtml = '';

  if (isPriceIncreased) {
    const oldPriceFormatted = deal.old_price ? deal.old_price.toFixed(2) : deal.price.toFixed(2);
    priceHtml = `
      <div class="flex items-baseline justify-end">
        <span class="line-through text-slate-500 text-xs mr-1.5 font-medium">€${oldPriceFormatted}</span>
        <span class="text-rose-400 font-black text-xl">€${deal.price.toFixed(2)}</span>
      </div>
    `;
    badgeHtml = `
      <div class="flex flex-col items-end space-y-0.5">
        <span class="inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-semibold bg-rose-950/80 text-rose-300 border border-rose-800/80 shadow-sm">
          <i class="fa-solid fa-arrow-trend-up mr-1 text-rose-400"></i> Price Jumped
        </span>
        <span class="text-[10px] text-slate-500 italic">Expired Deal</span>
      </div>
    `;
  } else if (isVerified) {
    priceHtml = `<span class="text-xl font-black text-emerald-400">€${deal.price.toFixed(2)}</span>`;
    badgeHtml = `
      <span class="inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-semibold bg-emerald-950 text-emerald-400 border border-emerald-800/60 shadow-sm">
        <i class="fa-solid fa-circle-check mr-1 text-emerald-400"></i> Verified Live
      </span>
    `;
  } else {
    priceHtml = `<span class="text-xl font-black text-slate-200">€${deal.price.toFixed(2)}</span>`;
    badgeHtml = `
      <div class="inline-flex items-center space-x-1.5">
        <span class="inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-medium bg-slate-800 text-slate-300 border border-slate-700/80">
          <i class="fa-solid fa-bolt mr-1 text-cyan-400"></i> Deal Found
        </span>
        <button onclick="verifySingleDeal(${deal.id})" id="verifyBtn-${deal.id}" class="text-[11px] font-medium text-cyan-400 hover:text-cyan-300 underline transition cursor-pointer" title="Verify exact fares on Google Flights">
          Check Live
        </button>
      </div>
    `;
  }

  const googleFlightsBtn = `
    <a href="${deal.google_flights_url || '#'}" target="_blank" rel="noopener noreferrer" class="flex-1 text-center py-2 px-3 rounded-lg bg-blue-600/20 hover:bg-blue-600/35 text-blue-300 font-semibold text-xs border border-blue-500/30 transition flex items-center justify-center space-x-1.5" title="Search exact dates on Google Flights">
      <i class="fa-brands fa-google text-[11px]"></i>
      <span>Google Flights</span>
      <i class="fa-solid fa-arrow-up-right-from-square text-[9px] opacity-70"></i>
    </a>
  `;

  const aviasalesBtn = deal.booking_url
    ? `<a href="${deal.booking_url}" target="_blank" rel="noopener noreferrer" class="text-center py-2 px-3 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 font-semibold text-xs border border-slate-700 transition flex items-center justify-center space-x-1" title="View on Aviasales">
         <span>Aviasales</span>
         <i class="fa-solid fa-arrow-up-right-from-square text-[9px] opacity-70"></i>
       </a>`
    : '';

  return `
    <div class="bg-slate-900 border ${isPriceIncreased ? 'border-rose-950/60 opacity-80' : 'border-slate-800 hover:border-slate-700/80'} rounded-2xl p-4 shadow-sm hover:shadow-md transition-all duration-200 flex flex-col justify-between space-y-3.5">
      <div class="flex items-start justify-between">
        <div>
          <div class="flex items-center space-x-2">
            <span class="text-base font-extrabold text-white">${deal.origin}</span>
            <i class="fa-solid fa-arrow-right text-xs text-cyan-400"></i>
            <span class="text-base font-extrabold text-cyan-300">${deal.destination}</span>
          </div>
          <p class="text-xs text-slate-400 mt-0.5">${deal.airline} ${deal.flight_number ? `(${deal.flight_number})` : ''}</p>
        </div>
        <div class="text-right">
          ${priceHtml}
          <div class="mt-1">${badgeHtml}</div>
        </div>
      </div>

      <div class="bg-slate-950/60 border border-slate-800/80 rounded-xl p-2.5 text-xs grid grid-cols-2 gap-2 text-slate-300">
        <div>
          <span class="text-[10px] uppercase tracking-wider text-slate-500 block">Travel Dates</span>
          <span class="font-medium text-slate-200">${deal.departure_date}</span>
          <span class="text-slate-500 text-[10px] block">➔ ${deal.return_date}</span>
        </div>
        <div class="text-right">
          <span class="text-[10px] uppercase tracking-wider text-slate-500 block">Duration</span>
          <span class="font-bold text-slate-200">${deal.duration_nights} nights stay</span>
          <span class="text-[10px] text-slate-500 block">Round-trip</span>
        </div>
      </div>

      <div class="flex items-center space-x-2 pt-0.5">
        ${googleFlightsBtn}
        ${aviasalesBtn}
      </div>
    </div>
  `;
}

function renderDeals() {
  const container = document.getElementById('dealsContainer');
  const sortOption = document.getElementById('sortOption').value;
  const currentFilter = document.getElementById('filterDestination').value;

  renderQuickFilterPills();

  if (!allDeals || allDeals.length === 0) {
    container.innerHTML = `
      <div class="py-16 text-center text-slate-500 bg-slate-900/30 rounded-2xl border border-slate-800">
        <i class="fa-solid fa-plane-slash text-3xl text-slate-600 mb-2"></i>
        <p class="text-sm font-medium text-slate-400">No qualifying deals discovered yet</p>
        <p class="text-xs text-slate-600 mt-1">Click "Scan Now" to sweep available flights across targets.</p>
      </div>
    `;
    document.getElementById('tabDealsBadge').textContent = '0';
    return;
  }

  // Filter deals based on destination
  const filteredDeals = currentFilter
    ? allDeals.filter(d => d.destination === currentFilter)
    : allDeals;

  document.getElementById('tabDealsBadge').textContent = filteredDeals.length;

  if (filteredDeals.length === 0) {
    container.innerHTML = `
      <div class="py-12 text-center text-slate-500 bg-slate-900/30 rounded-2xl border border-slate-800">
        <p class="text-sm font-medium text-slate-400">No deals found matching the current filter (${currentFilter})</p>
        <button onclick="setDestinationFilter('')" class="mt-2 text-xs text-cyan-400 underline hover:text-cyan-300">View all destinations</button>
      </div>
    `;
    return;
  }

  // Group deals by destination code
  const groups = {};
  for (const deal of filteredDeals) {
    if (!groups[deal.destination]) groups[deal.destination] = [];
    groups[deal.destination].push(deal);
  }

  // Sort destination groups alphabetically
  const destKeys = Object.keys(groups).sort();

  let html = '';

  for (const destCode of destKeys) {
    const deals = groups[destCode];

    // Sort deals in this group according to selected sort option
    deals.sort((a, b) => {
      if (sortOption === 'price_asc') return a.price - b.price;
      if (sortOption === 'date_asc') return a.departure_date.localeCompare(b.departure_date);
      if (sortOption === 'duration_asc') return a.duration_nights - b.duration_nights;
      return 0;
    });

    const meta = DESTINATION_META[destCode];
    const target = allTargets.find(t => t.destination_code === destCode);
    const destName = meta?.name || target?.destination_name || destCode;
    const flag = meta?.flag || '✈️';
    const cheapestPrice = Math.min(...deals.map(d => d.price));

    const ceilingBadge = target
      ? `<span class="px-2.5 py-0.5 rounded-full text-xs bg-slate-800 text-slate-400 border border-slate-700">Threshold: ≤ €${target.max_price.toFixed(2)}</span>`
      : '';

    html += `
      <div class="space-y-3.5">
        <!-- Destination Section Header -->
        <div class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800/80 pb-2.5">
          <div class="flex items-center space-x-2.5">
            <span class="text-xl">${flag}</span>
            <div>
              <div class="flex items-center space-x-2">
                <h3 class="text-base font-bold text-white">${destName}</h3>
                <span class="font-mono text-xs text-cyan-400 font-semibold">(${destCode})</span>
              </div>
              <p class="text-[11px] text-slate-500">Round trips from BUD</p>
            </div>
          </div>

          <div class="flex items-center space-x-2 flex-wrap gap-y-1">
            <span class="px-2.5 py-0.5 rounded-full text-xs font-semibold bg-cyan-950 text-cyan-300 border border-cyan-800/60">
              ${deals.length} ${deals.length === 1 ? 'Deal' : 'Deals'}
            </span>
            <span class="px-2.5 py-0.5 rounded-full text-xs font-bold bg-emerald-950 text-emerald-400 border border-emerald-800/60">
              Cheapest: €${cheapestPrice.toFixed(2)}
            </span>
            ${ceilingBadge}
          </div>
        </div>

        <!-- Cards Grid for this Destination -->
        <div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          ${deals.map(d => renderDealCard(d)).join('')}
        </div>
      </div>
    `;
  }

  container.innerHTML = html;
}

function updateDealsMetrics() {
  document.getElementById('metricDeals').textContent = allDeals.length;
  if (allDeals.length > 0) {
    const minPrice = Math.min(...allDeals.map(d => d.price));
    document.getElementById('metricCheapest').textContent = `€${minPrice.toFixed(2)}`;
  } else {
    document.getElementById('metricCheapest').textContent = '—';
  }
}

// -------------------------------------------------------------
// Targets Management
// -------------------------------------------------------------
async function loadTargets() {
  try {
    const res = await fetch('/api/targets');
    if (!res.ok) throw new Error('Failed to fetch targets');
    allTargets = await res.json();
    renderTargets();
    updateFilterDropdown();
  } catch (err) {
    console.error('Error fetching targets:', err);
    showToast('Failed to load targets', true);
  }
}

function renderTargets() {
  const container = document.getElementById('targetsContainer');
  const activeCount = allTargets.filter(t => t.enabled).length;
  document.getElementById('metricTargets').textContent = activeCount;

  if (!allTargets || allTargets.length === 0) {
    container.innerHTML = `
      <div class="col-span-full py-12 text-center text-slate-500">
        <p>No search targets defined yet. Click "Add Destination" to create one.</p>
      </div>
    `;
    return;
  }

  container.innerHTML = allTargets.map(t => {
    const statusBg = t.enabled ? 'border-cyan-500/30' : 'border-slate-800 opacity-60';
    return `
      <div class="bg-slate-900 border ${statusBg} rounded-2xl p-4 shadow-sm flex flex-col justify-between space-y-3">
        <div class="flex items-start justify-between">
          <div>
            <div class="flex items-center space-x-2">
              <span class="text-lg font-black text-white">${t.destination_code}</span>
              <span class="text-xs px-2 py-0.5 rounded-full ${t.enabled ? 'bg-cyan-950 text-cyan-400 border border-cyan-800/60' : 'bg-slate-800 text-slate-500'} font-medium">
                ${t.enabled ? 'Active' : 'Disabled'}
              </span>
            </div>
            <p class="text-xs text-slate-400 mt-0.5 truncate">${t.destination_name}</p>
          </div>
          
          <button onclick="toggleTarget(${t.id})" class="text-xs ${t.enabled ? 'text-cyan-400 hover:text-cyan-300' : 'text-slate-500 hover:text-slate-400'} transition p-1" title="Toggle active status">
            <i class="fa-solid ${t.enabled ? 'fa-toggle-on text-xl' : 'fa-toggle-off text-xl'}"></i>
          </button>
        </div>

        <div class="bg-slate-950/60 border border-slate-800/80 rounded-xl p-2.5 space-y-1.5 text-xs text-slate-300">
          <div class="flex justify-between">
            <span class="text-slate-500">Price Ceiling:</span>
            <span class="font-bold text-emerald-400">≤ €${t.max_price.toFixed(2)}</span>
          </div>
          <div class="flex justify-between">
            <span class="text-slate-500">Stay Duration:</span>
            <span>${t.min_nights}–${t.max_nights} nights</span>
          </div>
          <div class="flex justify-between">
            <span class="text-slate-500">Scan Horizon:</span>
            <span>Next ${t.window_months} months</span>
          </div>
        </div>

        <div class="flex items-center justify-end space-x-2 pt-1 border-t border-slate-800">
          <button onclick='openTargetModal(${JSON.stringify(t)})' class="text-xs text-slate-400 hover:text-cyan-400 px-2 py-1 rounded transition">
            <i class="fa-solid fa-pen-to-square mr-1"></i> Edit
          </button>
          <button onclick="deleteTarget(${t.id})" class="text-xs text-rose-400/80 hover:text-rose-400 px-2 py-1 rounded transition">
            <i class="fa-solid fa-trash mr-1"></i> Delete
          </button>
        </div>
      </div>
    `;
  }).join('');
}

function updateFilterDropdown() {
  const select = document.getElementById('filterDestination');
  if (!select) return;
  const currentVal = select.value;
  select.innerHTML = '<option value="">All Destinations</option>';
  allTargets.forEach(t => {
    const opt = document.createElement('option');
    opt.value = t.destination_code;
    opt.textContent = `${t.destination_code} - ${t.destination_name}`;
    select.appendChild(opt);
  });
  select.value = currentVal;
}

async function toggleTarget(id) {
  try {
    const res = await fetch(`/api/targets/${id}/toggle`, { method: 'PATCH' });
    if (!res.ok) throw new Error('Failed to toggle target');
    showToast('Target status updated');
    loadTargets();
  } catch (err) {
    console.error(err);
    showToast('Failed to toggle target', true);
  }
}

async function deleteTarget(id) {
  if (!confirm('Are you sure you want to remove this destination target?')) return;
  try {
    const res = await fetch(`/api/targets/${id}`, { method: 'DELETE' });
    if (!res.ok) throw new Error('Failed to delete target');
    showToast('Destination target removed');
    loadTargets();
  } catch (err) {
    console.error(err);
    showToast('Failed to delete target', true);
  }
}

// -------------------------------------------------------------
// Target Modal Form
// -------------------------------------------------------------
function openTargetModal(targetData = null) {
  const modal = document.getElementById('targetModal');
  const title = document.getElementById('modalTitle');
  const code = document.getElementById('targetCode');
  const name = document.getElementById('targetName');
  const price = document.getElementById('targetMaxPrice');
  const minN = document.getElementById('targetMinNights');
  const maxN = document.getElementById('targetMaxNights');
  const winM = document.getElementById('targetWindowMonths');
  const enabled = document.getElementById('targetEnabled');

  if (targetData) {
    title.textContent = 'Edit Destination Target';
    code.value = targetData.destination_code;
    code.readOnly = true; // Destination code is immutable key for upsert
    name.value = targetData.destination_name;
    price.value = targetData.max_price;
    minN.value = targetData.min_nights;
    maxN.value = targetData.max_nights;
    winM.value = targetData.window_months;
    enabled.checked = targetData.enabled;
  } else {
    title.textContent = 'Add Target Destination';
    code.value = '';
    code.readOnly = false;
    name.value = '';
    price.value = 75;
    minN.value = 2;
    maxN.value = 7;
    winM.value = 6;
    enabled.checked = true;
  }

  modal.classList.remove('hidden');
}

function closeTargetModal() {
  document.getElementById('targetModal').classList.add('hidden');
}

async function handleTargetFormSubmit(event) {
  event.preventDefault();
  const payload = {
    destination_code: document.getElementById('targetCode').value.trim().toUpperCase(),
    destination_name: document.getElementById('targetName').value.trim(),
    max_price: parseFloat(document.getElementById('targetMaxPrice').value),
    min_nights: parseInt(document.getElementById('targetMinNights').value, 10),
    max_nights: parseInt(document.getElementById('targetMaxNights').value, 10),
    window_months: parseInt(document.getElementById('targetWindowMonths').value, 10),
    enabled: document.getElementById('targetEnabled').checked,
  };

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

    closeTargetModal();
    showToast('Destination saved successfully');
    loadTargets();
  } catch (err) {
    console.error(err);
    showToast(err.message, true);
  }
}

// -------------------------------------------------------------
// Scan History
// -------------------------------------------------------------
async function loadRuns() {
  try {
    const res = await fetch('/api/runs?limit=20');
    if (!res.ok) throw new Error('Failed to fetch runs');
    const runs = await res.json();
    renderRuns(runs);

    if (runs && runs.length > 0) {
      const latest = runs[0];
      const dt = new Date(latest.started_at);
      document.getElementById('metricLastScan').textContent = dt.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) + ' ' + dt.toLocaleDateString([], { month: 'short', day: 'numeric' });
    }
  } catch (err) {
    console.error('Error fetching runs:', err);
  }
}

function renderRuns(runs) {
  const tbody = document.getElementById('runsTableBody');
  if (!runs || runs.length === 0) {
    tbody.innerHTML = `
      <tr>
        <td colspan="7" class="px-4 py-8 text-center text-slate-500">
          No monitoring check runs logged yet.
        </td>
      </tr>
    `;
    return;
  }

  tbody.innerHTML = runs.map(r => {
    const dt = new Date(r.started_at);
    const dateStr = dt.toLocaleString();
    const statusBadge = r.status === 'completed'
      ? `<span class="px-2 py-0.5 rounded-full text-xs font-semibold bg-emerald-950 text-emerald-400 border border-emerald-800/60">Completed</span>`
      : r.status === 'running'
      ? `<span class="px-2 py-0.5 rounded-full text-xs font-semibold bg-blue-950 text-blue-400 border border-blue-800/60">Running</span>`
      : `<span class="px-2 py-0.5 rounded-full text-xs font-semibold bg-rose-950 text-rose-400 border border-rose-800/60">Failed</span>`;

    return `
      <tr class="hover:bg-slate-800/30 transition">
        <td class="px-4 py-3 font-mono text-xs text-slate-400">#${r.id}</td>
        <td class="px-4 py-3 text-xs text-slate-200">${dateStr}</td>
        <td class="px-4 py-3 text-center">${statusBadge}</td>
        <td class="px-4 py-3 text-right font-semibold text-slate-300">${r.routes_scanned}</td>
        <td class="px-4 py-3 text-right font-semibold text-slate-300">${r.deals_found}</td>
        <td class="px-4 py-3 text-right font-semibold text-cyan-400">${r.new_qualifying_deals}</td>
        <td class="px-4 py-3 text-xs text-slate-400 truncate max-w-xs">${r.error_message || '—'}</td>
      </tr>
    `;
  }).join('');
}

// -------------------------------------------------------------
// Manual On-Demand Trigger
// -------------------------------------------------------------
async function triggerManualScan() {
  const scanBtn = document.getElementById('scanBtn');
  const spinner = document.getElementById('scanSpinner');
  const icon = document.getElementById('scanIcon');
  const text = document.getElementById('scanBtnText');
  const verifyCheckbox = document.getElementById('scanVerifyCheckbox');

  scanBtn.disabled = true;
  spinner.classList.remove('hidden');
  icon.classList.add('hidden');
  text.textContent = 'Scanning Flights...';

  const shouldVerify = Boolean(verifyCheckbox && verifyCheckbox.checked);

  try {
    const res = await fetch(`/api/scan?verify=${shouldVerify}`, { method: 'POST' });
    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.detail || 'Scan failed');
    }

    const result = await res.json();
    const verMsg = shouldVerify ? ' (with live verification)' : '';
    showToast(`Scan complete${verMsg}: found ${result.deals_found || 0} deals across ${result.routes_scanned || 0} routes!`);
    await Promise.all([
      loadDeals(),
      loadRuns(),
      loadTargets(),
      loadProviderStatus(),
    ]);
  } catch (err) {
    console.error(err);
    showToast(err.message || 'Scan execution failed', true);
  } finally {
    scanBtn.disabled = false;
    spinner.classList.add('hidden');
    icon.classList.remove('hidden');
    text.textContent = 'Scan Now';
  }
}
