/**
 * SafeGuard SOS Engine — Zero-Friction Emergency Module
 * ══════════════════════════════════════════════════════════
 *
 * Design principles:
 *   1. Tap = instant alert (no confirmation)
 *   2. Haptic feedback on every state change
 *   3. Works offline (IndexedDB queue + background sync)
 *   4. Continuous geolocation (watchPosition)
 *   5. Retry with exponential backoff
 *   6. 5-second cooldown prevents duplicates
 *   7. Visual state machine: idle → sending → sent → cooldown → idle
 */

'use strict';

// ══════════════════════════════════════════════════════════
// CONFIGURATION
// ══════════════════════════════════════════════════════════

const CONFIG = {
    COOLDOWN_SECONDS: 5,           // Double-tap protection
    GEO_TIMEOUT: 5000,             // Max wait for GPS (ms)
    GEO_MAX_AGE: 30000,            // Accept cached position up to 30s old
    RETRY_MAX: 3,                  // Max API retries
    RETRY_BASE_DELAY: 1000,        // Base retry delay (doubles each time)
    ALERT_RESET_DELAY: 30000,      // Reset SOS button after 30s
    FALLBACK_LAT: 28.6139,         // Delhi fallback coords
    FALLBACK_LNG: 77.2090,
};

// ══════════════════════════════════════════════════════════
// STATE
// ══════════════════════════════════════════════════════════

const STATE = {
    phase: 'idle',                 // idle | sending | sent | cooldown
    currentLat: CONFIG.FALLBACK_LAT,
    currentLng: CONFIG.FALLBACK_LNG,
    locationAccuracy: null,
    hasRealLocation: false,
    isOnline: navigator.onLine,
    geoWatchId: null,
    cooldownTimer: null,
    wakeLock: null,
};

// ══════════════════════════════════════════════════════════
// DOM REFS (cached once)
// ══════════════════════════════════════════════════════════

let DOM = {};

function cacheDOMRefs() {
    DOM = {
        btn:          document.getElementById('sos-btn'),
        hint:         document.getElementById('sos-hint'),
        feedback:     document.getElementById('sos-feedback'),
        cooldown:     document.getElementById('sos-cooldown'),
        cooldownText: document.getElementById('cooldown-text'),
        connDot:      document.getElementById('conn-dot'),
        connText:     document.getElementById('conn-text'),
        locationText: document.getElementById('location-text'),
        panelSOS:     document.getElementById('panel-sos'),
        panelHistory: document.getElementById('panel-history'),
        tabSOS:       document.getElementById('tab-sos'),
        tabHistory:   document.getElementById('tab-history'),
        historyList:  document.getElementById('history-list'),
        historyLoading: document.getElementById('history-loading'),
        historyEmpty: document.getElementById('history-empty'),
        installBanner: document.getElementById('install-banner'),
    };
}

// ══════════════════════════════════════════════════════════
// AUTH
// ══════════════════════════════════════════════════════════

function getToken() {
    return sessionStorage.getItem('access_token') || '';
}

function authHeaders() {
    return {
        'Content-Type': 'application/json',
        'Authorization': `Bearer ${getToken()}`,
    };
}

// ══════════════════════════════════════════════════════════
// GEOLOCATION — continuous tracking via watchPosition
// ══════════════════════════════════════════════════════════

function startGeoTracking() {
    if (!navigator.geolocation) {
        updateLocationUI('GPS unavailable — using fallback');
        return;
    }

    // Get initial position immediately
    navigator.geolocation.getCurrentPosition(
        (pos) => onGeoSuccess(pos),
        (err) => updateLocationUI('Location: using last known'),
        { enableHighAccuracy: true, timeout: CONFIG.GEO_TIMEOUT, maximumAge: CONFIG.GEO_MAX_AGE }
    );

    // Then watch continuously
    STATE.geoWatchId = navigator.geolocation.watchPosition(
        (pos) => onGeoSuccess(pos),
        () => {},  // Silently ignore watch errors
        { enableHighAccuracy: true, maximumAge: CONFIG.GEO_MAX_AGE }
    );
}

