const CACHE_NAME = "buddy-shell-v4";
const OFFLINE_URL = "/static/offline.html";

const APP_SHELL_ASSETS = [
  "/",
  "/manifest.json?v=6",
  "/favicon.ico",
  "/static/offline.html",
  "/static/css/styles.css?v=6",
  "/static/js/markdown.js?v=4",
  "/static/js/api.js?v=6",
  "/static/js/app.js?v=6",
  "/static/icons/icon-32.png?v=5",
  "/static/icons/icon-192.png?v=5",
  "/static/icons/icon-512.png?v=5",
  "/static/icons/icon-maskable-512.png?v=5",
  "/static/icons/apple-touch-icon.png?v=5",
  "/static/images/profile.jpg",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(CACHE_NAME)
      .then((cache) => cache.addAll(APP_SHELL_ASSETS))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys
            .filter((key) => key.startsWith("buddy-shell-") && key !== CACHE_NAME)
            .map((key) => caches.delete(key))
        )
      )
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const { request } = event;
  if (request.method !== "GET") return;

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  // Never intercept or cache authenticated API calls or SSE streams.
  if (url.pathname.startsWith("/api/")) return;

  // Navigation requests: network first, fallback to cached shell or offline page.
  if (request.mode === "navigate") {
    event.respondWith(
      fetch(request)
        .then((response) => {
          if (response.ok) {
            const copy = response.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put("/", copy));
          }
          return response;
        })
        .catch(async () => {
          const cachedShell = await caches.match("/");
          if (cachedShell) return cachedShell;
          return caches.match(OFFLINE_URL);
        })
    );
    return;
  }

  // Static app shell assets: stale-while-revalidate.
  event.respondWith(
    caches.open(CACHE_NAME).then(async (cache) => {
      const cached = await cache.match(request);
      const networkPromise = fetch(request)
        .then((response) => {
          if (response && response.ok) {
            cache.put(request, response.clone());
          }
          return response;
        })
        .catch(() => null);

      return cached || networkPromise || new Response("", { status: 504, statusText: "Offline" });
    })
  );
});
