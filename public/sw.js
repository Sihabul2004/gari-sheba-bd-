const CACHE_NAME = "mech-shell-v7";
const SHELL_ASSETS = [
  "/",
  "/app.js?v=7",
  "/styles.css?v=7",
  "/i18n.js?v=7",
  "/ui-components.js?v=7",
  "/hero-bay.webp",
  "/logo.jpg",
  "/manifest.json"
];
const SHELL_PATHS = new Set(["/", "/app.js", "/styles.css", "/i18n.js", "/ui-components.js", "/hero-bay.webp", "/logo.jpg", "/manifest.json"]);

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(SHELL_ASSETS).catch(() => {}))
  );
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    )
  );
  self.clients.claim();
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.pathname.startsWith("/api/") || url.pathname.startsWith("/uploads/")) return;

  event.respondWith(
    fetch(req)
      .then((res) => {
        if (res && res.status === 200 && SHELL_PATHS.has(url.pathname)) {
          const clone = res.clone();
          caches.open(CACHE_NAME).then((cache) => cache.put(req, clone)).catch(() => {});
        }
        return res;
      })
      .catch(() => caches.match(req))
  );
});
