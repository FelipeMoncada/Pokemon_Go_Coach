/* Service worker: la app funciona sin conexión una vez cargada.
 * - Archivos de la app: precacheados, versión fijada en el build (__BUILD__).
 * - Pyodide (CDN, URLs con versión fija): caché permanente al primer uso.
 * - Datos de PvPoke y Gemini: NO pasan por aquí (los datos se guardan en IndexedDB desde Python).
 */
const BUILD = "__BUILD__";
const APP_CACHE = "pogo-app-" + BUILD;
const CDN_CACHE = "pogo-pyodide-v1";
const APP_FILES = ["./", "index.html", "app.js", "assistant.js", "worker.js", "styles.css", "manifest.webmanifest",
                   "pogo_coach.zip", "icons/icon-192.png", "icons/icon-512.png", "icons/icon-maskable-512.png"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(APP_CACHE).then((c) => c.addAll(APP_FILES)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((keys) => Promise.all(
    keys.filter((k) => k.startsWith("pogo-app-") && k !== APP_CACHE).map((k) => caches.delete(k))
  )).then(() => self.clients.claim()));
});

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET") return;
  if (url.hostname === "cdn.jsdelivr.net" && url.pathname.startsWith("/pyodide/")) {
    e.respondWith(caches.open(CDN_CACHE).then(async (c) => {
      const hit = await c.match(e.request);
      if (hit) return hit;
      const resp = await fetch(e.request);
      if (resp.ok) c.put(e.request, resp.clone());
      return resp;
    }));
    return;
  }
  if (url.origin === self.location.origin) {
    // Primero red (para recibir versiones nuevas), con respaldo en caché si no hay conexión
    e.respondWith(fetch(e.request).then((resp) => {
      if (resp.ok) caches.open(APP_CACHE).then((c) => c.put(e.request, resp.clone()));
      return resp;
    }).catch(() => caches.match(e.request, { ignoreSearch: true })));
  }
});