function onGeoSuccess(pos) {
    STATE.currentLat = pos.coords.latitude;
    STATE.currentLng = pos.coords.longitude;
    STATE.locationAccuracy = pos.coords.accuracy;
    STATE.hasRealLocation = true;

    const accText = STATE.locationAccuracy
        ? `±${Math.round(STATE.locationAccuracy)}m`
        : '';
    updateLocationUI(`${STATE.currentLat.toFixed(4)}, ${STATE.currentLng.toFixed(4)} ${accText}`);
}

function updateLocationUI(text) {
    if (DOM.locationText) DOM.locationText.textContent = text;
}

// ══════════════════════════════════════════════════════════
// NETWORK STATUS
// ══════════════════════════════════════════════════════════

function updateConnectionStatus() {
    STATE.isOnline = navigator.onLine;
    if (DOM.connDot) {
        DOM.connDot.className = `sg-status-dot${STATE.isOnline ? '' : ' offline'}`;
    }
    if (DOM.connText) {
        DOM.connText.textContent = STATE.isOnline ? 'Online' : 'Offline';
    }
}

// ══════════════════════════════════════════════════════════
// SOS TRIGGER — THE CORE
// ══════════════════════════════════════════════════════════

async function triggerSOS() {
    // Guard: only fire from idle state
    if (STATE.phase !== 'idle') return;

    // ── Phase: SENDING ──────────────────────────────────
    setState('sending');
    haptic([100, 50, 200]); // Strong tactile feedback

    const payload = {
        latitude: STATE.currentLat,
        longitude: STATE.currentLng,
        alert_type: 'sos',
        description: 'Emergency SOS triggered',
        location_accuracy: STATE.locationAccuracy,
    };

    if (!STATE.isOnline) {
        // OFFLINE: queue locally
        await queueAlertOffline(payload);
        setState('queued');
        showFeedback('Alert queued — will send when online', 'queued');
        startCooldown();
        return;
    }

    // ONLINE: send with retry
    try {
        const data = await sendAlertWithRetry(payload);

        if (data && data.success) {
            setState('sent');
            haptic([50, 30, 50, 30, 200]); // Success pattern

            const alert = data.data.alert;
            showFeedback('✓ Alert Sent Successfully', 'sent');
            showAlertDetail(alert);

            // Acquire wake lock to keep screen on
            acquireWakeLock();

            // Reset after 30s
            setTimeout(() => resetToIdle(), CONFIG.ALERT_RESET_DELAY);
        } else {
            throw new Error(data?.message || 'Server error');
        }
    } catch (err) {
        console.error('[SOS] Failed:', err);

        // Fallback: queue offline
        await queueAlertOffline(payload);
        setState('queued');
        showFeedback('Network issue — alert queued locally', 'queued');
    }

    startCooldown();
}

// ══════════════════════════════════════════════════════════
// API: SEND WITH RETRY (exponential backoff)
// ══════════════════════════════════════════════════════════

async function sendAlertWithRetry(payload, attempt = 1) {
    try {
        const controller = new AbortController();
        const timeoutId = setTimeout(() => controller.abort(), 8000);

        const resp = await fetch('/api/alert', {
            method: 'POST',
            headers: authHeaders(),
            body: JSON.stringify(payload),
            signal: controller.signal,
        });
        clearTimeout(timeoutId);

        if (!resp.ok && attempt < CONFIG.RETRY_MAX) {
            throw new Error(`HTTP ${resp.status}`);
        }

        return await resp.json();
    } catch (err) {
        if (attempt < CONFIG.RETRY_MAX) {
            const delay = CONFIG.RETRY_BASE_DELAY * Math.pow(2, attempt - 1);
            showFeedback(`Retrying... (${attempt}/${CONFIG.RETRY_MAX})`, 'sending');
            await sleep(delay);
            return sendAlertWithRetry(payload, attempt + 1);
        }
        throw err;
    }
}

// ══════════════════════════════════════════════════════════
// OFFLINE QUEUE (IndexedDB)
// ══════════════════════════════════════════════════════════

