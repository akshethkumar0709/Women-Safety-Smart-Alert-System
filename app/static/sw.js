/*
 * SafeGuard Service Worker
 * ────────────────────────────────────────────────────────────
 * Cache-first for static assets, network-first for API.
 * Provides offline SOS capability via IndexedDB sync.
 */

const CACHE_NAME = 'safeguard-v1';
const STATIC_ASSETS = [
    '/dashboard',
    '/static/css/app.css',
    '/static/js/sos.js',
    '/static/icons/icon-192x192.png',
    '/static/icons/icon-512x512.png',
    '/offline',
];

// ── Install: pre-cache critical assets ──────────────────────

self.addEventListener('install', (event) => {
    event.waitUntil(
        caches.open(CACHE_NAME).then((cache) => {
            console.log('[SW] Pre-caching static assets');
            return cache.addAll(STATIC_ASSETS);
        })
    );
    self.skipWaiting();
});

// ── Activate: clean old caches ──────────────────────────────

self.addEventListener('activate', (event) => {
    event.waitUntil(
        caches.keys().then((names) =>
            Promise.all(
                names
                    .filter((n) => n !== CACHE_NAME)
                    .map((n) => caches.delete(n))
            )
        )
    );
    self.clients.claim();
});

// ── Fetch: strategy per request type ────────────────────────

self.addEventListener('fetch', (event) => {
    const url = new URL(event.request.url);

    // API calls → network-first, no cache
    if (url.pathname.startsWith('/api/')) {
        event.respondWith(
            fetch(event.request).catch(() => {
                // If it's an alert POST and we're offline, let the page handle it
                return new Response(
                    JSON.stringify({ success: false, offline: true, message: 'You are offline. Alert queued locally.' }),
                    { status: 503, headers: { 'Content-Type': 'application/json' } }
                );
            })
        );
        return;
    }

    // Static assets → cache-first
    event.respondWith(
        caches.match(event.request).then((cached) => {
            if (cached) return cached;
            return fetch(event.request)
                .then((response) => {
                    // Cache successful GET responses
                    if (response.ok && event.request.method === 'GET') {
                        const clone = response.clone();
                        caches.open(CACHE_NAME).then((cache) => cache.put(event.request, clone));
                    }
                    return response;
                })
                .catch(() => {
                    // Offline fallback for navigation requests
                    if (event.request.mode === 'navigate') {
                        return caches.match('/offline');
                    }
                    return new Response('Offline', { status: 503 });
                });
        })
    );
});

// ── Background Sync: send queued alerts ─────────────────────

self.addEventListener('sync', (event) => {
    if (event.tag === 'send-queued-alerts') {
        event.waitUntil(sendQueuedAlerts());
    }
});

async function sendQueuedAlerts() {
    // Open IndexedDB and read queued alerts
    try {
        const db = await openDB();
        const tx = db.transaction('alertQueue', 'readonly');
        const store = tx.objectStore('alertQueue');
        const request = store.getAll();

        return new Promise((resolve, reject) => {
            request.onsuccess = async () => {
                const alerts = request.result;
                if (!alerts.length) { resolve(); return; }

                for (const alert of alerts) {
                    try {
                        const resp = await fetch('/api/alert', {
                            method: 'POST',
                            headers: {
                                'Content-Type': 'application/json',
                                'Authorization': `Bearer ${alert.token}`,
                            },
                            body: JSON.stringify(alert.payload),
                        });
                        if (resp.ok) {
                            // Remove from queue
                            const delTx = db.transaction('alertQueue', 'readwrite');
                            delTx.objectStore('alertQueue').delete(alert.id);
                        }
                    } catch (e) {
                        console.warn('[SW] Failed to send queued alert:', e);
                    }
                }
                resolve();
            };
            request.onerror = reject;
        });
    } catch (e) {
        console.warn('[SW] Background sync failed:', e);
    }
}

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
