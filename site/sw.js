// 讓 Android Chrome 允許「安裝應用程式」用的最小 service worker：不做快取，永遠拿最新的新聞清單
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));
self.addEventListener('fetch', e => {
  if (new URL(e.request.url).origin === location.origin) e.respondWith(fetch(e.request));
});