function openDB() {
    return new Promise((resolve, reject) => {
        const req = indexedDB.open('SafeGuardDB', 1);
        req.onupgradeneeded = (e) => {
            const db = e.target.result;
            if (!db.objectStoreNames.contains('alertQueue')) {
                db.createObjectStore('alertQueue', { keyPath: 'id', autoIncrement: true });
            }
        };
        req.onsuccess = () => resolve(req.result);
        req.onerror = () => reject(req.error);
    });
}

async function queueAlertOffline(payload) {
    try {
        const db = await openDB();
        const tx = db.transaction('alertQueue', 'readwrite');
        tx.objectStore('alertQueue').add({
            payload,
            token: getToken(),
            timestamp: Date.now(),
        });

        // Request background sync if available
        if ('serviceWorker' in navigator && 'SyncManager' in window) {
            const reg = await navigator.serviceWorker.ready;
            await reg.sync.register('send-queued-alerts');
        }

        console.log('[SOS] Alert queued offline');
    } catch (e) {
        console.error('[SOS] Failed to queue alert:', e);
    }
}

async function sendQueuedAlerts() {
    try {
        const db = await openDB();
        const tx = db.transaction('alertQueue', 'readonly');
        const store = tx.objectStore('alertQueue');
        const request = store.getAll();

        return new Promise((resolve) => {
            request.onsuccess = async () => {
                const alerts = request.result;
                if (!alerts.length) { resolve(0); return; }

                let sent = 0;
                for (const queued of alerts) {
                    try {
                        const resp = await fetch('/api/alert', {
                            method: 'POST',
                            headers: {
                                'Content-Type': 'application/json',
                                'Authorization': `Bearer ${queued.token}`,
                            },
                            body: JSON.stringify(queued.payload),
                        });
                        if (resp.ok) {
                            const delTx = db.transaction('alertQueue', 'readwrite');
                            delTx.objectStore('alertQueue').delete(queued.id);
                            sent++;
                        }
                    } catch (e) { /* retry next time */ }
                }
                if (sent > 0) {
                    showFeedback(`✓ ${sent} queued alert(s) sent`, 'sent');
                }
                resolve(sent);
            };
            request.onerror = () => resolve(0);
        });
    } catch (e) {
        console.error('[SOS] Failed to send queued alerts:', e);
    }
}

// ══════════════════════════════════════════════════════════
// STATE MACHINE
// ══════════════════════════════════════════════════════════

function setState(phase) {
    STATE.phase = phase;
    if (!DOM.btn) return;

    // Remove all state classes
    DOM.btn.classList.remove('sg-sent', 'sg-sending', 'sg-cooldown-active', 'sg-queued');

    switch (phase) {
        case 'idle':
            DOM.btn.innerHTML = 'SOS';
            DOM.btn.style.pointerEvents = '';
            showFeedback('Tap to send emergency alert', 'hint');
            break;

        case 'sending':
            DOM.btn.classList.add('sg-sending');
            DOM.btn.innerHTML = '<div class="sg-loading-spinner" style="width:40px;height:40px;border-width:3px"></div>';
            DOM.btn.style.pointerEvents = 'none';
            showFeedback('Sending alert...', 'sending');
            break;

        case 'sent':
            DOM.btn.classList.add('sg-sent');
            DOM.btn.innerHTML = '✓';
            DOM.btn.style.pointerEvents = 'none';
            break;

        case 'queued':
            DOM.btn.classList.add('sg-queued');
            DOM.btn.innerHTML = '⏳';
            DOM.btn.style.pointerEvents = 'none';
            break;

        case 'cooldown':
            DOM.btn.classList.add('sg-cooldown-active');
            DOM.btn.style.pointerEvents = 'none';
            break;
    }
}

function resetToIdle() {
    setState('idle');
    releaseWakeLock();
    clearAlertDetail();
}

// ══════════════════════════════════════════════════════════
// COOLDOWN (double-tap protection)
// ══════════════════════════════════════════════════════════

function startCooldown() {
    let remaining = CONFIG.COOLDOWN_SECONDS;

    const tick = () => {
        remaining--;
        if (remaining <= 0) {
            // Only reset to idle if we're not in 'sent' state
            if (STATE.phase !== 'sent') {
                resetToIdle();
            } else {
                // In 'sent' state, just re-enable button interaction
                DOM.btn.style.pointerEvents = '';
            }
            return;
        }
        STATE.cooldownTimer = setTimeout(tick, 1000);
    };

    STATE.cooldownTimer = setTimeout(tick, 1000);
}

