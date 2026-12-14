/* Service Worker PWA Ango_Ifood (100% Web, Stale-While-Revalidate para estáticos) */
const CACHE_NAME = 'ango-ifood-web-v29';
const STATIC_ASSETS = [
  '/static/css/tokens.css',
  '/static/css/base.css',
  '/static/css/components.css',
  '/static/css/pwa_tokens.css',
  '/static/css/pwa_components.css',
  '/static/css/pwa_profile.css',
  '/static/css/customer.css',
  '/static/css/partner.css',
  '/static/css/courier.css',
  '/static/css/ops.css',
  '/static/css/custom_admin.css',
  '/static/css/auth.css',
  '/static/js/core/ui.js',
  '/static/js/core/api.js',
  '/static/js/core/auth.js',
  '/static/js/core/compliance.js',
  '/static/js/core/bootstrap.js',
  '/static/js/core/ws.js',
  '/static/js/core/map.js',
  '/static/js/core/audio.js',
  '/static/js/core/pwa_install.js',
  '/static/icons/icon.svg',
  '/static/icons/icon-192.png',
  '/static/icons/icon-512.png',
  '/static/icons/icon-maskable-192.png',
  '/static/icons/icon-maskable-512.png',
  '/static/icons/apple-touch-icon.png'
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

function staleWhileRevalidate(req, event) {
  return caches.open(CACHE_NAME).then((cache) =>
    cache.match(req, { ignoreSearch: true }).then((cached) => {
      const fetchPromise = fetch(req)
        .then((res) => {
          if (res && res.status === 200) {
            cache.put(req, res.clone()).catch(() => null);
          }
          return res;
        })
        .catch(() => null);

      if (cached) {
        if (event && typeof event.waitUntil === 'function') {
          event.waitUntil(fetchPromise);
        }
        return cached;
      }
      return fetchPromise.then((res) => res || caches.match(req, { ignoreSearch: true }));
    })
  );
}

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);

  // Nunca fazer cache de chamadas API, Painel Admin, WebSockets, manifest ou sw.js
  if (
    url.pathname.startsWith('/api/')
    || url.pathname.startsWith('/ws/')
    || url.pathname.startsWith('/painel-admin/')
    || url.pathname === '/manifest.json'
    || url.pathname === '/sw.js'
  ) {
    return;
  }

  // Stale-While-Revalidate para ficheiros estáticos locais e CDN de fontes/Leaflet
  const isStaticAsset = url.origin === self.location.origin && url.pathname.startsWith('/static/');
  const isTrustedCdn = (
    url.hostname === 'fonts.googleapis.com'
    || url.hostname === 'fonts.gstatic.com'
    || (url.hostname === 'unpkg.com' && url.pathname.includes('leaflet'))
  );
  if (isStaticAsset || isTrustedCdn) {
    event.respondWith(staleWhileRevalidate(req, event));
    return;
  }

  // Network-first para HTML com fallback offline do cache se existir
  event.respondWith(
    fetch(req)
      .then((res) => {
        if (res && res.status === 200 && url.origin === self.location.origin) {
          const ct = res.headers.get('Content-Type') || '';
          if (ct.includes('text/html')) {
            const copy = res.clone();
            caches.open(CACHE_NAME).then((c) => c.put(req, copy)).catch(() => null);
          }
        }
        return res;
      })
      .catch(() => caches.match(req))
  );
});
