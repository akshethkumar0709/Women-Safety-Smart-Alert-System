/**
 * Admin Dashboard JS
 * - Loads alerts from API with filters
 * - Renders OpenStreetMap with alert markers
 * - Auto-refreshes every 30 seconds
 * - Status update actions (acknowledge, resolve)
 */

const TOKEN = sessionStorage.getItem('access_token');
let map, markerGroup;
let refreshInterval;
let refreshCountdown = 30;

function authHeaders() {
    return {
        'Content-Type': 'application/json',
        'Authorization': `Bearer ${TOKEN}`,
    };
}

function formatTime(iso) {
    if (!iso) return '--';
    return new Date(iso).toLocaleString('en-IN', { dateStyle: 'short', timeStyle: 'short' });
}

function badgeHTML(value, type) {
    return `<span class="sg-badge sg-badge-${value}">${value}</span>`;
}

// ── Map Setup ───────────────────────────────────────────

function initMap() {
    map = L.map('alert-map', {
        zoomControl: true,
        scrollWheelZoom: true,
    }).setView([20.5937, 78.9629], 5); // India center

    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
        attribution: '&copy; OpenStreetMap contributors',
        maxZoom: 18,
    }).addTo(map);

    markerGroup = L.layerGroup().addTo(map);
}

function updateMapMarkers(alerts) {
    markerGroup.clearLayers();

    const colors = {
        critical: '#c084fc',
        high: '#f87171',
        medium: '#fbbf24',
        low: '#34d399',
    };

    const bounds = [];

    alerts.forEach(a => {
        if (!a.latitude || !a.longitude) return;

        const color = colors[a.severity] || '#94a3b8';
        const icon = L.divIcon({
            className: '',
            html: `<div style="
                width: 14px; height: 14px;
                background: ${color};
                border: 2px solid #fff;
                border-radius: 50%;
                box-shadow: 0 0 10px ${color}80;
                ${a.severity === 'critical' ? 'animation: badge-blink 1.5s infinite;' : ''}
            "></div>`,
            iconSize: [14, 14],
            iconAnchor: [7, 7],
        });

        const marker = L.marker([a.latitude, a.longitude], { icon }).addTo(markerGroup);
        marker.bindPopup(`
            <div style="font-family: Inter, sans-serif; font-size: 13px; min-width: 180px;">
                <strong>${a.alert_id}</strong><br>
                <span style="color: ${color}; font-weight: 600;">${a.severity.toUpperCase()}</span>
                &middot; ${a.status}<br>
                <small>${formatTime(a.triggered_at)}</small><br>
                <small>${a.latitude.toFixed(4)}, ${a.longitude.toFixed(4)}</small>
            </div>
        `);

        bounds.push([a.latitude, a.longitude]);
    });

    if (bounds.length > 0) {
        map.fitBounds(bounds, { padding: [40, 40], maxZoom: 14 });
    }
}

// ── Load Alerts ─────────────────────────────────────────

async function loadAlerts() {
    const loading = document.getElementById('table-loading');
    const empty = document.getElementById('table-empty');
    const table = document.getElementById('alerts-table');
    const tbody = document.getElementById('alerts-tbody');

    loading.classList.remove('d-none');
    table.classList.add('d-none');
    empty.classList.add('d-none');

    const status = document.getElementById('filter-status').value;
    const severity = document.getElementById('filter-severity').value;

    // Build URL — use active endpoint for active filters, history for all
    let url = '/api/alert/active';
    if (status && !['triggered', 'acknowledged', 'responding'].includes(status)) {
        // For resolved/false_alarm, we need to query differently
        url = '/api/alert/history?limit=100';
        if (status) url += `&status=${status}`;
    }

    try {
        const resp = await fetch(url, { headers: authHeaders() });
        const data = await resp.json();

        loading.classList.add('d-none');

        let alerts = data.data?.alerts || [];

        // Client-side severity filter
        if (severity) {
            alerts = alerts.filter(a => a.severity === severity);
        }

        // Client-side status filter for active endpoint
        if (status && ['triggered', 'acknowledged', 'responding'].includes(status)) {
            alerts = alerts.filter(a => a.status === status);
        }

        // Update stats
        updateStats(data.data?.alerts || alerts);

        // Update map
        updateMapMarkers(alerts);

        if (!alerts.length) {
            empty.classList.remove('d-none');
            return;
        }

        tbody.innerHTML = alerts.map(a => `
            <tr>
                <td>
                    <code class="small" style="cursor: pointer; color: var(--sg-primary);"
                          onclick="showAlertDetail('${a.alert_id}')">
                        ${a.alert_id}
                    </code>
                </td>
                <td>${a.user_id || '--'}</td>
                <td>${badgeHTML(a.status)}</td>
                <td>${badgeHTML(a.severity)}</td>
                <td class="fw-semibold">${a.risk_score?.score ?? '--'}</td>
                <td class="small text-muted">${a.latitude?.toFixed(4) ?? '--'}, ${a.longitude?.toFixed(4) ?? '--'}</td>
                <td class="small text-muted">${formatTime(a.triggered_at)}</td>
                <td>
                    <div class="d-flex gap-1">
                        ${a.status === 'triggered' ? `
                            <button class="btn btn-sm btn-outline-warning" onclick="acknowledgeAlert('${a.alert_id}')" title="Acknowledge">
                                <i class="bi bi-check-lg"></i>
                            </button>
                        ` : ''}
                        ${a.is_active !== false ? `
                            <button class="btn btn-sm btn-outline-success" onclick="resolveAlert('${a.alert_id}')" title="Resolve">
                                <i class="bi bi-check-circle"></i>
                            </button>
                            <button class="btn btn-sm btn-outline-secondary" onclick="dismissAlert('${a.alert_id}')" title="False Alarm">
                                <i class="bi bi-x-circle"></i>
                            </button>
                        ` : ''}
                    </div>
                </td>
            </tr>
        `).join('');

        table.classList.remove('d-none');
    } catch (err) {
        loading.classList.add('d-none');
        empty.classList.remove('d-none');
        console.error('Failed to load alerts:', err);
    }
}

