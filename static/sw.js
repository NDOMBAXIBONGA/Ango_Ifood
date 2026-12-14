/* Service Worker PWA Ango_Ifood (100% Web, sem APK/IPA) */
const CACHE_NAME = 'ango-ifood-web-v28';
const STATIC_ASSETS = [
  '/static/css/tokens.css',
  '/static/css/base.css',
  '/static/css/components.css',
  '/static/css/pwa_tokens.css',
  '/static/css/pwa_components.css',
  '/static/css/pwa_profile.css',
  '/static/css/auth.css',
  '/static/js/core/ui.js',
  '/static/js/core/api.js',
  '/static/js/core/auth.js',
  '/static/js/core/compliance.js',
  '/static/js/core/bootstrap.js',
  '/static/js/core/pwa_install.js',
  '/static/icons/icon.svg',
  '/static/icons/icon-192.png',
  '/static/icons/icon-512.png',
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

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  // Nunca fazer cache de chamadas API, Painel Admin ou WebSockets
  if (
    url.pathname.startsWith('/api/')
    || url.pathname.startsWith('/ws/')
    || url.pathname.startsWith('/painel-admin/')
  ) {
    return;
  }
  // Network-first para ficheiros estáticos (garante JS/CSS sempre atualizado após deploy com fallback offline)
  if (url.pathname.startsWith('/static/')) {
    event.respondWith(
      fetch(req)
        .then((res) => {
          if (res && res.status === 200) {
            const copy = res.clone();
            caches.open(CACHE_NAME).then((c) => c.put(req, copy)).catch(() => null);
          }
          return res;
        })
        .catch(() => caches.match(req))
    );
    return;
  }
  // Network-first para HTML dinâmico
  event.respondWith(fetch(req).catch(() => caches.match(req)));
});