// ══════════════════════════════════════════════════════════
// UI HELPERS
// ══════════════════════════════════════════════════════════

function showFeedback(text, type) {
    if (!DOM.hint) return;
    DOM.hint.textContent = text;
    DOM.hint.className = 'sg-sos-hint';
    if (type === 'sent') DOM.hint.classList.add('sg-sent-text');
    else if (type === 'queued') DOM.hint.classList.add('sg-queued-text');
    else if (type === 'sending') DOM.hint.classList.add('sg-error-text');
}

function showAlertDetail(alert) {
    if (!DOM.feedback) return;
    let detailEl = document.getElementById('alert-detail');
    if (!detailEl) {
        detailEl = document.createElement('p');
        detailEl.id = 'alert-detail';
        detailEl.className = 'sg-sos-alert-detail';
        DOM.feedback.appendChild(detailEl);
    }
    const severity = alert.severity || 'unknown';
    const score = alert.risk_score?.score ?? '--';
    detailEl.innerHTML = `${alert.alert_id} · <span class="sg-badge sg-badge-${severity}">${severity}</span> · Score: ${score}`;
}

function clearAlertDetail() {
    const el = document.getElementById('alert-detail');
    if (el) el.remove();
}

function formatTime(iso) {
    if (!iso) return '--';
    const d = new Date(iso);
    return d.toLocaleString('en-IN', { dateStyle: 'short', timeStyle: 'short' });
}

function formatTimeAgo(iso) {
    if (!iso) return '';
    const diff = (Date.now() - new Date(iso).getTime()) / 1000;
    if (diff < 60) return 'just now';
    if (diff < 3600) return `${Math.floor(diff/60)}m ago`;
    if (diff < 86400) return `${Math.floor(diff/3600)}h ago`;
    return `${Math.floor(diff/86400)}d ago`;
}

// ══════════════════════════════════════════════════════════
// TAB SWITCHING (SOS ↔ History)
// ══════════════════════════════════════════════════════════

function showTab(tab) {
    if (tab === 'sos') {
        DOM.panelSOS?.classList.remove('d-none');
        DOM.panelHistory?.classList.add('d-none');
        DOM.tabSOS?.classList.add('active');
        DOM.tabHistory?.classList.remove('active');
    } else {
        DOM.panelSOS?.classList.add('d-none');
        DOM.panelHistory?.classList.remove('d-none');
        DOM.tabSOS?.classList.remove('active');
        DOM.tabHistory?.classList.add('active');
        loadAlertHistory();
    }
}

// ══════════════════════════════════════════════════════════
// ALERT HISTORY
// ══════════════════════════════════════════════════════════

async function loadAlertHistory() {
    if (!DOM.historyList) return;

    DOM.historyLoading?.classList.remove('d-none');
    DOM.historyList?.classList.add('d-none');
    DOM.historyEmpty?.classList.add('d-none');

    try {
        const resp = await fetch('/api/alert/history?limit=20', { headers: authHeaders() });
        const data = await resp.json();

        DOM.historyLoading?.classList.add('d-none');

        if (!data.success || !data.data.alerts.length) {
            DOM.historyEmpty?.classList.remove('d-none');
            return;
        }

        const statusIcons = {
            triggered: 'bi-exclamation-triangle-fill',
            acknowledged: 'bi-eye-fill',
            responding: 'bi-broadcast',
            resolved: 'bi-check-circle-fill',
            false_alarm: 'bi-x-circle-fill',
        };

        DOM.historyList.innerHTML = data.data.alerts.map(a => `
            <div class="sg-alert-card">
                <div class="sg-alert-icon ${a.status}">
                    <i class="bi ${statusIcons[a.status] || 'bi-circle'}"></i>
                </div>
                <div class="sg-alert-info">
                    <div class="sg-alert-title">${a.alert_id}</div>
                    <div class="sg-alert-meta">
                        <span class="sg-badge sg-badge-${a.severity}">${a.severity}</span>
                        <span>${formatTimeAgo(a.triggered_at)}</span>
                        <span class="sg-badge sg-badge-${a.status}">${a.status.replace('_', ' ')}</span>
                    </div>
                </div>
                ${a.is_active ? `
                    <button class="sg-alert-dismiss-btn" onclick="resolveAlert('${a.alert_id}', true)">
                        Dismiss
                    </button>
                ` : ''}
            </div>
        `).join('');

        DOM.historyList.classList.remove('d-none');
    } catch (err) {
        DOM.historyLoading?.classList.add('d-none');
        DOM.historyEmpty?.classList.remove('d-none');
    }
}