function updateStats(alerts) {
    if (!alerts) return;
    const counts = { triggered: 0, acknowledged: 0, responding: 0, resolved: 0 };
    alerts.forEach(a => {
        if (counts[a.status] !== undefined) counts[a.status]++;
    });
    document.getElementById('stat-triggered').textContent = counts.triggered;
    document.getElementById('stat-acknowledged').textContent = counts.acknowledged;
    document.getElementById('stat-responding').textContent = counts.responding;
    document.getElementById('stat-resolved').textContent = counts.resolved;
}

// ── Alert Actions ───────────────────────────────────────

async function acknowledgeAlert(alertId) {
    try {
        await fetch(`/api/alert/${alertId}/acknowledge`, {
            method: 'PATCH',
            headers: authHeaders(),
        });
        loadAlerts();
    } catch (e) { console.error(e); }
}

async function resolveAlert(alertId) {
    try {
        await fetch(`/api/alert/${alertId}/resolve`, {
            method: 'PATCH',
            headers: authHeaders(),
            body: JSON.stringify({ false_alarm: false }),
        });
        loadAlerts();
    } catch (e) { console.error(e); }
}

async function dismissAlert(alertId) {
    try {
        await fetch(`/api/alert/${alertId}/resolve`, {
            method: 'PATCH',
            headers: authHeaders(),
            body: JSON.stringify({ false_alarm: true }),
        });
        loadAlerts();
    } catch (e) { console.error(e); }
}

// ── Alert Detail Modal ──────────────────────────────────

async function showAlertDetail(alertId) {
    try {
        const resp = await fetch(`/api/alert/${alertId}`, { headers: authHeaders() });
        const data = await resp.json();
        if (!data.success) return;

        const a = data.data.alert;
        const rs = a.risk_score;

        let factorsHtml = '';
        if (rs && rs.factors) {
            factorsHtml = Object.entries(rs.factors).map(([k, v]) => `
                <tr>
                    <td class="small fw-semibold">${k.replace(/_/g, ' ')}</td>
                    <td class="text-center">${v.score}</td>
                    <td class="text-center">${v.weight}</td>
                    <td class="text-center">${v.weighted_score?.toFixed(1) ?? '--'}</td>
                    <td class="small text-muted">${v.detail}</td>
                </tr>
            `).join('');
        }

        document.getElementById('modal-body-content').innerHTML = `
            <div class="row g-3">
                <div class="col-md-6">
                    <p class="small text-muted mb-1">Alert ID</p>
                    <p class="fw-bold">${a.alert_id}</p>
                </div>
                <div class="col-md-3">
                    <p class="small text-muted mb-1">Status</p>
                    <p>${badgeHTML(a.status)}</p>
                </div>
                <div class="col-md-3">
                    <p class="small text-muted mb-1">Severity</p>
                    <p>${badgeHTML(a.severity)}</p>
                </div>
                <div class="col-md-4">
                    <p class="small text-muted mb-1">Triggered</p>
                    <p class="small">${formatTime(a.triggered_at)}</p>
                </div>
                <div class="col-md-4">
                    <p class="small text-muted mb-1">Location</p>
                    <p class="small">${a.latitude?.toFixed(5)}, ${a.longitude?.toFixed(5)}</p>
                </div>
                <div class="col-md-4">
                    <p class="small text-muted mb-1">Risk Score</p>
                    <p class="fw-bold fs-4" style="color: var(--sg-${a.severity === 'critical' ? 'primary' : a.severity === 'high' ? 'danger' : a.severity === 'medium' ? 'warning' : 'success'});">${rs?.score ?? '--'}/100</p>
                </div>
            </div>
            ${a.description ? `<div class="mt-2"><p class="small text-muted mb-1">Description</p><p class="small">${a.description}</p></div>` : ''}
            ${factorsHtml ? `
                <hr class="sg-divider">
                <h6 class="fw-semibold mb-2"><i class="bi bi-graph-up"></i> Risk Factor Breakdown</h6>
                <div class="table-responsive">
                    <table class="table table-sm sg-table" style="font-size: 0.8rem;">
                        <thead><tr><th>Factor</th><th class="text-center">Score</th><th class="text-center">Weight</th><th class="text-center">Weighted</th><th>Detail</th></tr></thead>
                        <tbody>${factorsHtml}</tbody>
                    </table>
                </div>
            ` : ''}
        `;

        const modal = new bootstrap.Modal(document.getElementById('alertDetailModal'));
        modal.show();
    } catch (e) { console.error(e); }
}

// ── Filters ─────────────────────────────────────────────

function resetFilters() {
    document.getElementById('filter-status').value = 'triggered';
    document.getElementById('filter-severity').value = '';
    loadAlerts();
}

// ── Auto-Refresh (30s) ──────────────────────────────────

function startAutoRefresh() {
    refreshCountdown = 30;
    clearInterval(refreshInterval);

    refreshInterval = setInterval(() => {
        refreshCountdown--;
        document.getElementById('refresh-timer').textContent = `Auto-refresh in ${refreshCountdown}s`;

        if (refreshCountdown <= 0) {
            loadAlerts();
            refreshCountdown = 30;
        }
    }, 1000);
}

// ── Init ────────────────────────────────────────────────
document.addEventListener('DOMContentLoaded', () => {
    initMap();
    loadAlerts();
    startAutoRefresh();
});
