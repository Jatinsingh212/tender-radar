/* Tender Radar PWA Service Worker */
const CACHE_NAME = 'tender-radar-v8';  // v8: offline copy dropped on 401 (FE-4)
const STATIC_ASSETS = [
  '/',
  '/manifest.json',
  '/icons/icon-192.png',
  '/icons/icon-512.png',
  '/icons/apple-touch-icon.png',
  '/icons/favicon.png',
  '/nic_2025_banner.png'
];

// Install: pre-cache static application shell
self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => {
      return cache.addAll(STATIC_ASSETS);
    }).then(() => self.skipWaiting())
  );
});

// Activate: clean up older cache versions
self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) => {
      return Promise.all(
        keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k))
      );
    }).then(() => self.clients.claim())
  );
});

// Fetch: Network-first with Cache fallback for API and HTML
self.addEventListener('fetch', (event) => {
  const req = event.request;
  const url = new URL(req.url);

  // Only handle GET requests
  if (req.method !== 'GET') return;

  // Handle /api/data with network-first and cache fallback for offline mobile use
  if (url.pathname === '/api/data') {
    event.respondWith(
      fetch(req)
        .then((response) => {
          if (response.status === 200) {
            const clone = response.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(req, clone));
          } else if (response.status === 401) {
            // signed out, or the session ended or was revoked: forget the offline copy (FE-4)
            caches.open(CACHE_NAME).then((cache) => cache.delete(req));
          }
          return response;
        })
        .catch(() => caches.match(req))
    );
    return;
  }

  // Other API calls (progress polling, exports, health) and cross-origin requests: straight to the network, never cached
  if (url.pathname.startsWith('/api/') || url.origin !== self.location.origin) return;

  // Handle Static Assets / HTML Navigation
  event.respondWith(
    fetch(req)
      .then((response) => {
        if (response.status === 200) {
          const clone = response.clone();
          caches.open(CACHE_NAME).then((cache) => cache.put(req, clone));
        }
        return response;
      })
      .catch(() => {
        return caches.match(req).then((cached) => {
          if (cached) return cached;
          if (req.mode === 'navigate') {
            return caches.match('/');
          }
          return new Response('Offline: Content currently unavailable', {
            status: 503,
            statusText: 'Service Unavailable',
            headers: new Headers({ 'Content-Type': 'text/plain' })
          });
        });
      })
  );
});

// Push notification support
self.addEventListener('push', (event) => {
  let data = { title: 'Tender Radar', body: 'New government tender update available.' };
  try {
    if (event.data) data = event.data.json();
  } catch (e) {
    if (event.data) data.body = event.data.text();
  }
  const options = {
    body: data.body,
    icon: '/icons/icon-192.png',
    badge: '/icons/favicon.png',
    vibrate: [100, 50, 100],
    data: { url: data.url || '/' }
  };
  event.waitUntil(self.registration.showNotification(data.title, options));
});

// Notification click: focus window or open URL
self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  // the alert's link (/#opp=<id> or /#inbox, FE-17), made absolute on this site only
  let targetUrl = new URL('/', self.location.origin).href;
  try {
    const u = new URL((event.notification.data && event.notification.data.url) || '/', self.location.origin);
    if (u.origin === self.location.origin) targetUrl = u.href;
  } catch (e) {}
  event.waitUntil(
    clients.matchAll({ type: 'window', includeUncontrolled: true }).then((clientList) => {
      // reuse an open app window: show it and move it to the alert's link (the page opens the tender)
      for (const client of clientList) {
        if (new URL(client.url).origin === self.location.origin && 'focus' in client) {
          return client.focus().then((c) => (c && 'navigate' in c ? c.navigate(targetUrl) : c)).catch(() => client);
        }
      }
      if (clients.openWindow) {
        return clients.openWindow(targetUrl);
      }
    })
  );
});