async function resolveAlert(alertId, isFalseAlarm) {
    try {
        await fetch(`/api/alert/${alertId}/resolve`, {
            method: 'PATCH',
            headers: authHeaders(),
            body: JSON.stringify({ false_alarm: isFalseAlarm }),
        });
        loadAlertHistory();
    } catch (err) {
        console.error('[SOS] Failed to resolve:', err);
    }
}

// ══════════════════════════════════════════════════════════
// HAPTIC FEEDBACK (Vibration API)
// ══════════════════════════════════════════════════════════

function haptic(pattern) {
    try {
        if (navigator.vibrate) navigator.vibrate(pattern);
    } catch (e) { /* Silently ignore */ }
}

// ══════════════════════════════════════════════════════════
// WAKE LOCK (keep screen on during active alert)
// ══════════════════════════════════════════════════════════

async function acquireWakeLock() {
    try {
        if ('wakeLock' in navigator) {
            STATE.wakeLock = await navigator.wakeLock.request('screen');
            console.log('[SOS] Wake lock acquired');
        }
    } catch (e) { /* Not supported or permission denied */ }
}

function releaseWakeLock() {
    if (STATE.wakeLock) {
        STATE.wakeLock.release();
        STATE.wakeLock = null;
    }
}

// ══════════════════════════════════════════════════════════
// PWA INSTALL PROMPT
// ══════════════════════════════════════════════════════════

let deferredInstallPrompt = null;

window.addEventListener('beforeinstallprompt', (e) => {
    e.preventDefault();
    deferredInstallPrompt = e;
    // Show install banner after 3 seconds (non-intrusive)
    setTimeout(() => {
        if (DOM.installBanner && !localStorage.getItem('pwa-install-dismissed')) {
            DOM.installBanner.classList.remove('d-none');
        }
    }, 3000);
});

function installPWA() {
    if (!deferredInstallPrompt) return;
    deferredInstallPrompt.prompt();
    deferredInstallPrompt.userChoice.then((result) => {
        console.log('[PWA] Install:', result.outcome);
        DOM.installBanner?.classList.add('d-none');
        deferredInstallPrompt = null;
    });
}

function dismissInstall() {
    DOM.installBanner?.classList.add('d-none');
    localStorage.setItem('pwa-install-dismissed', '1');
}

// ══════════════════════════════════════════════════════════
// UTILITY
// ══════════════════════════════════════════════════════════

function sleep(ms) { return new Promise(r => setTimeout(r, ms)); }

// ══════════════════════════════════════════════════════════
// INITIALIZATION
// ══════════════════════════════════════════════════════════

document.addEventListener('DOMContentLoaded', () => {
    cacheDOMRefs();

    // SOS button — instant trigger, no confirmation
    if (DOM.btn) {
        DOM.btn.addEventListener('click', triggerSOS);
        DOM.btn.addEventListener('touchend', (e) => {
            e.preventDefault(); // Prevent ghost click
            triggerSOS();
        });
    }

    // Start GPS tracking immediately
    startGeoTracking();

    // Connection monitoring
    updateConnectionStatus();
    window.addEventListener('online', () => {
        updateConnectionStatus();
        // Send any queued alerts
        sendQueuedAlerts();
    });
    window.addEventListener('offline', updateConnectionStatus);

    // Auto-trigger SOS if launched via PWA shortcut (?sos=1)
    const params = new URLSearchParams(window.location.search);
    if (params.get('sos') === '1') {
        // Small delay to let geo initialize
        setTimeout(triggerSOS, 500);
        // Clean URL
        history.replaceState({}, '', '/dashboard');
    }

    console.log('[SOS] Engine initialized');
});
