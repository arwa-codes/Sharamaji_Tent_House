/* TentFlow — Multi-Tenant SaaS Interactive Dashboard & API Client */

const state = {
  activePage: window.APP_CONFIG?.activePage || 'dashboard',
  dashboard: null,
  customers: [],
  inventory: [],
  equipment: [],
  bookings: [],
  calendarYear: new Date().getFullYear(),
  calendarMonth: new Date().getMonth() + 1,
  calendarItemId: '',
  sortState: {
    customers: { key: 'customer_id', dir: 'asc' },
    inventory: { key: 'item_id', dir: 'asc' },
    bookings: { key: 'booking_id', dir: 'desc' },
  },
};

// --- Utilities ---

function escapeHtml(val) {
  if (val === null || val === undefined) return '';
  return String(val)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function formatINR(amount) {
  const num = Number(amount || 0);
  return 'Rs.' + num.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function todayISO() {
  const d = new Date();
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${y}-${m}-${day}`;
}

function statusPill(status) {
  const s = String(status || '');
  let cls = 'pill-indigo';
  if (['Confirmed', 'Available', 'Paid'].includes(s)) cls = 'pill-green';
  else if (['Maintenance', 'Pending', 'Partial'].includes(s)) cls = 'pill-amber';
  else if (['Cancelled', 'Broken', 'Missing', 'Overdue'].includes(s)) cls = 'pill-red';
  else if (['Closed'].includes(s)) cls = 'pill-indigo';
  return `<span class="pill ${cls}">${escapeHtml(s)}</span>`;
}

function showToast(message, type = 'success') {
  const container = document.getElementById('toastContainer');
  const el = document.createElement('div');
  el.className = `toast ${type}`;
  el.innerHTML = `<span>${escapeHtml(message)}</span><button style="background:none;border:none;color:#fff;cursor:pointer;font-weight:700;" onclick="this.parentElement.remove()">×</button>`;
  container.appendChild(el);
  setTimeout(() => {
    if (el.parentElement) el.remove();
  }, 4500);
}

function getCookie(name) {
  const match = document.cookie.match(new RegExp('(^| )' + name + '=([^;]+)'));
  return match ? decodeURIComponent(match[2]) : '';
}

async function api(url, options = {}) {
  const method = (options.method || 'GET').toUpperCase();
  const headers = { 'Content-Type': 'application/json', ...(options.headers || {}) };
  if (['POST', 'PUT', 'PATCH', 'DELETE'].includes(method)) {
    const csrf = getCookie('tentflow_csrf');
    if (csrf) headers['X-CSRF-Token'] = csrf;
  }
  const cfg = {
    ...options,
    headers,
  };
  const res = await fetch(url, cfg);
  let data = {};
  try {
    data = await res.json();
  } catch (_) {
    data = {};
  }
  if (!res.ok) {
    if (res.status === 401 && !url.startsWith('/api/auth/')) {
      window.location.href = '/login';
    }
    const err = new Error(data.error || data.detail || `Request failed (${res.status})`);
    err.status = res.status;
    err.details = data.details || {};
    throw err;
  }
  return data;
}

function hasPerm(perm) {
  const u = window.APP_CONFIG?.currentUser;
  if (!u) return false;
  if (u.role === 'OWNER') return true;
  return Array.isArray(u.permissions) && u.permissions.includes(perm);
}

async function logoutUser() {
  try {
    const csrf = getCookie('tentflow_csrf');
    const headers = csrf ? { 'X-CSRF-Token': csrf } : {};
    await fetch('/api/auth/logout', { method: 'POST', headers });
  } catch (_) {}
  window.location.href = '/login';
}

function toggleSidebar(open) {
  const sb = document.getElementById('sidebar');
  const ov = document.getElementById('sidebarOverlay');
  sb.classList.toggle('open', open);
  ov.classList.toggle('open', open);
}

function openModal(title, bodyHtml, footerHtml = '', large = false) {
  const box = document.getElementById('modalBox');
  box.className = large ? 'modal modal-lg' : 'modal';
  document.getElementById('modalTitle').textContent = title;
  document.getElementById('modalBody').innerHTML = bodyHtml;
  const footer = document.getElementById('modalFooter');
  if (footerHtml) {
    footer.innerHTML = footerHtml;
    footer.style.display = 'flex';
  } else {
    footer.innerHTML = '';
    footer.style.display = 'none';
  }
  document.getElementById('modalBackdrop').classList.add('open');
}

function closeModal() {
  document.getElementById('modalBackdrop').classList.remove('open');
}

function sortRecords(list, key, dir) {
  const mult = dir === 'asc' ? 1 : -1;
  return [...list].sort((a, b) => {
    const va = a[key];
    const vb = b[key];
    if (typeof va === 'number' && typeof vb === 'number') return (va - vb) * mult;
    return String(va ?? '').localeCompare(String(vb ?? ''), undefined, { numeric: true }) * mult;
  });
}

function toggleSort(section, key) {
  const cur = state.sortState[section];
  if (cur.key === key) {
    cur.dir = cur.dir === 'asc' ? 'desc' : 'asc';
  } else {
    cur.key = key;
    cur.dir = 'asc';
  }
  if (section === 'customers') renderCustomersTable();
  if (section === 'inventory') renderInventoryTable();
  if (section === 'bookings') renderBookingsTable();
}

function handleGlobalSearch(event) {
  if (event.key !== 'Enter') return;
  const q = event.target.value.trim();
  if (!q) return;
  window.location.href = `/bookings?q=${encodeURIComponent(q)}`;
}

async function checkHealth() {
  const dot = document.getElementById('dbDot');
  const txt = document.getElementById('dbStatusText');
  try {
    await api('/api/health');
    dot.classList.remove('error');
    txt.textContent = 'PostgreSQL Connected';
  } catch (err) {
    dot.classList.add('error');
    txt.textContent = 'DB Connection Error';
  }
}

// --- Initialization ---

document.addEventListener('DOMContentLoaded', async () => {
  const dateEl = document.getElementById('todayDatePill');
  if (dateEl) {
    dateEl.textContent = new Date().toLocaleDateString('en-IN', {
      weekday: 'short',
      day: 'numeric',
      month: 'short',
      year: 'numeric',
    });
  }
  checkHealth();
  await loadActivePage();
});

async function loadActivePage() {
  const page = state.activePage;
  try {
    if (page === 'dashboard') await renderDashboardPage();
    else if (page === 'customers') await renderCustomersPage();
    else if (page === 'inventory') await renderInventoryPage();
    else if (page === 'equipment') await renderEquipmentPage();
    else if (page === 'bookings') await renderBookingsPage();
    else if (page === 'calendar') await renderCalendarPage();
    else if (page === 'payments-returns') await renderPaymentsReturnsPage();
    else if (page === 'reports') await renderReportsPage();
    else if (page === 'onboarding') await renderOnboardingPage();
    else if (page === 'settings') await renderSettingsPage();
    else if (page === 'staff') await renderStaffPage();
    else if (page === 'admin') await renderAdminPage();
  } catch (err) {
    document.getElementById('pageContent').innerHTML = `
      <div class="alert-box alert-error"><strong>Error loading page:</strong> ${escapeHtml(err.message)}</div>
    `;
  }
}

// =========================================================================
// 1. DASHBOARD
// =========================================================================

async function renderDashboardPage() {
  const data = await api('/api/dashboard');
  let bookingsList = [];
  if (hasPerm('bookings')) {
    const bookingsRes = await api('/api/bookings');
    bookingsList = bookingsRes.bookings || [];
  }
  state.dashboard = data;
  state.bookings = bookingsList;
  const { kpis, revenue_summary: rev } = data;
  const bname = window.APP_CONFIG?.currentUser?.tenant?.business_name || 'Business Overview';

  const netRev = Number(rev.total_booked_net_revenue || 0);
  const collectedRev = Number(rev.total_collected_revenue || 0);
  const collectionPct = netRev > 0 ? Math.min(100, Math.round((collectedRev / netRev) * 100)) : 0;

  const totalBookings = Math.max(0, kpis.total_bookings);
  const pctConfirmed = totalBookings > 0 ? Math.round((kpis.confirmed_bookings / totalBookings) * 100) : 0;
  const pctClosed = totalBookings > 0 ? Math.round((kpis.closed_bookings / totalBookings) * 100) : 0;
  const pctCancelled = totalBookings > 0 ? Math.round((kpis.cancelled_bookings / totalBookings) * 100) : 0;

  const totalUnitsStock = data.available_inventory_today.reduce((acc, i) => acc + Number(i.total_quantity || 0), 0);
  const totalAvailToday = data.available_inventory_today.reduce((acc, i) => acc + Number(i.available_quantity || 0), 0);
  const availPct = totalUnitsStock > 0 ? Math.min(100, Math.round((totalAvailToday / totalUnitsStock) * 100)) : 0;

  const content = document.getElementById('pageContent');
  content.innerHTML = `
    <!-- 1. Page Header -->
    <section class="page-header">
      <div>
        <h2 class="page-header-title">${escapeHtml(bname)} · Overview</h2>
        <p class="page-header-desc">Track customers, active bookings, inventory readiness, upcoming schedules, and revenue in real time.</p>
      </div>
      <div class="page-header-meta">
        <a href="/calendar" class="btn btn-secondary btn-sm">Availability Calendar</a>
        <a href="/reports" class="btn btn-secondary btn-sm">Full Reports</a>
      </div>
    </section>

    <!-- 2. Key Statistics -->
    <section class="section-block">
      <div class="section-heading">
        <h3>Key Statistics</h3>
      </div>
      <div class="stats-grid-4">
        <div class="kpi-card">
          <div class="kpi-meta">
            <span class="kpi-label">Total Customers</span>
            <strong class="kpi-value tabular-nums">${kpis.total_customers}</strong>
            <div class="kpi-sub">Registered clients</div>
          </div>
          <div class="kpi-icon">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/></svg>
          </div>
        </div>

        <div class="kpi-card">
          <div class="kpi-meta">
            <span class="kpi-label">Total Bookings</span>
            <strong class="kpi-value tabular-nums">${kpis.total_bookings}</strong>
            <div class="kpi-sub">${kpis.confirmed_bookings} active · ${kpis.closed_bookings} closed</div>
          </div>
          <div class="kpi-icon">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4"/><path d="M8 2v4"/><path d="M3 10h18"/></svg>
          </div>
        </div>

        <div class="kpi-card">
          <div class="kpi-meta">
            <span class="kpi-label">Inventory</span>
            <strong class="kpi-value tabular-nums">${kpis.total_inventory_items} <span style="font-size:14px;font-weight:600;color:var(--text-secondary);">items</span></strong>
            <div class="kpi-sub">${kpis.total_inventory_units_stock} units · ${kpis.broken_or_maintenance_units} unavailable</div>
          </div>
          <div class="kpi-icon indigo">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z"/></svg>
          </div>
        </div>

        <div class="kpi-card">
          <div class="kpi-meta">
            <span class="kpi-label">Net Revenue</span>
            <strong class="kpi-value tabular-nums">${formatINR(rev.total_booked_net_revenue)}</strong>
            <div class="kpi-sub">${formatINR(rev.total_collected_revenue)} collected (${collectionPct}%)</div>
          </div>
          <div class="kpi-icon">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 2v20"/><path d="M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6"/></svg>
          </div>
        </div>
      </div>
    </section>

    <!-- 3. Operational Overview -->
    <section class="section-block">
      <div class="section-heading">
        <h3>Operational Overview</h3>
      </div>
      <div class="ops-grid-3">
        <div class="card card-stretch">
          <div class="card-header">
            <div>
              <h3 class="card-title">Upcoming Deliveries</h3>
              <div class="card-subtitle">${kpis.todays_deliveries_count} today · ${kpis.upcoming_deliveries_count} scheduled</div>
            </div>
            <span class="pill pill-green">${kpis.upcoming_deliveries_count}</span>
          </div>
          <div class="card-body-grow">
            ${data.upcoming_deliveries.length ? `
              <div class="compact-list">
                ${data.upcoming_deliveries.slice(0, 4).map(b => `
                  <div class="compact-item">
                    <div class="compact-item-main">
                      <div class="compact-item-title">
                        <span class="code-id">${escapeHtml(b.booking_id)}</span>
                        <span>${escapeHtml(b.customer_name)}</span>
                      </div>
                      <div class="compact-item-sub">Del: ${escapeHtml(b.delivery_date)} · ${escapeHtml(b.event_location || b.event_type || 'Event')}</div>
                    </div>
                    <button class="btn btn-secondary btn-sm" onclick="openBookingDetail('${escapeHtml(b.booking_id)}')">View</button>
                  </div>
                `).join('')}
              </div>
            ` : `<div class="empty-state" style="padding:28px 16px;">No upcoming deliveries scheduled.</div>`}
          </div>
          <div class="card-footer-bar">
            <span>From ${escapeHtml(data.today)}</span>
            <a href="/bookings">All Bookings →</a>
          </div>
        </div>

        <div class="card card-stretch">
          <div class="card-header">
            <div>
              <h3 class="card-title">Upcoming Returns</h3>
              <div class="card-subtitle">${kpis.todays_returns_count} due today · ${kpis.upcoming_returns_count} upcoming</div>
            </div>
            <span class="pill pill-amber">${kpis.upcoming_returns_count}</span>
          </div>
          <div class="card-body-grow">
            ${data.upcoming_returns.length ? `
              <div class="compact-list">
                ${data.upcoming_returns.slice(0, 4).map(b => `
                  <div class="compact-item">
                    <div class="compact-item-main">
                      <div class="compact-item-title">
                        <span class="code-id">${escapeHtml(b.booking_id)}</span>
                        <span>${escapeHtml(b.customer_name)}</span>
                      </div>
                      <div class="compact-item-sub">Ret: ${escapeHtml(b.return_date)} · ${b.items.length} item line(s)</div>
                    </div>
                    <button class="btn btn-secondary btn-sm" onclick="openRecordReturnModal('${escapeHtml(b.booking_id)}')">Return</button>
                  </div>
                `).join('')}
              </div>
            ` : `<div class="empty-state" style="padding:28px 16px;">No upcoming returns due.</div>`}
          </div>
          <div class="card-footer-bar">
            <span>Equipment return checks</span>
            <a href="/payments-returns">Returns Desk →</a>
          </div>
        </div>

        <div class="card card-stretch">
          <div class="card-header">
            <div>
              <h3 class="card-title">Pending Payments</h3>
              <div class="card-subtitle">${kpis.pending_payments_count} booking(s) with balance</div>
            </div>
            <span class="pill pill-amber tabular-nums">${formatINR(kpis.total_pending_amount)}</span>
          </div>
          <div class="card-body-grow">
            ${data.pending_payments.length ? `
              <div class="compact-list">
                ${data.pending_payments.slice(0, 4).map(b => `
                  <div class="compact-item">
                    <div class="compact-item-main">
                      <div class="compact-item-title">
                        <span class="code-id">${escapeHtml(b.booking_id)}</span>
                        <span>${escapeHtml(b.customer_name)}</span>
                      </div>
                      <div class="compact-item-sub">Due: <strong style="color:var(--status-amber-text);">${formatINR(b.remaining_amount)}</strong> of ${formatINR(b.total_amount)}</div>
                    </div>
                    <button class="btn btn-primary btn-sm" onclick="openRecordPaymentModal('${escapeHtml(b.booking_id)}')">Pay</button>
                  </div>
                `).join('')}
              </div>
            ` : `<div class="empty-state" style="padding:28px 16px;">All active bookings are settled.</div>`}
          </div>
          <div class="card-footer-bar">
            <span>Outstanding receivables</span>
            <a href="/payments-returns">Payments Desk →</a>
          </div>
        </div>
      </div>
    </section>

    <!-- 4. Analytics Section -->
    <section class="section-block">
      <div class="section-heading">
        <h3>Analytics &amp; Revenue Trends</h3>
      </div>
      <div class="analytics-grid-2">
        <div class="insight-card">
          <div>
            <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:12px;">
              <div>
                <h3>Revenue Summary</h3>
                <div class="insight-muted">Live financial overview across active bookings</div>
              </div>
              <a href="/reports" class="btn btn-secondary btn-sm" style="background:rgba(255,255,255,0.16);color:#F5F5F5;border-color:rgba(255,255,255,0.25);">Full Report</a>
            </div>
            <div style="margin-top:16px;">
              <div style="display:flex;justify-content:space-between;align-items:baseline;gap:12px;margin-bottom:8px;">
                <div>
                  <div class="insight-muted">Net Booked Revenue</div>
                  <div class="tabular-nums" style="font-size:28px;font-weight:800;font-family:'Plus Jakarta Sans',sans-serif;">${formatINR(rev.total_booked_net_revenue)}</div>
                </div>
                <span class="tabular-nums" style="font-size:12.5px;font-weight:700;color:#F5F5F5;">${collectionPct}% Collected</span>
              </div>
              <div class="progress-track">
                <div class="progress-fill light-cherry" style="width:${collectionPct}%;"></div>
              </div>
            </div>
            <div class="insight-metrics">
              <div class="insight-stat">
                <span>Collected Revenue</span>
                <strong class="tabular-nums">${formatINR(rev.total_collected_revenue)}</strong>
              </div>
              <div class="insight-stat">
                <span>Outstanding Balance</span>
                <strong class="tabular-nums">${formatINR(rev.total_outstanding_balance)}</strong>
              </div>
              <div class="insight-stat">
                <span>Base Rent Booked</span>
                <strong class="tabular-nums">${formatINR(rev.total_base_rent)}</strong>
              </div>
              <div class="insight-stat">
                <span>Late + Extra Charges</span>
                <strong class="tabular-nums">${formatINR(rev.total_late_charges + rev.total_extra_charges)}</strong>
              </div>
            </div>
          </div>
          <div style="margin-top:16px;padding-top:12px;border-top:1px solid rgba(255,255,255,0.16);display:flex;justify-content:space-between;font-size:12px;color:rgba(245,245,245,0.84);">
            <span>Deposits: ${formatINR(rev.total_deposits)}</span>
            <span>Subsequent: ${formatINR(rev.subsequent_collected)}</span>
            <span>Discounts: -${formatINR(rev.total_discounts)}</span>
          </div>
        </div>

        <div class="card card-stretch">
          <div class="card-header">
            <div>
              <h3 class="card-title">Booking Trends &amp; Stock Utilization</h3>
              <div class="card-subtitle">Status breakdown and today's equipment availability</div>
            </div>
            <span class="pill pill-indigo tabular-nums">${totalBookings} Total Bookings</span>
          </div>
          <div class="card-body card-body-grow" style="justify-content:space-between;gap:20px;">
            <div class="chart-bar-list">
              <div class="chart-bar-row">
                <div class="chart-bar-meta">
                  <span>Confirmed (Active)</span>
                  <strong class="tabular-nums">${kpis.confirmed_bookings} (${pctConfirmed}%)</strong>
                </div>
                <div class="progress-track dark"><div class="progress-fill" style="width:${pctConfirmed}%;"></div></div>
              </div>

              <div class="chart-bar-row">
                <div class="chart-bar-meta">
                  <span>Closed (Completed)</span>
                  <strong class="tabular-nums">${kpis.closed_bookings} (${pctClosed}%)</strong>
                </div>
                <div class="progress-track dark"><div class="progress-fill" style="width:${pctClosed}%;opacity:0.75;"></div></div>
              </div>

              <div class="chart-bar-row">
                <div class="chart-bar-meta">
                  <span>Cancelled</span>
                  <strong class="tabular-nums">${kpis.cancelled_bookings} (${pctCancelled}%)</strong>
                </div>
                <div class="progress-track dark"><div class="progress-fill" style="width:${pctCancelled}%;opacity:0.45;"></div></div>
              </div>
            </div>

            <div style="padding-top:14px;border-top:1px solid var(--border-light);">
              <div class="chart-bar-meta" style="margin-bottom:8px;">
                <span>Inventory Readiness Today (${escapeHtml(data.today)})</span>
                <strong class="tabular-nums">${totalAvailToday} / ${totalUnitsStock} units (${availPct}%)</strong>
              </div>
              <div class="progress-track dark"><div class="progress-fill" style="width:${availPct}%;"></div></div>
            </div>
          </div>
          <div class="card-footer-bar">
            <span>${kpis.total_equipment_units} tracked unit(s) · ${kpis.broken_or_maintenance_units} unavailable</span>
            <a href="/equipment">Manage Units →</a>
          </div>
        </div>
      </div>
    </section>

    <!-- 5. Recent Activity -->
    <section class="section-block">
      <div class="section-heading">
        <h3>Recent Activity &amp; Schedules</h3>
      </div>
      <div class="card">
        <div class="card-header">
          <div>
            <h3 class="card-title">Recent Bookings &amp; Daily Schedule</h3>
            <div class="card-subtitle">Switch views to inspect recent bookings, today's dispatches, and due returns</div>
          </div>
          <div class="tabs" id="dashScheduleTabs">
            <button class="tab-btn active" onclick="switchDashSchedule('recent_bookings', this)">Recent Bookings (${state.bookings.length})</button>
            <button class="tab-btn" onclick="switchDashSchedule('todays_deliveries', this)">Today's Deliveries (${data.todays_deliveries.length})</button>
            <button class="tab-btn" onclick="switchDashSchedule('todays_returns', this)">Today's Returns (${data.todays_returns.length})</button>
            <button class="tab-btn" onclick="switchDashSchedule('upcoming_deliveries', this)">Upcoming (${data.upcoming_deliveries.length})</button>
            <button class="tab-btn" onclick="switchDashSchedule('upcoming_returns', this)">Due Returns (${data.upcoming_returns.length})</button>
          </div>
        </div>
        <div id="dashScheduleBody" class="table-wrap"></div>
      </div>
    </section>

    <!-- 6. Additional Information -->
    <section class="section-block">
      <div class="section-heading">
        <h3>Additional Information</h3>
      </div>
      <div class="additional-grid-2">
        <div class="card card-stretch">
          <div class="card-header">
            <div>
              <h3 class="card-title">Available Inventory Today</h3>
              <div class="card-subtitle">Real-time available stock for ${escapeHtml(data.today)}</div>
            </div>
            <a href="/inventory" class="btn btn-secondary btn-sm">View Catalog</a>
          </div>
          <div class="table-wrap card-body-grow">
            ${data.available_inventory_today.length ? `
              <table>
                <thead><tr><th>Item</th><th>Effective</th><th>Avail Today</th><th>Rent/Day</th></tr></thead>
                <tbody>
                  ${data.available_inventory_today.slice(0, 6).map(i => `
                    <tr>
                      <td><strong>${escapeHtml(i.item_name)}</strong><div style="font-size:11.5px;color:var(--text-muted);">${escapeHtml(i.item_id)} · ${escapeHtml(i.category)}</div></td>
                      <td class="tabular-nums">${i.effective_stock}</td>
                      <td class="tabular-nums"><span class="pill ${i.available_quantity > 0 ? 'pill-green' : 'pill-red'}">${i.available_quantity}</span></td>
                      <td class="tabular-nums">${formatINR(i.rent_per_day)}</td>
                    </tr>
                  `).join('')}
                </tbody>
              </table>
            ` : `<div class="empty-state">No inventory items yet. <a href="/inventory">Add items</a> to start creating bookings.</div>`}
          </div>
        </div>

        <div class="card card-stretch">
          <div class="card-header">
            <div>
              <h3 class="card-title">Damage &amp; Missing</h3>
              <div class="card-subtitle">Return exceptions recorded</div>
            </div>
            <a href="/reports" class="btn btn-secondary btn-sm">Damage Report</a>
          </div>
          <div class="card-body-grow">
            ${data.damage_report.length ? `
              <div class="compact-list">
                ${data.damage_report.slice(0, 5).map(r => `
                  <div class="compact-item">
                    <div class="compact-item-main">
                      <div class="compact-item-title">
                        <span class="code-id">${escapeHtml(r.return_id)}</span>
                        <span>${escapeHtml(r.item_name)}</span>
                      </div>
                      <div class="compact-item-sub">Booking ${escapeHtml(r.booking_id)} · ${escapeHtml(r.customer_name)}</div>
                    </div>
                    <div style="display:flex;gap:6px;">
                      ${r.damaged_quantity > 0 ? `<span class="pill pill-amber">Dmg: ${r.damaged_quantity}</span>` : ''}
                      ${r.missing_quantity > 0 ? `<span class="pill pill-red">Mis: ${r.missing_quantity}</span>` : ''}
                    </div>
                  </div>
                `).join('')}
              </div>
            ` : `<div class="empty-state" style="padding:36px 20px;">No damaged or missing items recorded.</div>`}
          </div>
          <div class="card-footer-bar">
            <span>Total exception records: ${data.damage_report.length}</span>
            <a href="/reports">All Reports →</a>
          </div>
        </div>
      </div>
    </section>
  `;

  switchDashSchedule('recent_bookings', document.querySelector('#dashScheduleTabs .tab-btn'));
}

function switchDashSchedule(key, btn) {
  if (btn) {
    document.querySelectorAll('#dashScheduleTabs .tab-btn').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
  }
  const rows = key === 'recent_bookings' ? (state.bookings || []).slice(0, 8) : (state.dashboard?.[key] || []);
  const body = document.getElementById('dashScheduleBody');
  if (!rows.length) {
    body.innerHTML = `<div class="empty-state">No bookings in this schedule view.</div>`;
    return;
  }
  body.innerHTML = `
    <table>
      <thead>
        <tr>
          <th>Booking</th><th>Customer</th><th>Event &amp; Location</th><th>Dates</th><th>Total</th><th>Balance</th><th>Status</th><th></th>
        </tr>
      </thead>
      <tbody>
        ${rows.map(b => `
          <tr>
            <td><span class="code-id">${escapeHtml(b.booking_id)}</span></td>
            <td><strong>${escapeHtml(b.customer_name)}</strong><div style="font-size:11.5px;color:var(--text-muted);">${escapeHtml(b.customer_phone)}</div></td>
            <td>${escapeHtml(b.event_type || 'Event')}<div style="font-size:11.5px;color:var(--text-muted);">${escapeHtml(b.event_location || '—')}</div></td>
            <td class="tabular-nums" style="font-size:12px;">Del: ${escapeHtml(b.delivery_date)}<br>Ret: ${escapeHtml(b.return_date)}</td>
            <td class="tabular-nums">${formatINR(b.total_amount)}</td>
            <td class="tabular-nums"><strong>${formatINR(b.remaining_amount)}</strong></td>
            <td>${statusPill(b.status)}</td>
            <td><button class="btn btn-secondary btn-sm" onclick="openBookingDetail('${escapeHtml(b.booking_id)}')">Manage</button></td>
          </tr>
        `).join('')}
      </tbody>
    </table>
  `;
}

function renderPendingPaymentsTableHtml(rows) {
  if (!rows.length) {
    return `<div class="empty-state">No pending payments! All active bookings are settled.</div>`;
  }
  return `
    <table>
      <thead>
        <tr><th>Booking</th><th>Customer</th><th>Total</th><th>Remaining</th><th>Action</th></tr>
      </thead>
      <tbody>
        ${rows.map(b => `
          <tr>
            <td><span class="code-id">${escapeHtml(b.booking_id)}</span></td>
            <td><strong>${escapeHtml(b.customer_name)}</strong><div style="font-size:11.5px;color:var(--text-muted);">Del: ${escapeHtml(b.delivery_date)}</div></td>
            <td class="tabular-nums">${formatINR(b.total_amount)}</td>
            <td class="tabular-nums"><strong style="color:var(--status-amber-text);">${formatINR(b.remaining_amount)}</strong></td>
            <td class="row-actions">
              <button class="btn btn-primary btn-sm" onclick="openRecordPaymentModal('${escapeHtml(b.booking_id)}')">Pay</button>
              <button class="btn btn-secondary btn-sm" onclick="openBookingDetail('${escapeHtml(b.booking_id)}')">Details</button>
            </td>
          </tr>
        `).join('')}
      </tbody>
    </table>
  `;
}

// =========================================================================
// 2. CUSTOMERS
// =========================================================================

async function renderCustomersPage() {
  const data = await api('/api/customers');
  state.customers = data.customers;
  document.getElementById('pageContent').innerHTML = `
    <div class="toolbar">
      <div class="toolbar-filters">
        <input id="custSearch" class="input search-input" placeholder="Search by ID, name, or phone..." oninput="renderCustomersTable()" />
        <select id="custSort" class="select" onchange="changeCustomerSort(this.value)">
          <option value="customer_id:asc">Sort: ID (Ascending)</option>
          <option value="name:asc">Sort: Name (A-Z)</option>
          <option value="active_bookings:desc">Sort: Most Active Bookings</option>
          <option value="pending_balance:desc">Sort: Highest Pending Balance</option>
        </select>
      </div>
      <button class="btn btn-primary" onclick="openCustomerModal()">+ Add Customer</button>
    </div>
    <div class="card">
      <div id="customersTableWrap" class="table-wrap"></div>
    </div>
  `;
  renderCustomersTable();
}

function changeCustomerSort(val) {
  const [key, dir] = val.split(':');
  state.sortState.customers = { key, dir };
  renderCustomersTable();
}

function renderCustomersTable() {
  const q = (document.getElementById('custSearch')?.value || '').trim().toLowerCase();
  let rows = state.customers.filter(c =>
    !q || c.customer_id.toLowerCase().includes(q) || c.name.toLowerCase().includes(q) || c.phone.toLowerCase().includes(q)
  );
  const { key, dir } = state.sortState.customers;
  rows = sortRecords(rows, key, dir);

  const wrap = document.getElementById('customersTableWrap');
  if (!rows.length) {
    wrap.innerHTML = `<div class="empty-state">No customers match your search.</div>`;
    return;
  }
  wrap.innerHTML = `
    <table>
      <thead>
        <tr>
          <th class="sortable" onclick="toggleSort('customers','customer_id')">ID</th>
          <th class="sortable" onclick="toggleSort('customers','name')">Name</th>
          <th>Phone</th>
          <th>Address</th>
          <th class="sortable" onclick="toggleSort('customers','total_bookings')">Bookings</th>
          <th class="sortable" onclick="toggleSort('customers','pending_balance')">Pending Balance</th>
          <th>Actions</th>
        </tr>
      </thead>
      <tbody>
        ${rows.map(c => `
          <tr>
            <td><span class="code-id">${escapeHtml(c.customer_id)}</span></td>
            <td><strong>${escapeHtml(c.name)}</strong></td>
            <td class="tabular-nums">${escapeHtml(c.phone)}</td>
            <td>${escapeHtml(c.address || '—')}</td>
            <td class="tabular-nums">${c.active_bookings} active / ${c.total_bookings} total</td>
            <td class="tabular-nums">${formatINR(c.pending_balance)}</td>
            <td class="row-actions">
              <button class="btn btn-secondary btn-sm" onclick="openCustomerHistory('${escapeHtml(c.customer_id)}')">History</button>
              <button class="btn btn-secondary btn-sm" onclick='openCustomerModal(${JSON.stringify(c)})'>Edit</button>
              <button class="btn btn-danger btn-sm" onclick="deleteCustomerAction('${escapeHtml(c.customer_id)}','${escapeHtml(c.name)}')">Delete</button>
            </td>
          </tr>
        `).join('')}
      </tbody>
    </table>
  `;
}

function openCustomerModal(cust = null) {
  const isEdit = Boolean(cust);
  openModal(
    isEdit ? `Edit Customer (${cust.customer_id})` : 'Register New Customer',
    `<form id="customerForm" class="form-grid" onsubmit="submitCustomerForm(event, ${isEdit ? `'${escapeHtml(cust.customer_id)}'` : 'null'})">
      <div class="form-field full">
        <label>Customer Name *</label>
        <input class="input" name="name" required value="${escapeHtml(cust?.name || '')}" placeholder="e.g., Amit Agarwal" />
      </div>
      <div class="form-field full">
        <label>Phone Number (10 digits) *</label>
        <input class="input" name="phone" required pattern="[0-9]{10}" maxlength="10" value="${escapeHtml(cust?.phone || '')}" placeholder="9876543210" />
      </div>
      <div class="form-field full">
        <label>Address</label>
        <textarea class="textarea" name="address" rows="2" placeholder="Street, Area, City">${escapeHtml(cust?.address || '')}</textarea>
      </div>
      <div id="custFormErr" class="form-field full"></div>
    </form>`,
    `<button class="btn btn-secondary" onclick="closeModal()">Cancel</button>
     <button class="btn btn-primary" onclick="document.getElementById('customerForm').requestSubmit()">${isEdit ? 'Save Changes' : 'Add Customer'}</button>`
  );
}

async function submitCustomerForm(e, customerId) {
  e.preventDefault();
  const fd = new FormData(e.target);
  const payload = {
    name: fd.get('name').trim(),
    phone: fd.get('phone').trim(),
    address: fd.get('address').trim(),
  };
  try {
    if (customerId) {
      await api(`/api/customers/${customerId}`, { method: 'PUT', body: JSON.stringify(payload) });
      showToast('Customer updated successfully.');
    } else {
      await api('/api/customers', { method: 'POST', body: JSON.stringify(payload) });
      showToast('Customer added successfully.');
    }
    closeModal();
    await loadActivePage();
  } catch (err) {
    document.getElementById('custFormErr').innerHTML = `<div class="alert-box alert-error">${escapeHtml(err.message)}</div>`;
  }
}

async function deleteCustomerAction(id, name) {
  if (!confirm(`Delete customer '${name}' (${id})?`)) return;
  try {
    await api(`/api/customers/${id}`, { method: 'DELETE' });
    showToast(`Customer '${name}' deleted.`);
    await loadActivePage();
  } catch (err) {
    showToast(err.message, 'error');
  }
}

async function openCustomerHistory(customerId) {
  try {
    const data = await api(`/api/customers/${customerId}/history`);
    const c = data.customer;
    const html = `
      <div class="alert-box alert-info" style="margin-bottom:16px;">
        <strong>${escapeHtml(c.name)}</strong> (<span class="code-id">${escapeHtml(c.customer_id)}</span>)<br>
        Phone: ${escapeHtml(c.phone)} · Address: ${escapeHtml(c.address || 'N/A')}
      </div>
      ${data.bookings.length ? `
        <div class="table-wrap">
          <table>
            <thead><tr><th>Booking</th><th>Delivery / Return</th><th>Total</th><th>Remaining</th><th>Status</th><th>Payments</th></tr></thead>
            <tbody>
              ${data.bookings.map(b => `
                <tr>
                  <td><a href="#" onclick="event.preventDefault();openBookingDetail('${escapeHtml(b.booking_id)}')"><span class="code-id">${escapeHtml(b.booking_id)}</span></a></td>
                  <td class="tabular-nums">${escapeHtml(b.delivery_date)} → ${escapeHtml(b.return_date)}</td>
                  <td class="tabular-nums">${formatINR(b.total_amount)}</td>
                  <td class="tabular-nums">${formatINR(b.remaining_amount)}</td>
                  <td>${statusPill(b.status)}</td>
                  <td style="font-size:12px;">${b.payments.length ? b.payments.map(p => `${p.payment_id}: ${formatINR(p.payment_amount)} (${p.payment_date})`).join('<br>') : 'Deposit only / None'}</td>
                </tr>
              `).join('')}
            </tbody>
          </table>
        </div>
      ` : '<div class="empty-state">No bookings found for this customer.</div>'}
    `;
    openModal(`Customer Booking History — ${c.name}`, html, `<button class="btn btn-secondary" onclick="closeModal()">Close</button>`, true);
  } catch (err) {
    showToast(err.message, 'error');
  }
}

// =========================================================================
// 3. INVENTORY
// =========================================================================

async function renderInventoryPage() {
  const data = await api('/api/inventory');
  state.inventory = data.items;
  document.getElementById('pageContent').innerHTML = `
    <div class="toolbar">
      <div class="toolbar-filters">
        <input id="invSearch" class="input search-input" placeholder="Search item ID, name, or category..." oninput="renderInventoryTable()" />
        <select id="invCategoryFilter" class="select" onchange="renderInventoryTable()">
          <option value="">All Categories</option>
          ${window.APP_CONFIG.validCategories.map(cat => `<option value="${escapeHtml(cat)}">${escapeHtml(cat)}</option>`).join('')}
        </select>
        <select id="invSort" class="select" onchange="changeInventorySort(this.value)">
          <option value="item_id:asc">Sort: ID (Ascending)</option>
          <option value="name:asc">Sort: Name (A-Z)</option>
          <option value="rent_per_day:desc">Sort: Highest Rent/Day</option>
          <option value="available_today:desc">Sort: Most Available Today</option>
        </select>
      </div>
      <button class="btn btn-primary" onclick="openInventoryModal()">+ Add Inventory Item</button>
    </div>
    <div class="card">
      <div id="inventoryTableWrap" class="table-wrap"></div>
    </div>
  `;
  renderInventoryTable();
}

function changeInventorySort(val) {
  const [key, dir] = val.split(':');
  state.sortState.inventory = { key, dir };
  renderInventoryTable();
}

function renderInventoryTable() {
  const q = (document.getElementById('invSearch')?.value || '').trim().toLowerCase();
  const cat = (document.getElementById('invCategoryFilter')?.value || '').trim().toLowerCase();
  let rows = state.inventory.filter(i => {
    const matchQ = !q || i.item_id.toLowerCase().includes(q) || i.name.toLowerCase().includes(q) || i.category.toLowerCase().includes(q);
    const matchCat = !cat || i.category.toLowerCase() === cat;
    return matchQ && matchCat;
  });
  const { key, dir } = state.sortState.inventory;
  rows = sortRecords(rows, key, dir);

  const wrap = document.getElementById('inventoryTableWrap');
  if (!rows.length) {
    wrap.innerHTML = `<div class="empty-state">No inventory items found.</div>`;
    return;
  }
  wrap.innerHTML = `
    <table>
      <thead>
        <tr>
          <th class="sortable" onclick="toggleSort('inventory','item_id')">ID</th>
          <th class="sortable" onclick="toggleSort('inventory','name')">Item Name</th>
          <th>Category</th>
          <th class="sortable" onclick="toggleSort('inventory','total_quantity')">Catalog Qty</th>
          <th>Unavailable Units</th>
          <th>Effective Stock</th>
          <th class="sortable" onclick="toggleSort('inventory','available_today')">Avail Today</th>
          <th class="sortable" onclick="toggleSort('inventory','rent_per_day')">Rent / Day</th>
          <th>Actions</th>
        </tr>
      </thead>
      <tbody>
        ${rows.map(i => `
          <tr>
            <td><span class="code-id">${escapeHtml(i.item_id)}</span></td>
            <td><strong>${escapeHtml(i.name)}</strong></td>
            <td>${escapeHtml(i.category)}</td>
            <td class="tabular-nums">${i.total_quantity}</td>
            <td class="tabular-nums">${i.unavailable_units > 0 ? `<span class="pill pill-amber">${i.unavailable_units}</span>` : '0'}</td>
            <td class="tabular-nums"><strong>${i.effective_stock}</strong></td>
            <td class="tabular-nums"><span class="pill ${i.available_today > 0 ? 'pill-green' : 'pill-red'}">${i.available_today}</span></td>
            <td class="tabular-nums">${formatINR(i.rent_per_day)}</td>
            <td class="row-actions">
              <button class="btn btn-secondary btn-sm" onclick='openInventoryModal(${JSON.stringify(i)})'>Edit</button>
              <button class="btn btn-danger btn-sm" onclick="deleteInventoryAction('${escapeHtml(i.item_id)}','${escapeHtml(i.name)}')">Delete</button>
            </td>
          </tr>
        `).join('')}
      </tbody>
    </table>
  `;
}

function openInventoryModal(item = null) {
  const isEdit = Boolean(item);
  openModal(
    isEdit ? `Update Item (${item.item_id})` : 'Add New Inventory Item',
    `<form id="inventoryForm" class="form-grid" onsubmit="submitInventoryForm(event, ${isEdit ? `'${escapeHtml(item.item_id)}'` : 'null'})">
      <div class="form-field full">
        <label>Item Name *</label>
        <input class="input" name="name" required value="${escapeHtml(item?.name || '')}" placeholder="e.g., German Hanger Tent 40x60" />
      </div>
      <div class="form-field">
        <label>Category *</label>
        <select class="select" name="category" required>
          ${window.APP_CONFIG.validCategories.map(c => `<option value="${escapeHtml(c)}" ${item?.category === c ? 'selected' : ''}>${escapeHtml(c)}</option>`).join('')}
        </select>
      </div>
      <div class="form-field">
        <label>Total Quantity *</label>
        <input class="input" type="number" min="0" name="total_quantity" required value="${item ? item.total_quantity : ''}" placeholder="100" />
      </div>
      <div class="form-field full">
        <label>Rent Per Day (Rs.) *</label>
        <input class="input" type="number" min="0.01" step="0.01" name="rent_per_day" required value="${item ? item.rent_per_day : ''}" placeholder="500.00" />
      </div>
      <div id="invFormErr" class="form-field full"></div>
    </form>`,
    `<button class="btn btn-secondary" onclick="closeModal()">Cancel</button>
     <button class="btn btn-primary" onclick="document.getElementById('inventoryForm').requestSubmit()">${isEdit ? 'Save Changes' : 'Add Item'}</button>`
  );
}

async function submitInventoryForm(e, itemId) {
  e.preventDefault();
  const fd = new FormData(e.target);
  const payload = {
    name: fd.get('name').trim(),
    category: fd.get('category'),
    total_quantity: Number(fd.get('total_quantity')),
    rent_per_day: Number(fd.get('rent_per_day')),
  };
  try {
    if (itemId) {
      await api(`/api/inventory/${itemId}`, { method: 'PUT', body: JSON.stringify(payload) });
      showToast('Inventory item updated.');
    } else {
      await api('/api/inventory', { method: 'POST', body: JSON.stringify(payload) });
      showToast('Inventory item added.');
    }
    closeModal();
    await loadActivePage();
  } catch (err) {
    document.getElementById('invFormErr').innerHTML = `<div class="alert-box alert-error">${escapeHtml(err.message)}</div>`;
  }
}

async function deleteInventoryAction(id, name) {
  if (!confirm(`Delete inventory item '${name}' (${id})?`)) return;
  try {
    await api(`/api/inventory/${id}`, { method: 'DELETE' });
    showToast(`Item '${name}' deleted.`);
    await loadActivePage();
  } catch (err) {
    showToast(err.message, 'error');
  }
}

// =========================================================================
// 4. EQUIPMENT UNITS
// =========================================================================

async function renderEquipmentPage() {
  const [eqData, invData] = await Promise.all([api('/api/equipment'), api('/api/inventory')]);
  state.equipment = eqData.units;
  state.inventory = invData.items;

  document.getElementById('pageContent').innerHTML = `
    <div class="toolbar">
      <div class="toolbar-filters">
        <input id="eqSearch" class="input search-input" placeholder="Search unit ID, unit name, or item ID..." oninput="renderEquipmentTable()" />
        <select id="eqStatusFilter" class="select" onchange="renderEquipmentTable()">
          <option value="">All Statuses</option>
          ${window.APP_CONFIG.validUnitStatuses.map(s => `<option value="${escapeHtml(s)}">${escapeHtml(s)}</option>`).join('')}
        </select>
        <select id="eqItemFilter" class="select" onchange="renderEquipmentTable()">
          <option value="">All Inventory Items</option>
          ${state.inventory.map(i => `<option value="${escapeHtml(i.item_id)}">${escapeHtml(i.item_id)} - ${escapeHtml(i.name)}</option>`).join('')}
        </select>
      </div>
      <button class="btn btn-primary" onclick="openAddUnitModal()">+ Add Equipment Unit</button>
    </div>
    <div class="card">
      <div id="equipmentTableWrap" class="table-wrap"></div>
    </div>
  `;
  renderEquipmentTable();
}

function renderEquipmentTable() {
  const q = (document.getElementById('eqSearch')?.value || '').trim().toLowerCase();
  const st = (document.getElementById('eqStatusFilter')?.value || '').trim().toLowerCase();
  const iid = (document.getElementById('eqItemFilter')?.value || '').trim().toUpperCase();

  const rows = state.equipment.filter(u => {
    const matchQ = !q || u.unit_id.toLowerCase().includes(q) || u.unit_name.toLowerCase().includes(q) || u.item_id.toLowerCase().includes(q);
    const matchSt = !st || u.status.toLowerCase() === st;
    const matchItem = !iid || u.item_id.toUpperCase() === iid;
    return matchQ && matchSt && matchItem;
  });

  const wrap = document.getElementById('equipmentTableWrap');
  if (!rows.length) {
    wrap.innerHTML = `<div class="empty-state">No equipment units recorded matching your filters.</div>`;
    return;
  }
  wrap.innerHTML = `
    <table>
      <thead><tr><th>Unit ID</th><th>Linked Item</th><th>Unit Name</th><th>Status</th><th>Update Status</th><th>Action</th></tr></thead>
      <tbody>
        ${rows.map(u => `
          <tr>
            <td><span class="code-id">${escapeHtml(u.unit_id)}</span></td>
            <td><span class="code-id">${escapeHtml(u.item_id)}</span> ${escapeHtml(u.item_name)}</td>
            <td><strong>${escapeHtml(u.unit_name)}</strong></td>
            <td>${statusPill(u.status)}</td>
            <td>
              <select class="select" style="padding:5px 10px;font-size:12px;" onchange="changeUnitStatusAction('${escapeHtml(u.unit_id)}', this.value)">
                ${window.APP_CONFIG.validUnitStatuses.map(s => `<option value="${escapeHtml(s)}" ${u.status === s ? 'selected' : ''}>${escapeHtml(s)}</option>`).join('')}
              </select>
            </td>
            <td><button class="btn btn-danger btn-sm" onclick="deleteUnitAction('${escapeHtml(u.unit_id)}')">Delete</button></td>
          </tr>
        `).join('')}
      </tbody>
    </table>
  `;
}

function openAddUnitModal() {
  if (!state.inventory.length) {
    showToast('Please add an inventory item first before registering equipment units.', 'warning');
    return;
  }
  openModal(
    'Add Equipment Unit',
    `<form id="unitForm" class="form-grid" onsubmit="submitAddUnitForm(event)">
      <div class="form-field full">
        <label>Associated Inventory Item *</label>
        <select class="select" name="item_id" required>
          ${state.inventory.map(i => `<option value="${escapeHtml(i.item_id)}">${escapeHtml(i.item_id)} — ${escapeHtml(i.name)} (${escapeHtml(i.category)})</option>`).join('')}
        </select>
      </div>
      <div class="form-field full">
        <label>Unit Name (leave blank to use item name)</label>
        <input class="input" name="unit_name" placeholder="e.g., Tent Pole Set #1" />
      </div>
      <div class="form-field full">
        <label>Initial Status</label>
        <select class="select" name="status">
          ${window.APP_CONFIG.validUnitStatuses.map(s => `<option value="${escapeHtml(s)}">${escapeHtml(s)}</option>`).join('')}
        </select>
      </div>
      <div id="unitFormErr" class="form-field full"></div>
    </form>`,
    `<button class="btn btn-secondary" onclick="closeModal()">Cancel</button>
     <button class="btn btn-primary" onclick="document.getElementById('unitForm').requestSubmit()">Add Unit</button>`
  );
}

async function submitAddUnitForm(e) {
  e.preventDefault();
  const fd = new FormData(e.target);
  try {
    await api('/api/equipment', {
      method: 'POST',
      body: JSON.stringify({
        item_id: fd.get('item_id'),
        unit_name: fd.get('unit_name').trim() || null,
        status: fd.get('status'),
      }),
    });
    showToast('Equipment unit added.');
    closeModal();
    await loadActivePage();
  } catch (err) {
    document.getElementById('unitFormErr').innerHTML = `<div class="alert-box alert-error">${escapeHtml(err.message)}</div>`;
  }
}

async function changeUnitStatusAction(unitId, status) {
  try {
    await api(`/api/equipment/${unitId}/status`, { method: 'PATCH', body: JSON.stringify({ status }) });
    showToast(`Unit ${unitId} status updated to ${status}.`);
    await loadActivePage();
  } catch (err) {
    showToast(err.message, 'error');
  }
}

async function deleteUnitAction(unitId) {
  if (!confirm(`Delete equipment unit '${unitId}'?`)) return;
  try {
    await api(`/api/equipment/${unitId}`, { method: 'DELETE' });
    showToast(`Unit '${unitId}' deleted.`);
    await loadActivePage();
  } catch (err) {
    showToast(err.message, 'error');
  }
}

// =========================================================================
// 5. BOOKINGS & BOOKING DETAIL
// =========================================================================

async function renderBookingsPage() {
  const data = await api('/api/bookings');
  state.bookings = data.bookings;
  const params = new URLSearchParams(window.location.search);
  const initialQ = params.get('q') || '';

  document.getElementById('pageContent').innerHTML = `
    <div class="toolbar">
      <div class="toolbar-filters">
        <input id="bookSearch" class="input search-input" value="${escapeHtml(initialQ)}" placeholder="Search booking ID, customer, event, location..." oninput="renderBookingsTable()" />
        <select id="bookStatusFilter" class="select" onchange="renderBookingsTable()">
          <option value="">All Statuses</option>
          ${window.APP_CONFIG.validBookingStatuses.map(s => `<option value="${escapeHtml(s)}">${escapeHtml(s)}</option>`).join('')}
        </select>
        <select id="bookSort" class="select" onchange="changeBookingsSort(this.value)">
          <option value="booking_id:desc">Sort: Newest Booking</option>
          <option value="delivery_date:asc">Sort: Delivery Date (Soonest)</option>
          <option value="return_date:asc">Sort: Return Date</option>
          <option value="total_amount:desc">Sort: Highest Amount</option>
          <option value="remaining_amount:desc">Sort: Highest Balance</option>
        </select>
      </div>
      <button class="btn btn-primary" onclick="openNewBookingModal()">+ New Booking</button>
    </div>
    <div class="card">
      <div id="bookingsTableWrap" class="table-wrap"></div>
    </div>
  `;
  renderBookingsTable();
}

function changeBookingsSort(val) {
  const [key, dir] = val.split(':');
  state.sortState.bookings = { key, dir };
  renderBookingsTable();
}

function renderBookingsTable() {
  const q = (document.getElementById('bookSearch')?.value || '').trim().toLowerCase();
  const st = (document.getElementById('bookStatusFilter')?.value || '').trim().toLowerCase();

  let rows = state.bookings.filter(b => {
    const matchQ =
      !q ||
      b.booking_id.toLowerCase().includes(q) ||
      b.customer_name.toLowerCase().includes(q) ||
      (b.event_type || '').toLowerCase().includes(q) ||
      (b.event_location || '').toLowerCase().includes(q) ||
      b.delivery_date.includes(q);
    const matchSt = !st || b.status.toLowerCase() === st;
    return matchQ && matchSt;
  });
  const { key, dir } = state.sortState.bookings;
  rows = sortRecords(rows, key, dir);

  const wrap = document.getElementById('bookingsTableWrap');
  if (!rows.length) {
    wrap.innerHTML = `<div class="empty-state">No bookings found. Click "+ New Booking" to create one.</div>`;
    return;
  }
  wrap.innerHTML = `
    <table>
      <thead>
        <tr>
          <th>Booking ID</th>
          <th>Customer</th>
          <th>Event</th>
          <th>Delivery → Return</th>
          <th>Total</th>
          <th>Paid</th>
          <th>Remaining</th>
          <th>Status</th>
          <th>Actions</th>
        </tr>
      </thead>
      <tbody>
        ${rows.map(b => `
          <tr>
            <td><span class="code-id">${escapeHtml(b.booking_id)}</span></td>
            <td><strong>${escapeHtml(b.customer_name)}</strong><div style="font-size:11.5px;color:var(--text-muted);">${escapeHtml(b.customer_phone)}</div></td>
            <td>${escapeHtml(b.event_type || 'Event')}<div style="font-size:11.5px;color:var(--text-muted);">${escapeHtml(b.event_location || '—')}</div></td>
            <td class="tabular-nums" style="font-size:12px;">${escapeHtml(b.delivery_date)}<br><span style="color:var(--text-muted);">to ${escapeHtml(b.return_date)} (${b.total_days}d)</span></td>
            <td class="tabular-nums">${formatINR(b.total_amount)}</td>
            <td class="tabular-nums">${formatINR(b.total_paid)}</td>
            <td class="tabular-nums"><strong>${formatINR(b.remaining_amount)}</strong></td>
            <td>${statusPill(b.status)}</td>
            <td class="row-actions">
              <button class="btn btn-primary btn-sm" onclick="openBookingDetail('${escapeHtml(b.booking_id)}')">Manage</button>
            </td>
          </tr>
        `).join('')}
      </tbody>
    </table>
  `;
}

let bookingDraftItems = [];

async function openNewBookingModal() {
  try {
    const [custRes, invRes] = await Promise.all([api('/api/customers'), api('/api/inventory')]);
    const customers = custRes.customers;
    const inventory = invRes.items;
    if (!customers.length) {
      showToast('Please add a customer before creating a booking.', 'warning');
      return;
    }
    if (!inventory.length) {
      showToast('Please add inventory items before creating a booking.', 'warning');
      return;
    }
    state.customers = customers;
    state.inventory = inventory;
    const today = todayISO();
    bookingDraftItems = [{ item_id: inventory[0].item_id, quantity: 1, available: null }];

    openModal(
      'Create New Booking',
      `<form id="newBookingForm" onsubmit="submitNewBookingForm(event)">
        <div class="form-grid">
          <div class="form-field full">
            <label>Select Customer *</label>
            <select class="select" name="customer_id" required>
              ${customers.map(c => `<option value="${escapeHtml(c.customer_id)}">${escapeHtml(c.customer_id)} — ${escapeHtml(c.name)} (${escapeHtml(c.phone)})</option>`).join('')}
            </select>
          </div>
          <div class="form-field">
            <label>Event Type</label>
            <input class="input" name="event_type" placeholder="e.g., Wedding, Reception, Birthday" />
          </div>
          <div class="form-field">
            <label>Event Location</label>
            <input class="input" name="event_location" placeholder="Venue or Address" />
          </div>
          <div class="form-field">
            <label>Delivery Date *</label>
            <input class="input" type="date" id="nbDeliveryDate" name="delivery_date" required value="${today}" onchange="refreshDraftAvailability()" />
          </div>
          <div class="form-field">
            <label>Return Date *</label>
            <input class="input" type="date" id="nbReturnDate" name="return_date" required value="${today}" onchange="refreshDraftAvailability()" />
          </div>
        </div>

        <div style="margin-top:18px;display:flex;align-items:center;justify-content:space-between;">
          <div>
            <strong style="font-size:13.5px;">Booking Items</strong>
            <span id="nbDurationBadge" class="pill pill-indigo" style="margin-left:8px;">1 day</span>
          </div>
          <button type="button" class="btn btn-secondary btn-sm" onclick="addDraftItemRow()">+ Add Item Row</button>
        </div>

        <div id="nbItemsList" style="margin-top:10px;display:flex;flex-direction:column;gap:8px;"></div>

        <div class="form-grid" style="margin-top:16px;padding-top:14px;border-top:1px solid var(--border-light);">
          <div class="form-field">
            <label>Discount (Rs.)</label>
            <input class="input" type="number" min="0" step="0.01" id="nbDiscount" name="discount" value="0" oninput="recalcNewBookingTotals()" />
          </div>
          <div class="form-field">
            <label>Deposit Paid (Rs.)</label>
            <input class="input" type="number" min="0" step="0.01" id="nbDeposit" name="deposit_paid" value="0" oninput="recalcNewBookingTotals()" />
          </div>
        </div>

        <div id="nbSummaryBox" class="alert-box alert-info" style="margin-top:14px;"></div>
        <div id="nbErrorBox"></div>
      </form>`,
      `<button class="btn btn-secondary" onclick="closeModal()">Cancel</button>
       <button class="btn btn-primary" onclick="document.getElementById('newBookingForm').requestSubmit()">Confirm Booking</button>`,
      true
    );

    renderDraftItemRows();
    await refreshDraftAvailability();
  } catch (err) {
    showToast(err.message, 'error');
  }
}

function addDraftItemRow() {
  if (!state.inventory.length) return;
  bookingDraftItems.push({ item_id: state.inventory[0].item_id, quantity: 1, available: null });
  renderDraftItemRows();
  refreshDraftAvailability();
}

function removeDraftItemRow(idx) {
  if (bookingDraftItems.length <= 1) return;
  bookingDraftItems.splice(idx, 1);
  renderDraftItemRows();
  recalcNewBookingTotals();
}

function updateDraftRow(idx, field, value) {
  if (field === 'quantity') bookingDraftItems[idx].quantity = Math.max(1, Number(value || 1));
  else bookingDraftItems[idx][field] = value;
  if (field === 'item_id') refreshDraftAvailability();
  else recalcNewBookingTotals();
}

function renderDraftItemRows() {
  const wrap = document.getElementById('nbItemsList');
  wrap.innerHTML = bookingDraftItems.map((row, idx) => {
    const availBadge = row.available === null
      ? `<span style="font-size:12px;color:var(--text-muted);">Checking...</span>`
      : `<span class="pill ${row.available >= row.quantity ? 'pill-green' : 'pill-red'}">Avail: ${row.available}</span>`;
    return `
      <div style="display:grid;grid-template-columns:1fr 100px 110px auto;gap:8px;align-items:center;background:var(--bg-subtle);padding:10px;border-radius:10px;border:1px solid var(--border-light);">
        <select class="select" onchange="updateDraftRow(${idx}, 'item_id', this.value)">
          ${state.inventory.map(i => `<option value="${escapeHtml(i.item_id)}" ${row.item_id === i.item_id ? 'selected' : ''}>${escapeHtml(i.item_id)} — ${escapeHtml(i.name)} (${formatINR(i.rent_per_day)}/day)</option>`).join('')}
        </select>
        <input class="input" type="number" min="1" value="${row.quantity}" oninput="updateDraftRow(${idx}, 'quantity', this.value)" />
        <div>${availBadge}</div>
        <button type="button" class="btn btn-danger btn-sm" onclick="removeDraftItemRow(${idx})" ${bookingDraftItems.length <= 1 ? 'disabled' : ''}>×</button>
      </div>
    `;
  }).join('');
}

function getDraftDays() {
  const d1 = document.getElementById('nbDeliveryDate')?.value;
  const d2 = document.getElementById('nbReturnDate')?.value;
  if (!d1 || !d2) return 1;
  const diff = Math.round((new Date(d2) - new Date(d1)) / (1000 * 60 * 60 * 24));
  return Math.max(1, diff);
}

async function refreshDraftAvailability() {
  const d1 = document.getElementById('nbDeliveryDate')?.value;
  const d2 = document.getElementById('nbReturnDate')?.value;
  const durBadge = document.getElementById('nbDurationBadge');
  if (d1 && d2 && d2 < d1) {
    durBadge.textContent = 'Invalid dates';
    durBadge.className = 'pill pill-red';
    return;
  }
  const days = getDraftDays();
  durBadge.textContent = `${days} day(s)`;
  durBadge.className = 'pill pill-indigo';

  await Promise.all(
    bookingDraftItems.map(async (row) => {
      try {
        const res = await api(`/api/availability/item/${row.item_id}?start_date=${d1}&end_date=${d2}`);
        row.available = res.available_quantity;
      } catch (_) {
        row.available = 0;
      }
    })
  );
  renderDraftItemRows();
  recalcNewBookingTotals();
}

function recalcNewBookingTotals() {
  const days = getDraftDays();
  let subtotal = 0;
  for (const row of bookingDraftItems) {
    const item = state.inventory.find(i => i.item_id === row.item_id);
    if (item) subtotal += Number(item.rent_per_day) * Number(row.quantity || 0) * days;
  }
  const discount = Number(document.getElementById('nbDiscount')?.value || 0);
  const deposit = Number(document.getElementById('nbDeposit')?.value || 0);
  const remaining = subtotal - discount - deposit;
  const box = document.getElementById('nbSummaryBox');
  if (box) {
    box.innerHTML = `
      <div style="display:flex;justify-content:space-between;flex-wrap:wrap;gap:12px;">
        <span>Subtotal (${days}d): <strong>${formatINR(subtotal)}</strong></span>
        <span>Discount: <strong>-${formatINR(discount)}</strong></span>
        <span>Deposit: <strong>-${formatINR(deposit)}</strong></span>
        <span>Remaining Balance: <strong>${formatINR(remaining)}</strong></span>
      </div>
    `;
  }
}

async function submitNewBookingForm(e) {
  e.preventDefault();
  const errBox = document.getElementById('nbErrorBox');
  errBox.innerHTML = '';
  const fd = new FormData(e.target);
  const payload = {
    customer_id: fd.get('customer_id'),
    event_type: fd.get('event_type').trim(),
    event_location: fd.get('event_location').trim(),
    delivery_date: fd.get('delivery_date'),
    return_date: fd.get('return_date'),
    items: bookingDraftItems.map(r => ({ item_id: r.item_id, quantity: Number(r.quantity) })),
    discount: Number(fd.get('discount') || 0),
    deposit_paid: Number(fd.get('deposit_paid') || 0),
  };
  try {
    const res = await api('/api/bookings', { method: 'POST', body: JSON.stringify(payload) });
    showToast(`Booking ${res.booking.booking_id} created successfully!`);
    closeModal();
    await loadActivePage();
  } catch (err) {
    let conflictHtml = '';
    if (err.details?.conflicts?.length) {
      conflictHtml = `
        <div style="margin-top:8px;font-size:12px;">
          <strong>Conflicting Bookings:</strong>
          <ul style="margin:4px 0 0 18px;">
            ${err.details.conflicts.map(c => `<li>${escapeHtml(c.booking_id)} — ${escapeHtml(c.customer_name)} (${escapeHtml(c.delivery_date)} to ${escapeHtml(c.return_date)}, Qty: ${c.quantity_booked})</li>`).join('')}
          </ul>
        </div>
      `;
    }
    errBox.innerHTML = `<div class="alert-box alert-error">${escapeHtml(err.message)}${conflictHtml}</div>`;
  }
}

async function openBookingDetail(bookingId) {
  try {
    const [bRes, invRes] = await Promise.all([api(`/api/bookings/${bookingId}`), api('/api/inventory')]);
    const b = bRes.booking;
    state.inventory = invRes.items;
    const isConfirmed = b.status === 'Confirmed';
    const canModifyMoney = b.status !== 'Cancelled';

    const html = `
      <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;margin-bottom:16px;">
        <div>
          <span class="code-id">${escapeHtml(b.booking_id)}</span>
          <strong style="font-size:16px;margin-left:8px;">${escapeHtml(b.customer_name)}</strong>
          <span style="color:var(--text-muted);font-size:12.5px;margin-left:6px;">(${escapeHtml(b.customer_phone)})</span>
        </div>
        ${statusPill(b.status)}
      </div>

      <div class="form-grid" style="background:var(--bg-subtle);padding:14px;border-radius:12px;border:1px solid var(--border-light);margin-bottom:16px;font-size:13px;">
        <div><span style="color:var(--text-muted);">Event Type:</span> <strong>${escapeHtml(b.event_type || 'N/A')}</strong></div>
        <div><span style="color:var(--text-muted);">Location:</span> <strong>${escapeHtml(b.event_location || 'N/A')}</strong></div>
        <div><span style="color:var(--text-muted);">Delivery Date:</span> <strong class="tabular-nums">${escapeHtml(b.delivery_date)}</strong></div>
        <div><span style="color:var(--text-muted);">Return Date:</span> <strong class="tabular-nums">${escapeHtml(b.return_date)} (${b.total_days}d)</strong></div>
      </div>

      <h4 style="font-size:14px;margin-bottom:8px;">Booked Items</h4>
      <div class="table-wrap" style="border:1px solid var(--border-light);border-radius:10px;margin-bottom:14px;">
        <table>
          <thead><tr><th>Item</th><th>Qty</th><th>Rate/Day</th><th>Total</th><th>Return Progress</th><th></th></tr></thead>
          <tbody>
            ${b.items.map(it => `
              <tr>
                <td><span class="code-id">${escapeHtml(it.item_id)}</span> ${escapeHtml(it.item_name)}</td>
                <td class="tabular-nums">${it.quantity}</td>
                <td class="tabular-nums">${formatINR(it.price_per_day)}</td>
                <td class="tabular-nums"><strong>${formatINR(it.total)}</strong></td>
                <td style="font-size:12px;" class="tabular-nums">
                  Good: ${it.returned_quantity} · Dmg: ${it.damaged_quantity} · Mis: ${it.missing_quantity}
                  ${it.remaining_to_return > 0 ? `<br><span style="color:var(--status-amber-text);font-weight:600;">${it.remaining_to_return} pending</span>` : `<br><span style="color:var(--status-green-text);font-weight:600;">Accounted</span>`}
                </td>
                <td>
                  ${isConfirmed && b.items.length > 1 && (it.returned_quantity + it.damaged_quantity + it.missing_quantity === 0)
                    ? `<button class="btn btn-danger btn-sm" onclick="removeItemFromBookingAction('${escapeHtml(b.booking_id)}','${escapeHtml(it.booking_item_id)}')">Remove</button>`
                    : ''}
                </td>
              </tr>
            `).join('')}
          </tbody>
        </table>
      </div>

      ${isConfirmed ? `
        <form onsubmit="addItemToBookingAction(event, '${escapeHtml(b.booking_id)}')" style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:18px;background:var(--bg-subtle);padding:10px;border-radius:10px;">
          <select class="select" name="item_id" style="flex:1;min-width:180px;">
            ${state.inventory.map(i => `<option value="${escapeHtml(i.item_id)}">${escapeHtml(i.item_id)} — ${escapeHtml(i.name)} (${formatINR(i.rent_per_day)}/d)</option>`).join('')}
          </select>
          <input class="input" type="number" min="1" name="quantity" value="1" style="width:90px;" />
          <button type="submit" class="btn btn-secondary btn-sm">+ Add Item</button>
        </form>
      ` : ''}

      <div style="display:grid;grid-template-columns:1fr 1fr;gap:14px;margin-bottom:16px;">
        <div class="card" style="padding:14px;">
          <h4 style="font-size:13px;margin-bottom:8px;">Financial Summary</h4>
          <div style="display:flex;flex-direction:column;gap:5px;font-size:12.5px;" class="tabular-nums">
            <div style="display:flex;justify-content:space-between;"><span>Base Rent Subtotal</span><strong>${formatINR(b.total_amount)}</strong></div>
            <div style="display:flex;justify-content:space-between;"><span>Late + Extra Charges</span><strong>+${formatINR(b.late_charges + b.extra_charges)}</strong></div>
            <div style="display:flex;justify-content:space-between;"><span>Discount Applied</span><strong>-${formatINR(b.discount)}</strong></div>
            <div style="display:flex;justify-content:space-between;"><span>Deposit Paid</span><strong>-${formatINR(b.deposit_paid)}</strong></div>
            <div style="display:flex;justify-content:space-between;"><span>Subsequent Payments</span><strong>-${formatINR(b.subsequent_paid)}</strong></div>
            <div style="display:flex;justify-content:space-between;border-top:1px solid var(--border-light);padding-top:6px;margin-top:4px;font-size:14px;">
              <span>Remaining Balance</span><strong style="color:var(--brand-primary);">${formatINR(b.remaining_amount)}</strong>
            </div>
          </div>
        </div>
        <div class="card" style="padding:14px;">
          <h4 style="font-size:13px;margin-bottom:8px;">Payments (${b.payments.length}) &amp; Returns (${b.returns.length})</h4>
          <div style="font-size:12px;max-height:140px;overflow-y:auto;">
            ${b.payments.map(p => `<div>• <strong>${escapeHtml(p.payment_id)}</strong>: ${formatINR(p.payment_amount)} on ${escapeHtml(p.payment_date)}</div>`).join('')}
            ${b.returns.map(r => `<div>• <strong>${escapeHtml(r.return_id)}</strong> (${escapeHtml(r.item_name)}): Ret ${r.returned_quantity}, Dmg ${r.damaged_quantity}, Mis ${r.missing_quantity}</div>`).join('')}
            ${!b.payments.length && !b.returns.length ? '<span style="color:var(--text-muted);">No subsequent payments or return records yet.</span>' : ''}
          </div>
        </div>
      </div>

      <div id="detailErrBox"></div>
    `;

    const footer = `
      <div style="display:flex;gap:8px;flex-wrap:wrap;width:100%;justify-content:space-between;">
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          ${canModifyMoney && b.remaining_amount > 0 ? `<button class="btn btn-primary btn-sm" onclick="openRecordPaymentModal('${escapeHtml(b.booking_id)}')">Record Payment</button>` : ''}
          ${isConfirmed && b.remaining_amount > 0 ? `<button class="btn btn-secondary btn-sm" onclick="openApplyDiscountModal('${escapeHtml(b.booking_id)}')">Apply Discount</button>` : ''}
          ${isConfirmed ? `<button class="btn btn-secondary btn-sm" onclick="openRecordReturnModal('${escapeHtml(b.booking_id)}')">Record Return &amp; Damage</button>` : ''}
          ${isConfirmed ? `<button class="btn btn-secondary btn-sm" onclick="closeBookingAction('${escapeHtml(b.booking_id)}')">Close Booking</button>` : ''}
          ${isConfirmed ? `<button class="btn btn-danger btn-sm" onclick="cancelBookingAction('${escapeHtml(b.booking_id)}', ${b.deposit_paid})">Cancel Booking</button>` : ''}
        </div>
        <button class="btn btn-secondary btn-sm" onclick="closeModal()">Done</button>
      </div>
    `;
    openModal(`Booking Details — ${b.booking_id}`, html, footer, true);
  } catch (err) {
    showToast(err.message, 'error');
  }
}

async function addItemToBookingAction(e, bookingId) {
  e.preventDefault();
  const fd = new FormData(e.target);
  try {
    await api(`/api/bookings/${bookingId}/items`, {
      method: 'POST',
      body: JSON.stringify({ item_id: fd.get('item_id'), quantity: Number(fd.get('quantity')) }),
    });
    showToast('Item added to booking.');
    await openBookingDetail(bookingId);
    await loadActivePage();
  } catch (err) {
    document.getElementById('detailErrBox').innerHTML = `<div class="alert-box alert-error">${escapeHtml(err.message)}</div>`;
  }
}

async function removeItemFromBookingAction(bookingId, bookingItemId) {
  if (!confirm('Remove this item from the booking?')) return;
  try {
    await api(`/api/bookings/${bookingId}/items/${bookingItemId}`, { method: 'DELETE' });
    showToast('Item removed from booking.');
    await openBookingDetail(bookingId);
    await loadActivePage();
  } catch (err) {
    document.getElementById('detailErrBox').innerHTML = `<div class="alert-box alert-error">${escapeHtml(err.message)}</div>`;
  }
}

async function cancelBookingAction(bookingId, depositPaid) {
  const msg = depositPaid > 0
    ? `This booking has a deposit of ${formatINR(depositPaid)}. Confirm cancellation and refund/forfeiture policy?`
    : `Cancel booking ${bookingId}?`;
  if (!confirm(msg)) return;
  try {
    await api(`/api/bookings/${bookingId}/cancel`, { method: 'POST' });
    showToast(`Booking ${bookingId} cancelled.`);
    closeModal();
    await loadActivePage();
  } catch (err) {
    showToast(err.message, 'error');
  }
}

// =========================================================================
// 6. PAYMENTS, DISCOUNTS, RETURNS & CLOSE BOOKING
// =========================================================================

async function openRecordPaymentModal(bookingId) {
  try {
    const res = await api(`/api/bookings/${bookingId}`);
    const b = res.booking;
    openModal(
      `Record Payment — ${b.booking_id}`,
      `<form id="payForm" onsubmit="submitPaymentForm(event, '${escapeHtml(b.booking_id)}')">
        <div class="alert-box alert-info">
          Customer: <strong>${escapeHtml(b.customer_name)}</strong><br>
          Total Rental: <strong>${formatINR(b.total_amount)}</strong> · Discount: <strong>${formatINR(b.discount)}</strong> · Deposit: <strong>${formatINR(b.deposit_paid)}</strong><br>
          Remaining Balance: <strong style="font-size:15px;">${formatINR(b.remaining_amount)}</strong>
        </div>
        <div class="form-grid">
          <div class="form-field full">
            <label>Payment Type</label>
            <select class="select" id="payType" name="pay_type" onchange="togglePayAmountField(${b.remaining_amount})">
              <option value="full">Full Payment (${formatINR(b.remaining_amount)})</option>
              <option value="partial">Partial Payment</option>
            </select>
          </div>
          <div class="form-field full" id="payAmtWrap" style="display:none;">
            <label>Payment Amount (Rs.) *</label>
            <input class="input" type="number" step="0.01" min="0.01" max="${b.remaining_amount}" id="payAmountInput" name="payment_amount" value="${b.remaining_amount}" />
          </div>
        </div>
        <div id="payErrBox" style="margin-top:12px;"></div>
      </form>`,
      `<button class="btn btn-secondary" onclick="closeModal()">Cancel</button>
       <button class="btn btn-primary" onclick="document.getElementById('payForm').requestSubmit()">Save Payment</button>`
    );
  } catch (err) {
    showToast(err.message, 'error');
  }
}

function togglePayAmountField(rem) {
  const isPartial = document.getElementById('payType').value === 'partial';
  document.getElementById('payAmtWrap').style.display = isPartial ? 'flex' : 'none';
  if (!isPartial) document.getElementById('payAmountInput').value = rem;
}

async function submitPaymentForm(e, bookingId) {
  e.preventDefault();
  const isFull = document.getElementById('payType').value === 'full';
  const payload = isFull
    ? { full_payment: true }
    : { full_payment: false, payment_amount: Number(document.getElementById('payAmountInput').value) };
  try {
    await api(`/api/bookings/${bookingId}/payments`, { method: 'POST', body: JSON.stringify(payload) });
    showToast('Payment recorded successfully.');
    closeModal();
    await loadActivePage();
  } catch (err) {
    document.getElementById('payErrBox').innerHTML = `<div class="alert-box alert-error">${escapeHtml(err.message)}</div>`;
  }
}

async function openApplyDiscountModal(bookingId) {
  const res = await api(`/api/bookings/${bookingId}`);
  const b = res.booking;
  openModal(
    `Apply Discount — ${b.booking_id}`,
    `<form id="discForm" onsubmit="submitDiscountForm(event, '${escapeHtml(b.booking_id)}')">
      <div class="alert-box alert-info">
        Current Discount: <strong>${formatINR(b.discount)}</strong><br>
        Remaining Balance: <strong>${formatINR(b.remaining_amount)}</strong>
      </div>
      <div class="form-field">
        <label>Additional Discount Amount (Rs.) *</label>
        <input class="input" type="number" step="0.01" min="0.01" max="${b.remaining_amount}" name="additional_discount" required />
      </div>
      <div id="discErrBox" style="margin-top:12px;"></div>
    </form>`,
    `<button class="btn btn-secondary" onclick="closeModal()">Cancel</button>
     <button class="btn btn-primary" onclick="document.getElementById('discForm').requestSubmit()">Apply Discount</button>`
  );
}

async function submitDiscountForm(e, bookingId) {
  e.preventDefault();
  const fd = new FormData(e.target);
  try {
    await api(`/api/bookings/${bookingId}/discount`, {
      method: 'POST',
      body: JSON.stringify({ additional_discount: Number(fd.get('additional_discount')) }),
    });
    showToast('Discount applied.');
    closeModal();
    await loadActivePage();
  } catch (err) {
    document.getElementById('discErrBox').innerHTML = `<div class="alert-box alert-error">${escapeHtml(err.message)}</div>`;
  }
}

async function openRecordReturnModal(bookingId) {
  try {
    const [bRes, eqRes] = await Promise.all([api(`/api/bookings/${bookingId}`), api('/api/equipment?status=Available')]);
    const b = bRes.booking;
    const availUnits = eqRes.units;
    const pendingItems = b.items.filter(it => it.remaining_to_return > 0);
    if (!pendingItems.length) {
      showToast('All items in this booking are already accounted for.', 'info');
      return;
    }

    const html = `
      <form id="returnForm" onsubmit="submitReturnForm(event, '${escapeHtml(b.booking_id)}')">
        <div class="alert-box alert-info">
          Booking <strong>${escapeHtml(b.booking_id)}</strong> — ${escapeHtml(b.customer_name)}. Enter return, damage, missing quantities, and any late/extra charges. Leave all quantities at 0 to skip an item.
        </div>
        <div style="display:flex;flex-direction:column;gap:14px;">
          ${pendingItems.map(it => {
            const matchingUnits = availUnits.filter(u => u.item_id === it.item_id);
            return `
              <div class="card" style="padding:14px;" data-return-item="${escapeHtml(it.item_id)}">
                <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
                  <div><strong>${escapeHtml(it.item_name)}</strong> <span class="code-id">${escapeHtml(it.item_id)}</span></div>
                  <span class="pill pill-amber">Remaining to Account: ${it.remaining_to_return} of ${it.quantity}</span>
                </div>
                <div class="form-grid" style="grid-template-columns:repeat(auto-fit, minmax(120px, 1fr));">
                  <div class="form-field">
                    <label>Returned (Good)</label>
                    <input class="input" type="number" min="0" max="${it.remaining_to_return}" name="ret_${escapeHtml(it.item_id)}" value="${it.remaining_to_return}" />
                  </div>
                  <div class="form-field">
                    <label>Damaged</label>
                    <input class="input" type="number" min="0" max="${it.remaining_to_return}" name="dmg_${escapeHtml(it.item_id)}" value="0" onchange="toggleDamageUnitPicker('${escapeHtml(it.item_id)}', this.value)" />
                  </div>
                  <div class="form-field">
                    <label>Missing</label>
                    <input class="input" type="number" min="0" max="${it.remaining_to_return}" name="mis_${escapeHtml(it.item_id)}" value="0" />
                  </div>
                  <div class="form-field">
                    <label>Late Charges (Rs.)</label>
                    <input class="input" type="number" min="0" step="0.01" name="late_${escapeHtml(it.item_id)}" value="0" />
                  </div>
                  <div class="form-field">
                    <label>Extra Charges (Rs.)</label>
                    <input class="input" type="number" min="0" step="0.01" name="extra_${escapeHtml(it.item_id)}" value="0" />
                  </div>
                </div>
                ${matchingUnits.length ? `
                  <div id="dmgUnits_${escapeHtml(it.item_id)}" style="display:none;margin-top:10px;padding-top:10px;border-top:1px dashed var(--border-strong);">
                    <label style="font-size:12px;font-weight:600;display:block;margin-bottom:6px;">Mark specific Available Equipment Units as Damaged:</label>
                    <div style="display:flex;gap:10px;flex-wrap:wrap;margin-bottom:8px;">
                      ${matchingUnits.map(u => `
                        <label style="display:inline-flex;align-items:center;gap:4px;font-size:12px;background:var(--bg-subtle);padding:4px 8px;border-radius:6px;">
                          <input type="checkbox" name="units_${escapeHtml(it.item_id)}" value="${escapeHtml(u.unit_id)}" />
                          ${escapeHtml(u.unit_id)} (${escapeHtml(u.unit_name)})
                        </label>
                      `).join('')}
                    </div>
                    <select class="select" name="unit_status_${escapeHtml(it.item_id)}" style="padding:5px 10px;font-size:12px;">
                      <option value="Broken">Mark selected as Broken</option>
                      <option value="Maintenance">Mark selected as Maintenance</option>
                    </select>
                  </div>
                ` : ''}
              </div>
            `;
          }).join('')}
        </div>
        <div id="retErrBox" style="margin-top:12px;"></div>
      </form>
    `;

    openModal(
      `Record Return & Damage — ${b.booking_id}`,
      html,
      `<button class="btn btn-secondary" onclick="closeModal()">Cancel</button>
       <button class="btn btn-primary" onclick="document.getElementById('returnForm').requestSubmit()">Save Return Record(s)</button>`,
      true
    );
  } catch (err) {
    showToast(err.message, 'error');
  }
}

function toggleDamageUnitPicker(itemId, dmgVal) {
  const el = document.getElementById(`dmgUnits_${itemId}`);
  if (el) el.style.display = Number(dmgVal) > 0 ? 'block' : 'none';
}

async function submitReturnForm(e, bookingId) {
  e.preventDefault();
  const fd = new FormData(e.target);
  const cards = document.querySelectorAll('[data-return-item]');
  const items = [];
  cards.forEach(card => {
    const itemId = card.getAttribute('data-return-item');
    const ret = Number(fd.get(`ret_${itemId}`) || 0);
    const dmg = Number(fd.get(`dmg_${itemId}`) || 0);
    const mis = Number(fd.get(`mis_${itemId}`) || 0);
    if (ret + dmg + mis > 0) {
      items.push({
        item_id: itemId,
        returned_quantity: ret,
        damaged_quantity: dmg,
        missing_quantity: mis,
        late_charges: Number(fd.get(`late_${itemId}`) || 0),
        extra_charges: Number(fd.get(`extra_${itemId}`) || 0),
        unit_ids_to_update: fd.getAll(`units_${itemId}`),
        damaged_unit_status: fd.get(`unit_status_${itemId}`) || 'Broken',
      });
    }
  });
  if (!items.length) {
    document.getElementById('retErrBox').innerHTML = `<div class="alert-box alert-error">Please enter quantities for at least one item.</div>`;
    return;
  }
  try {
    await api(`/api/bookings/${bookingId}/returns`, { method: 'POST', body: JSON.stringify({ items }) });
    showToast('Return & damage records saved.');
    closeModal();
    await loadActivePage();
  } catch (err) {
    document.getElementById('retErrBox').innerHTML = `<div class="alert-box alert-error">${escapeHtml(err.message)}</div>`;
  }
}

async function closeBookingAction(bookingId) {
  try {
    await api(`/api/bookings/${bookingId}/close`, {
      method: 'POST',
      body: JSON.stringify({ confirm_with_balance: false }),
    });
    showToast(`Booking ${bookingId} marked as CLOSED.`);
    closeModal();
    await loadActivePage();
  } catch (err) {
    if (err.details?.requires_balance_confirmation) {
      if (confirm(`Booking ${bookingId} still has an outstanding balance of ${formatINR(err.details.remaining_amount)}. Close anyway?`)) {
        try {
          await api(`/api/bookings/${bookingId}/close`, {
            method: 'POST',
            body: JSON.stringify({ confirm_with_balance: true }),
          });
          showToast(`Booking ${bookingId} marked as CLOSED.`);
          closeModal();
          await loadActivePage();
        } catch (err2) {
          showToast(err2.message, 'error');
        }
      }
      return;
    }
    showToast(err.message, 'error');
  }
}

async function renderPaymentsReturnsPage() {
  const data = await api('/api/dashboard');
  const allBookingsRes = await api('/api/bookings');
  const confirmed = allBookingsRes.bookings.filter(b => b.status === 'Confirmed');

  document.getElementById('pageContent').innerHTML = `
    <div style="display:flex;flex-direction:column;gap:22px;">
      <div class="card">
        <div class="card-header">
          <div>
            <h3 class="card-title">Pending Payments</h3>
            <div class="card-subtitle">Record full or partial payments, or apply discounts on remaining balances</div>
          </div>
        </div>
        <div class="table-wrap">
          ${data.pending_payments.length ? `
            <table>
              <thead><tr><th>Booking</th><th>Customer</th><th>Total</th><th>Discount</th><th>Paid</th><th>Remaining</th><th>Actions</th></tr></thead>
              <tbody>
                ${data.pending_payments.map(b => `
                  <tr>
                    <td><span class="code-id">${escapeHtml(b.booking_id)}</span></td>
                    <td><strong>${escapeHtml(b.customer_name)}</strong><div style="font-size:11.5px;color:var(--text-muted);">${escapeHtml(b.customer_phone)}</div></td>
                    <td class="tabular-nums">${formatINR(b.total_amount)}</td>
                    <td class="tabular-nums">${formatINR(b.discount)}</td>
                    <td class="tabular-nums">${formatINR(b.total_paid)}</td>
                    <td class="tabular-nums"><strong style="color:var(--status-amber-text);">${formatINR(b.remaining_amount)}</strong></td>
                    <td class="row-actions">
                      <button class="btn btn-primary btn-sm" onclick="openRecordPaymentModal('${escapeHtml(b.booking_id)}')">Record Payment</button>
                      ${b.status === 'Confirmed' ? `<button class="btn btn-secondary btn-sm" onclick="openApplyDiscountModal('${escapeHtml(b.booking_id)}')">Discount</button>` : ''}
                      <button class="btn btn-secondary btn-sm" onclick="openBookingDetail('${escapeHtml(b.booking_id)}')">View</button>
                    </td>
                  </tr>
                `).join('')}
              </tbody>
            </table>
          ` : '<div class="empty-state">No pending payments across active bookings.</div>'}
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <div>
            <h3 class="card-title">Active Bookings — Returns, Damage &amp; Closure</h3>
            <div class="card-subtitle">Account for returned, damaged, or missing items before closing a booking</div>
          </div>
        </div>
        <div class="table-wrap">
          ${confirmed.length ? `
            <table>
              <thead><tr><th>Booking</th><th>Customer</th><th>Delivery → Return</th><th>Items Status</th><th>Balance</th><th>Actions</th></tr></thead>
              <tbody>
                ${confirmed.map(b => {
                  const pendingItems = b.items.reduce((acc, it) => acc + it.remaining_to_return, 0);
                  const missingItems = b.items.reduce((acc, it) => acc + it.missing_quantity, 0);
                  return `
                    <tr>
                      <td><span class="code-id">${escapeHtml(b.booking_id)}</span></td>
                      <td><strong>${escapeHtml(b.customer_name)}</strong></td>
                      <td class="tabular-nums">${escapeHtml(b.delivery_date)} → ${escapeHtml(b.return_date)}</td>
                      <td>
                        ${pendingItems > 0 ? `<span class="pill pill-amber">${pendingItems} unreturned</span>` : `<span class="pill pill-green">All accounted</span>`}
                        ${missingItems > 0 ? `<span class="pill pill-red" style="margin-left:4px;">${missingItems} missing</span>` : ''}
                      </td>
                      <td class="tabular-nums">${formatINR(b.remaining_amount)}</td>
                      <td class="row-actions">
                        <button class="btn btn-secondary btn-sm" onclick="openRecordReturnModal('${escapeHtml(b.booking_id)}')">Record Return</button>
                        <button class="btn btn-primary btn-sm" onclick="closeBookingAction('${escapeHtml(b.booking_id)}')">Close Booking</button>
                      </td>
                    </tr>
                  `;
                }).join('')}
              </tbody>
            </table>
          ` : '<div class="empty-state">No confirmed bookings awaiting returns.</div>'}
        </div>
      </div>
    </div>
  `;
}

// =========================================================================
// 7. CALENDAR & AVAILABILITY
// =========================================================================

async function renderCalendarPage() {
  const invRes = await api('/api/inventory');
  state.inventory = invRes.items;
  const today = todayISO();

  document.getElementById('pageContent').innerHTML = `
    <div style="display:flex;flex-direction:column;gap:22px;">
      <div class="card">
        <div class="card-header">
          <div>
            <h3 class="card-title" id="calTitle">Availability Calendar</h3>
            <div class="card-subtitle">Click any date to inspect bookings or track daily available stock for a specific item</div>
          </div>
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
            <select id="calItemSelect" class="select" onchange="changeCalendarItem(this.value)">
              <option value="">General Bookings Calendar</option>
              ${state.inventory.map(i => `<option value="${escapeHtml(i.item_id)}" ${state.calendarItemId === i.item_id ? 'selected' : ''}>Track: ${escapeHtml(i.item_id)} — ${escapeHtml(i.name)}</option>`).join('')}
            </select>
            <button class="btn btn-secondary btn-sm" onclick="shiftCalendarMonth(-1)">← Prev</button>
            <button class="btn btn-secondary btn-sm" onclick="resetCalendarToday()">Today</button>
            <button class="btn btn-secondary btn-sm" onclick="shiftCalendarMonth(1)">Next →</button>
          </div>
        </div>
        <div id="calendarGridWrap"></div>
      </div>

      <div class="card">
        <div class="card-header">
          <div>
            <h3 class="card-title">Date-Range Availability Report</h3>
            <div class="card-subtitle">Check peak booked and available stock across any delivery–return date range</div>
          </div>
          <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
            <input type="date" id="availStart" class="input" value="${today}" />
            <span>to</span>
            <input type="date" id="availEnd" class="input" value="${today}" />
            <label style="display:inline-flex;align-items:center;gap:6px;font-size:13px;">
              <input type="checkbox" id="availOnlyCheck" /> Only Available
            </label>
            <button class="btn btn-primary btn-sm" onclick="runAvailabilityReport()">Check Availability</button>
          </div>
        </div>
        <div id="availReportWrap" class="table-wrap"></div>
      </div>
    </div>
  `;
  await loadCalendarData();
  await runAvailabilityReport();
}

async function shiftCalendarMonth(delta) {
  let m = state.calendarMonth + delta;
  let y = state.calendarYear;
  if (m < 1) { m = 12; y -= 1; }
  if (m > 12) { m = 1; y += 1; }
  state.calendarMonth = m;
  state.calendarYear = y;
  await loadCalendarData();
}

async function resetCalendarToday() {
  const now = new Date();
  state.calendarYear = now.getFullYear();
  state.calendarMonth = now.getMonth() + 1;
  await loadCalendarData();
}

async function changeCalendarItem(itemId) {
  state.calendarItemId = itemId;
  await loadCalendarData();
}

async function loadCalendarData() {
  const qs = new URLSearchParams({
    year: String(state.calendarYear),
    month: String(state.calendarMonth),
  });
  if (state.calendarItemId) qs.set('item_id', state.calendarItemId);

  const cal = await api(`/api/calendar?${qs.toString()}`);
  document.getElementById('calTitle').textContent = cal.item_id
    ? `${cal.month_name} ${cal.year} — Stock for ${cal.item_name} (${cal.item_id})`
    : `${cal.month_name} ${cal.year} — Bookings Calendar`;

  const today = todayISO();
  const weekdays = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
  let cellsHtml = weekdays.map(w => `<div class="cal-head">${w}</div>`).join('');

  for (let i = 0; i < cal.first_weekday; i++) {
    cellsHtml += `<div class="cal-cell empty"></div>`;
  }

  for (const day of cal.days) {
    const isToday = day.date === today;
    const stockBadge = day.available_stock !== undefined
      ? `<span class="cal-stock-pill ${day.available_stock > 0 ? 'pill-green' : 'pill-red'}">Avail: ${day.available_stock}</span>`
      : (day.active_bookings_count > 0 ? `<span class="pill pill-green" style="padding:1px 7px;font-size:10.5px;">${day.active_bookings_count}</span>` : '');

    const chips = day.bookings.slice(0, 2).map(b => `
      <div class="cal-chip ${b.status === 'Closed' ? 'closed' : ''}">${escapeHtml(b.booking_id)} · ${escapeHtml(b.customer_name)}</div>
    `).join('');
    const more = day.bookings.length > 2 ? `<div style="font-size:10.5px;color:var(--text-muted);font-weight:600;">+${day.bookings.length - 2} more</div>` : '';

    cellsHtml += `
      <div class="cal-cell ${isToday ? 'today' : ''}" onclick='openCalendarDayModal(${JSON.stringify(day)})'>
        <div class="cal-day-top">
          <span>${day.day}</span>
          ${stockBadge}
        </div>
        ${chips}${more}
      </div>
    `;
  }

  document.getElementById('calendarGridWrap').innerHTML = `<div class="calendar-grid">${cellsHtml}</div>`;
}

function openCalendarDayModal(day) {
  const html = `
    ${day.available_stock !== undefined ? `<div class="alert-box alert-info">Available Stock on ${escapeHtml(day.date)}: <strong>${day.available_stock}</strong></div>` : ''}
    ${day.bookings.length ? `
      <table>
        <thead><tr><th>Booking ID</th><th>Customer</th><th>Event</th><th>Role on Date</th><th>Status</th><th></th></tr></thead>
        <tbody>
          ${day.bookings.map(b => {
            const tags = [];
            if (b.is_delivery_day) tags.push('Delivery');
            if (b.is_return_day) tags.push('Return');
            if (!tags.length) tags.push('Active Rental');
            return `
              <tr>
                <td><span class="code-id">${escapeHtml(b.booking_id)}</span></td>
                <td><strong>${escapeHtml(b.customer_name)}</strong></td>
                <td>${escapeHtml(b.event_type)}</td>
                <td>${tags.join(' &amp; ')}</td>
                <td>${statusPill(b.status)}</td>
                <td><button class="btn btn-secondary btn-sm" onclick="openBookingDetail('${escapeHtml(b.booking_id)}')">Manage</button></td>
              </tr>
            `;
          }).join('')}
        </tbody>
      </table>
    ` : '<div class="empty-state">No active bookings on this date.</div>'}
  `;
  openModal(`Schedule for ${day.date}`, html, `<button class="btn btn-secondary" onclick="closeModal()">Close</button>`, true);
}

async function runAvailabilityReport() {
  const start = document.getElementById('availStart').value;
  const end = document.getElementById('availEnd').value;
  const onlyAvail = document.getElementById('availOnlyCheck').checked;
  const wrap = document.getElementById('availReportWrap');
  try {
    const res = await api(`/api/availability/report?start_date=${start}&end_date=${end}&only_available=${onlyAvail}`);
    if (!res.items.length) {
      wrap.innerHTML = `<div class="empty-state">No matching inventory items found for this date range.</div>`;
      return;
    }
    wrap.innerHTML = `
      <table>
        <thead>
          <tr><th>Item ID</th><th>Item Name</th><th>Category</th><th>Catalog Qty</th><th>Unavailable</th><th>Peak Booked</th><th>Available</th><th>Rent/Day</th><th>Conflicts</th></tr>
        </thead>
        <tbody>
          ${res.items.map(i => `
            <tr>
              <td><span class="code-id">${escapeHtml(i.item_id)}</span></td>
              <td><strong>${escapeHtml(i.item_name)}</strong></td>
              <td>${escapeHtml(i.category)}</td>
              <td class="tabular-nums">${i.total_quantity}</td>
              <td class="tabular-nums">${i.unavailable_units}</td>
              <td class="tabular-nums">${i.peak_booked_quantity}</td>
              <td class="tabular-nums"><span class="pill ${i.available_quantity > 0 ? 'pill-green' : 'pill-red'}">${i.available_quantity}</span></td>
              <td class="tabular-nums">${formatINR(i.rent_per_day)}</td>
              <td>
                ${i.conflicts.length
                  ? `<button class="btn btn-secondary btn-sm" onclick='showConflictsModal(${JSON.stringify(i)})'>View (${i.conflicts.length})</button>`
                  : `<span style="color:var(--text-muted);font-size:12px;">None</span>`}
              </td>
            </tr>
          `).join('')}
        </tbody>
      </table>
    `;
  } catch (err) {
    wrap.innerHTML = `<div class="alert-box alert-error" style="margin:16px;">${escapeHtml(err.message)}</div>`;
  }
}

function showConflictsModal(itemDetail) {
  openModal(
    `Conflicting Bookings — ${itemDetail.item_name}`,
    `<table>
      <thead><tr><th>Booking ID</th><th>Customer</th><th>Delivery</th><th>Return</th><th>Qty Booked</th><th>Status</th></tr></thead>
      <tbody>
        ${itemDetail.conflicts.map(c => `
          <tr>
            <td><span class="code-id">${escapeHtml(c.booking_id)}</span></td>
            <td>${escapeHtml(c.customer_name)}</td>
            <td class="tabular-nums">${escapeHtml(c.delivery_date)}</td>
            <td class="tabular-nums">${escapeHtml(c.return_date)}</td>
            <td class="tabular-nums"><strong>${c.quantity_booked}</strong></td>
            <td>${statusPill(c.status)}</td>
          </tr>
        `).join('')}
      </tbody>
    </table>`,
    `<button class="btn btn-secondary" onclick="closeModal()">Close</button>`,
    true
  );
}

// =========================================================================
// 8. REPORTS & DAMAGE ANALYTICS
// =========================================================================

let activeReportRows = [];
let activeReportName = 'damage_report';

async function renderReportsPage() {
  const data = await api('/api/dashboard');
  state.dashboard = data;
  const { kpis, revenue_summary: rev } = data;

  document.getElementById('pageContent').innerHTML = `
    <div class="analytics-grid-2">
      <div class="insight-card">
        <div>
          <h3>Financial Revenue Summary</h3>
          <div class="insight-muted">Exact calculation across all non-cancelled bookings</div>
        </div>
        <div class="insight-metrics" style="margin-top:16px;">
          <div class="insight-stat"><span>Base Rent Booked</span><strong class="tabular-nums">${formatINR(rev.total_base_rent)}</strong></div>
          <div class="insight-stat"><span>Net Booked Revenue</span><strong class="tabular-nums">${formatINR(rev.total_booked_net_revenue)}</strong></div>
          <div class="insight-stat"><span>Total Collected Revenue</span><strong class="tabular-nums">${formatINR(rev.total_collected_revenue)}</strong></div>
          <div class="insight-stat"><span>Outstanding Balance</span><strong class="tabular-nums">${formatINR(rev.total_outstanding_balance)}</strong></div>
          <div class="insight-stat"><span>Late + Extra Charges</span><strong class="tabular-nums">${formatINR(rev.total_late_charges + rev.total_extra_charges)}</strong></div>
          <div class="insight-stat"><span>Discounts Given</span><strong class="tabular-nums">-${formatINR(rev.total_discounts)}</strong></div>
        </div>
      </div>

      <div class="card card-stretch">
        <div class="card-header">
          <div>
            <h3 class="card-title">Booking Summary Breakdown</h3>
            <div class="card-subtitle">Status distribution across all recorded bookings</div>
          </div>
        </div>
        <div class="card-body card-body-grow">
          <div class="kpi-grid" style="grid-template-columns:1fr 1fr;margin-bottom:0;flex:1;">
            <div class="kpi-card" style="box-shadow:none;"><div class="kpi-meta"><span class="kpi-label">Total Bookings</span><strong class="kpi-value tabular-nums">${kpis.total_bookings}</strong></div></div>
            <div class="kpi-card" style="box-shadow:none;"><div class="kpi-meta"><span class="kpi-label">Confirmed (Active)</span><strong class="kpi-value tabular-nums" style="color:var(--status-green-text);">${kpis.confirmed_bookings}</strong></div></div>
            <div class="kpi-card" style="box-shadow:none;"><div class="kpi-meta"><span class="kpi-label">Closed (Completed)</span><strong class="kpi-value tabular-nums" style="color:var(--status-indigo-text);">${kpis.closed_bookings}</strong></div></div>
            <div class="kpi-card" style="box-shadow:none;"><div class="kpi-meta"><span class="kpi-label">Cancelled</span><strong class="kpi-value tabular-nums" style="color:var(--status-red-text);">${kpis.cancelled_bookings}</strong></div></div>
          </div>
        </div>
      </div>
    </div>

    <div class="card">
      <div class="card-header">
        <div class="tabs" id="reportTabs">
          <button class="tab-btn active" onclick="switchReportTab('damage_report', this)">Damage &amp; Missing (${data.damage_report.length})</button>
          <button class="tab-btn" onclick="switchReportTab('todays_deliveries', this)">Today's Deliveries (${data.todays_deliveries.length})</button>
          <button class="tab-btn" onclick="switchReportTab('todays_returns', this)">Today's Returns (${data.todays_returns.length})</button>
          <button class="tab-btn" onclick="switchReportTab('pending_payments', this)">Pending Payments (${data.pending_payments.length})</button>
          <button class="tab-btn" onclick="switchReportTab('available_inventory_today', this)">Inventory Today (${data.available_inventory_today.length})</button>
        </div>
        <button class="btn btn-secondary btn-sm" onclick="exportActiveReportCsv()">Export CSV</button>
      </div>
      <div id="reportTableWrap" class="table-wrap"></div>
    </div>
  `;

  switchReportTab('damage_report', document.querySelector('#reportTabs .tab-btn'));
}

function switchReportTab(key, btn) {
  if (btn) {
    document.querySelectorAll('#reportTabs .tab-btn').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
  }
  activeReportName = key;
  const data = state.dashboard;
  const wrap = document.getElementById('reportTableWrap');

  if (key === 'damage_report') {
    activeReportRows = data.damage_report;
    if (!activeReportRows.length) {
      wrap.innerHTML = `<div class="empty-state">No damaged or missing items recorded.</div>`;
      return;
    }
    wrap.innerHTML = `
      <table>
        <thead><tr><th>Return ID</th><th>Booking</th><th>Customer</th><th>Item</th><th>Damaged</th><th>Missing</th><th>Late Charges</th><th>Extra Charges</th></tr></thead>
        <tbody>
          ${activeReportRows.map(r => `
            <tr>
              <td><span class="code-id">${escapeHtml(r.return_id)}</span></td>
              <td><a href="#" onclick="event.preventDefault();openBookingDetail('${escapeHtml(r.booking_id)}')"><span class="code-id">${escapeHtml(r.booking_id)}</span></a></td>
              <td>${escapeHtml(r.customer_name)}</td>
              <td>${escapeHtml(r.item_name)} (${escapeHtml(r.item_id)})</td>
              <td class="tabular-nums">${r.damaged_quantity > 0 ? `<span class="pill pill-amber">${r.damaged_quantity}</span>` : '0'}</td>
              <td class="tabular-nums">${r.missing_quantity > 0 ? `<span class="pill pill-red">${r.missing_quantity}</span>` : '0'}</td>
              <td class="tabular-nums">${formatINR(r.late_charges)}</td>
              <td class="tabular-nums">${formatINR(r.extra_charges)}</td>
            </tr>
          `).join('')}
        </tbody>
      </table>
    `;
  } else if (key === 'available_inventory_today') {
    activeReportRows = data.available_inventory_today;
    if (!activeReportRows.length) {
      wrap.innerHTML = `<div class="empty-state">Inventory is empty.</div>`;
      return;
    }
    wrap.innerHTML = `
      <table>
        <thead><tr><th>Item ID</th><th>Item Name</th><th>Category</th><th>Catalog Qty</th><th>Unavailable</th><th>Effective</th><th>Available Today</th></tr></thead>
        <tbody>
          ${activeReportRows.map(i => `
            <tr>
              <td><span class="code-id">${escapeHtml(i.item_id)}</span></td>
              <td><strong>${escapeHtml(i.item_name)}</strong></td>
              <td>${escapeHtml(i.category)}</td>
              <td class="tabular-nums">${i.total_quantity}</td>
              <td class="tabular-nums">${i.unavailable_units}</td>
              <td class="tabular-nums">${i.effective_stock}</td>
              <td class="tabular-nums"><span class="pill ${i.available_quantity > 0 ? 'pill-green' : 'pill-red'}">${i.available_quantity}</span></td>
            </tr>
          `).join('')}
        </tbody>
      </table>
    `;
  } else {
    activeReportRows = data[key] || [];
    if (!activeReportRows.length) {
      wrap.innerHTML = `<div class="empty-state">No records in this report.</div>`;
      return;
    }
    wrap.innerHTML = `
      <table>
        <thead><tr><th>Booking ID</th><th>Customer</th><th>Event</th><th>Delivery → Return</th><th>Total</th><th>Remaining</th><th>Status</th></tr></thead>
        <tbody>
          ${activeReportRows.map(b => `
            <tr>
              <td><a href="#" onclick="event.preventDefault();openBookingDetail('${escapeHtml(b.booking_id)}')"><span class="code-id">${escapeHtml(b.booking_id)}</span></a></td>
              <td><strong>${escapeHtml(b.customer_name)}</strong></td>
              <td>${escapeHtml(b.event_type || 'N/A')} · ${escapeHtml(b.event_location || 'N/A')}</td>
              <td class="tabular-nums">${escapeHtml(b.delivery_date)} → ${escapeHtml(b.return_date)}</td>
              <td class="tabular-nums">${formatINR(b.total_amount)}</td>
              <td class="tabular-nums">${formatINR(b.remaining_amount)}</td>
              <td>${statusPill(b.status)}</td>
            </tr>
          `).join('')}
        </tbody>
      </table>
    `;
  }
}

function exportActiveReportCsv() {
  if (!activeReportRows.length) {
    showToast('No rows available to export.', 'warning');
    return;
  }
  const cols = Object.keys(activeReportRows[0]).filter(k => typeof activeReportRows[0][k] !== 'object');
  const lines = [cols.join(',')];
  for (const row of activeReportRows) {
    lines.push(cols.map(c => `"${String(row[c] ?? '').replace(/"/g, '""')}"`).join(','));
  }
  const blob = new Blob([lines.join('\n')], { type: 'text/csv;charset=utf-8;' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  const slug = window.APP_CONFIG?.currentUser?.tenant?.slug || 'tentflow';
  a.download = `${slug}_${activeReportName}_${todayISO()}.csv`;
  a.click();
}


// =========================================================================
// 9. BUSINESS ONBOARDING, SETTINGS, STAFF & PLATFORM SUPER ADMIN
// =========================================================================

async function renderOnboardingPage() {
  const res = await api('/api/workspace/settings');
  const t = res.tenant;
  document.getElementById('pageContent').innerHTML = `
    <section class="page-header">
      <div>
        <h2 class="page-header-title">Welcome to ${escapeHtml(t.business_name)}</h2>
        <p class="page-header-desc">Complete your workspace setup to launch your private tent house dashboard.</p>
      </div>
      <span class="code-id">Workspace ${escapeHtml(t.tenant_id)}</span>
    </section>

    <div class="card" style="max-width:720px;">
      <div class="card-header">
        <div>
          <h3 class="card-title">Confirm Workspace Details</h3>
          <div class="card-subtitle">You can update these details anytime in Business Settings</div>
        </div>
      </div>
      <div class="card-body">
        <form id="onboardingForm" class="form-grid" onsubmit="submitOnboardingForm(event)">
          <div class="form-field">
            <label>Business Name *</label>
            <input class="input" name="business_name" required value="${escapeHtml(t.business_name)}" />
          </div>
          <div class="form-field">
            <label>Contact Email *</label>
            <input class="input" type="email" name="contact_email" required value="${escapeHtml(t.contact_email)}" />
          </div>
          <div class="form-field">
            <label>Contact Phone (10 digits) *</label>
            <input class="input" name="contact_phone" required pattern="[0-9]{10}" maxlength="10" value="${escapeHtml(t.contact_phone)}" />
          </div>
          <div class="form-field">
            <label>Business Address</label>
            <input class="input" name="address" value="${escapeHtml(t.address)}" placeholder="Shop address, City" />
          </div>
          <div id="onboardErr" class="form-field full"></div>
          <div class="form-field full" style="flex-direction:row;justify-content:flex-end;gap:10px;margin-top:6px;">
            <button type="submit" class="btn btn-primary">Complete Setup &amp; Launch Dashboard →</button>
          </div>
        </form>
      </div>
    </div>
  `;
}

async function submitOnboardingForm(e) {
  e.preventDefault();
  const fd = new FormData(e.target);
  try {
    await api('/api/workspace/settings', {
      method: 'PUT',
      body: JSON.stringify({
        business_name: fd.get('business_name').trim(),
        contact_email: fd.get('contact_email').trim(),
        contact_phone: fd.get('contact_phone').trim(),
        address: fd.get('address').trim(),
        onboarding_completed: true,
      }),
    });
    window.location.href = '/dashboard';
  } catch (err) {
    document.getElementById('onboardErr').innerHTML = `<div class="alert-box alert-error">${escapeHtml(err.message)}</div>`;
  }
}

async function renderSettingsPage() {
  const res = await api('/api/workspace/settings');
  const t = res.tenant;
  document.getElementById('pageContent').innerHTML = `
    <section class="page-header">
      <div>
        <h2 class="page-header-title">Business Settings</h2>
        <p class="page-header-desc">Manage workspace identity, contact details, and tenant configuration.</p>
      </div>
      <span class="code-id">${escapeHtml(t.tenant_id)} · ${escapeHtml(t.slug)}</span>
    </section>

    <div class="card" style="max-width:740px;">
      <div class="card-header">
        <div>
          <h3 class="card-title">Workspace Profile</h3>
          <div class="card-subtitle">Status: ${escapeHtml(t.status)}</div>
        </div>
      </div>
      <div class="card-body">
        <form id="settingsForm" class="form-grid" onsubmit="submitSettingsForm(event)">
          <div class="form-field">
            <label>Business Name *</label>
            <input class="input" name="business_name" required value="${escapeHtml(t.business_name)}" />
          </div>
          <div class="form-field">
            <label>Contact Email *</label>
            <input class="input" type="email" name="contact_email" required value="${escapeHtml(t.contact_email)}" />
          </div>
          <div class="form-field">
            <label>Contact Phone (10 digits) *</label>
            <input class="input" name="contact_phone" required pattern="[0-9]{10}" maxlength="10" value="${escapeHtml(t.contact_phone)}" />
          </div>
          <div class="form-field">
            <label>Address</label>
            <input class="input" name="address" value="${escapeHtml(t.address)}" />
          </div>
          <div id="settingsErr" class="form-field full"></div>
          <div class="form-field full" style="flex-direction:row;justify-content:flex-end;">
            <button type="submit" class="btn btn-primary">Save Settings</button>
          </div>
        </form>
      </div>
    </div>
  `;
}

async function submitSettingsForm(e) {
  e.preventDefault();
  const fd = new FormData(e.target);
  try {
    await api('/api/workspace/settings', {
      method: 'PUT',
      body: JSON.stringify({
        business_name: fd.get('business_name').trim(),
        contact_email: fd.get('contact_email').trim(),
        contact_phone: fd.get('contact_phone').trim(),
        address: fd.get('address').trim(),
      }),
    });
    showToast('Business settings saved.');
    setTimeout(() => window.location.reload(), 500);
  } catch (err) {
    document.getElementById('settingsErr').innerHTML = `<div class="alert-box alert-error">${escapeHtml(err.message)}</div>`;
  }
}

async function renderStaffPage() {
  const res = await api('/api/workspace/staff');
  const staff = res.staff || [];
  document.getElementById('pageContent').innerHTML = `
    <section class="page-header">
      <div>
        <h2 class="page-header-title">Staff Management</h2>
        <p class="page-header-desc">Create individual staff logins and assign workspace permissions.</p>
      </div>
      <button class="btn btn-primary" onclick="openAddStaffModal()">+ Add Staff Member</button>
    </section>

    <div class="card">
      <div class="table-wrap">
        <table>
          <thead>
            <tr><th>User ID</th><th>Name</th><th>Email</th><th>Role</th><th>Permissions</th><th>Status</th><th>Actions</th></tr>
          </thead>
          <tbody>
            ${staff.map(u => `
              <tr>
                <td><span class="code-id">${escapeHtml(u.user_id)}</span></td>
                <td><strong>${escapeHtml(u.full_name)}</strong><div style="font-size:11.5px;color:var(--text-muted);">${escapeHtml(u.phone || '—')}</div></td>
                <td>${escapeHtml(u.email)}</td>
                <td><span class="pill ${u.role === 'OWNER' ? 'pill-green' : 'pill-indigo'}">${escapeHtml(u.role)}</span></td>
                <td style="font-size:12px;">${u.role === 'OWNER' ? 'Full Workspace Access' : (u.permissions || []).map(p => escapeHtml(p)).join(', ')}</td>
                <td>${u.is_active ? '<span class="pill pill-green">Active</span>' : '<span class="pill pill-red">Inactive</span>'}</td>
                <td class="row-actions">
                  ${u.role === 'STAFF' ? `
                    <button class="btn btn-secondary btn-sm" onclick='openEditStaffModal(${JSON.stringify(u)})'>Permissions</button>
                    <button class="btn ${u.is_active ? 'btn-danger' : 'btn-primary'} btn-sm" onclick="toggleStaffActive('${escapeHtml(u.user_id)}', ${!u.is_active})">${u.is_active ? 'Deactivate' : 'Activate'}</button>
                  ` : '<span style="color:var(--text-muted);font-size:12px;">Workspace Owner</span>'}
                </td>
              </tr>
            `).join('')}
          </tbody>
        </table>
      </div>
    </div>
  `;
}

function openAddStaffModal() {
  const perms = window.APP_CONFIG?.allPermissions || [];
  openModal(
    'Add Staff Member',
    `<form id="staffCreateForm" class="form-grid" onsubmit="submitAddStaffForm(event)">
      <div class="form-field">
        <label>Full Name *</label>
        <input class="input" name="full_name" required minlength="2" placeholder="e.g., Ankit Verma" />
      </div>
      <div class="form-field">
        <label>Phone</label>
        <input class="input" name="phone" maxlength="10" placeholder="9876543210" />
      </div>
      <div class="form-field">
        <label>Email *</label>
        <input class="input" type="email" name="email" required placeholder="staff@yourbusiness.com" />
      </div>
      <div class="form-field">
        <label>Password * (8+ chars, letter &amp; digit)</label>
        <input class="input" type="password" name="password" required minlength="8" />
      </div>
      <div class="form-field full">
        <label>Assigned Permissions</label>
        <div class="perm-grid">
          ${perms.map(p => `
            <label class="perm-item">
              <input type="checkbox" name="permissions" value="${escapeHtml(p)}" ${['dashboard','bookings','customers','inventory','calendar','payments','returns'].includes(p) ? 'checked' : ''} />
              <span>${escapeHtml(p)}</span>
            </label>
          `).join('')}
        </div>
      </div>
      <div id="staffErr" class="form-field full"></div>
    </form>`,
    `<button class="btn btn-secondary" onclick="closeModal()">Cancel</button>
     <button class="btn btn-primary" onclick="document.getElementById('staffCreateForm').requestSubmit()">Create Staff Account</button>`,
    true
  );
}

async function submitAddStaffForm(e) {
  e.preventDefault();
  const fd = new FormData(e.target);
  try {
    await api('/api/workspace/staff', {
      method: 'POST',
      body: JSON.stringify({
        full_name: fd.get('full_name').trim(),
        phone: fd.get('phone').trim(),
        email: fd.get('email').trim(),
        password: fd.get('password'),
        permissions: fd.getAll('permissions'),
      }),
    });
    showToast('Staff member created.');
    closeModal();
    await renderStaffPage();
  } catch (err) {
    document.getElementById('staffErr').innerHTML = `<div class="alert-box alert-error">${escapeHtml(err.message)}</div>`;
  }
}

function openEditStaffModal(u) {
  const perms = window.APP_CONFIG?.allPermissions || [];
  openModal(
    `Edit Permissions — ${u.full_name}`,
    `<form id="staffEditForm" class="form-grid" onsubmit="submitEditStaffForm(event, '${escapeHtml(u.user_id)}')">
      <div class="form-field full">
        <label>Assigned Permissions</label>
        <div class="perm-grid">
          ${perms.map(p => `
            <label class="perm-item">
              <input type="checkbox" name="permissions" value="${escapeHtml(p)}" ${(u.permissions || []).includes(p) ? 'checked' : ''} />
              <span>${escapeHtml(p)}</span>
            </label>
          `).join('')}
        </div>
      </div>
      <div id="staffEditErr" class="form-field full"></div>
    </form>`,
    `<button class="btn btn-secondary" onclick="closeModal()">Cancel</button>
     <button class="btn btn-primary" onclick="document.getElementById('staffEditForm').requestSubmit()">Save Permissions</button>`
  );
}

async function submitEditStaffForm(e, userId) {
  e.preventDefault();
  const fd = new FormData(e.target);
  try {
    await api(`/api/workspace/staff/${userId}`, {
      method: 'PATCH',
      body: JSON.stringify({ permissions: fd.getAll('permissions') }),
    });
    showToast('Permissions updated.');
    closeModal();
    await renderStaffPage();
  } catch (err) {
    document.getElementById('staffEditErr').innerHTML = `<div class="alert-box alert-error">${escapeHtml(err.message)}</div>`;
  }
}

async function toggleStaffActive(userId, nextActive) {
  try {
    await api(`/api/workspace/staff/${userId}`, {
      method: 'PATCH',
      body: JSON.stringify({ is_active: nextActive }),
    });
    showToast(nextActive ? 'Staff account activated.' : 'Staff account deactivated.');
    await renderStaffPage();
  } catch (err) {
    showToast(err.message, 'error');
  }
}

async function renderAdminPage() {
  const data = await api('/api/admin/overview');
  const stats = data.platform_stats;
  const businesses = data.businesses || [];

  document.getElementById('pageContent').innerHTML = `
    <section class="page-header">
      <div>
        <h2 class="page-header-title">Platform Super Admin Console</h2>
        <p class="page-header-desc">Monitor registered workspaces, account health, and platform status without exposing private tenant records.</p>
      </div>
      <span class="pill pill-green">Tenant Data Isolated</span>
    </section>

    <section class="stats-grid-4">
      <div class="kpi-card"><div class="kpi-meta"><span class="kpi-label">Registered Businesses</span><strong class="kpi-value tabular-nums">${stats.total_businesses}</strong><div class="kpi-sub">${stats.active_businesses} active · ${stats.suspended_businesses} suspended</div></div><div class="kpi-icon"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 21h18"/><path d="M5 21V7l8-4v18"/><path d="M19 21V11l-6-4"/><path d="M9 9v.01"/><path d="M9 12v.01"/><path d="M9 15v.01"/></svg></div></div>
      <div class="kpi-card"><div class="kpi-meta"><span class="kpi-label">Active Workspaces</span><strong class="kpi-value tabular-nums">${stats.active_businesses}</strong><div class="kpi-sub">Operational tenants</div></div><div class="kpi-icon"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="20 6 9 17 4 12"/></svg></div></div>
      <div class="kpi-card"><div class="kpi-meta"><span class="kpi-label">Total Platform Users</span><strong class="kpi-value tabular-nums">${stats.total_platform_users}</strong><div class="kpi-sub">Owners, staff &amp; admins</div></div><div class="kpi-icon indigo"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/></svg></div></div>
      <div class="kpi-card"><div class="kpi-meta"><span class="kpi-label">Active Auth Sessions</span><strong class="kpi-value tabular-nums">${stats.active_sessions}</strong><div class="kpi-sub">Live verified tokens</div></div><div class="kpi-icon"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/></svg></div></div>
    </section>

    <div class="card">
      <div class="card-header">
        <div>
          <h3 class="card-title">Registered Tent House Workspaces</h3>
          <div class="card-subtitle">Platform-level registry (metadata &amp; aggregate counts only)</div>
        </div>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr><th>Tenant ID</th><th>Business Name</th><th>Contact</th><th>Users</th><th>Customers</th><th>Bookings</th><th>Status</th><th>Action</th></tr>
          </thead>
          <tbody>
            ${businesses.map(b => `
              <tr>
                <td><span class="code-id">${escapeHtml(b.tenant_id)}</span></td>
                <td><strong>${escapeHtml(b.business_name)}</strong><div style="font-size:11.5px;color:var(--text-muted);">${escapeHtml(b.slug)}</div></td>
                <td>${escapeHtml(b.contact_email)}<div style="font-size:11.5px;color:var(--text-muted);">${escapeHtml(b.contact_phone || '—')}</div></td>
                <td class="tabular-nums">${b.user_count}</td>
                <td class="tabular-nums">${b.customer_count}</td>
                <td class="tabular-nums">${b.booking_count}</td>
                <td>${b.status === 'Active' ? '<span class="pill pill-green">Active</span>' : '<span class="pill pill-red">Suspended</span>'}</td>
                <td>
                  <button class="btn ${b.status === 'Active' ? 'btn-danger' : 'btn-primary'} btn-sm" onclick="toggleTenantStatusAction('${escapeHtml(b.tenant_id)}', '${b.status === 'Active' ? 'Suspended' : 'Active'}')">
                    ${b.status === 'Active' ? 'Suspend' : 'Activate'}
                  </button>
                </td>
              </tr>
            `).join('')}
          </tbody>
        </table>
      </div>
    </div>
  `;
}

async function toggleTenantStatusAction(tenantId, nextStatus) {
  if (!confirm(`Set workspace ${tenantId} status to ${nextStatus}?`)) return;
  try {
    await api(`/api/admin/tenants/${tenantId}/status`, {
      method: 'PATCH',
      body: JSON.stringify({ status: nextStatus }),
    });
    showToast(`Workspace ${tenantId} updated to ${nextStatus}.`);
    await renderAdminPage();
  } catch (err) {
    showToast(err.message, 'error');
  }
}
