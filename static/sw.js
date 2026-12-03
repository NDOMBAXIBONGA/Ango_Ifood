/* Service Worker PWA Ango_Ifood (100% Web, sem APK/IPA) */
const CACHE_NAME = 'ango-ifood-web-v3';
const STATIC_ASSETS = [
  '/static/css/tokens.css',
  '/static/css/base.css',
  '/static/css/components.css',
  '/static/css/auth.css',
  '/static/js/core/ui.js',
  '/static/js/core/api.js',
  '/static/js/core/auth.js',
  '/static/js/core/bootstrap.js',
  '/static/icons/icon.svg'
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(STATIC_ASSETS)).catch(() => null)
  );
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    )
  );
  self.clients.claim();
});

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  // Nunca fazer cache de chamadas API ou WebSockets
  if (url.pathname.startsWith('/api/') || url.pathname.startsWith('/ws/') || url.pathname.startsWith('/admin/')) {
    return;
  }
  if (url.pathname.startsWith('/static/')) {
    event.respondWith(
      caches.match(req).then((cached) => {
        const net = fetch(req).then((res) => {
          if (res && res.status === 200) {
            const copy = res.clone();
            caches.open(CACHE_NAME).then((c) => c.put(req, copy)).catch(() => null);
          }
          return res;
        }).catch(() => cached);
        return cached || net;
      })
    );
    return;
  }
  // Network-first para HTML dinâmico
  event.respondWith(fetch(req).catch(() => caches.match(req)));
});
