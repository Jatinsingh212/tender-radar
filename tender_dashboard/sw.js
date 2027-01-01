/* Tender Radar PWA Service Worker */
const CACHE_NAME = 'tender-radar-v21';  // v21: the alerts have a list of their own in the app, and a tap opens the tender there
// page 7b6aec5961e2  (raise the number here and PAGE_VERSION in dashboard.html with every page change: installed apps go by it)
const STATIC_ASSETS = [
  '/',
  '/manifest.json',
  '/icons/icon-192.png',
  '/icons/icon-512.png',
  '/icons/apple-touch-icon.png',
  '/icons/favicon.png'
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

// The offline copy of /api/data is kept under its URL alone: requests that carry If-None-Match share it.
const dataKey = (req) => new Request(req.url, { method: 'GET' });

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
        .then(async (response) => {
          if (response.status === 200) {
            // stored with the time it was fetched, so the page can say how old an offline copy is (FE-3)
            const body = await response.clone().blob();
            const headers = new Headers(response.headers);
            headers.set('X-Cached-At', String(Date.now() / 1000));
            caches.open(CACHE_NAME).then((cache) => cache.put(dataKey(req), new Response(body, { status: 200, headers })));
          } else if (response.status === 401) {
            // signed out, or the session ended or was revoked: forget the offline copy (FE-4)
            caches.open(CACHE_NAME).then((cache) => cache.delete(dataKey(req)));
          } else if (response.status >= 500) {
            const cached = await caches.match(dataKey(req));  // the server failed: the last copy, marked as such
            if (cached) return cached;
          }
          return response;
        })
        .catch(() => caches.match(dataKey(req)))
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
    data: { url: data.url || '/', link: data.link || '' }
  };
  // a later alert about the same tender takes the place of the earlier one, with a sound of its own
  if (data.tag) { options.tag = data.tag; options.renotify = true; }
  if (data.link) options.actions = [{ action: 'link', title: 'Open tender' }];
  event.waitUntil(self.registration.showNotification(data.title, options));
});

// Notification click: the tender in the app; the alert's "Open tender" button goes straight to the official notice
self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  const data = event.notification.data || {};
  const inApp = () => openApp(data.url);
  if (event.action === 'link' && /^https?:\/\//i.test(data.link || '')) {
    event.waitUntil(clients.openWindow(data.link).catch(inApp));
    return;
  }
  event.waitUntil(inApp());
});

function openApp(url) {
  // the alert's place in the app (/#opp=<id> or /#inbox, FE-17), made absolute on this site only
  let targetUrl = new URL('/', self.location.origin).href;
  try {
    const u = new URL(url || '/', self.location.origin);
    if (u.origin === self.location.origin) targetUrl = u.href;
  } catch (e) {}
  return (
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
}
