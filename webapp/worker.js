/* Web Worker (módulo): ejecuta el paquete Python pogo_coach con Pyodide.
 * Protocolo: el hilo principal envía {id, fn, args}; el worker responde {id, ok, result|error}.
 * Mensajes de progreso: {progress: "texto"}.
 */
const PYODIDE_VERSION = "314.0.8";
const PYODIDE_URL = `https://cdn.jsdelivr.net/pyodide/v${PYODIDE_VERSION}/full/`;
const CACHE_DIR = "/persist/pogo-cache";

let pyodide = null;
let api = null;          // módulo Python pogo_coach.browser
let ready = null;        // promesa de inicialización

function progress(text) { self.postMessage({ progress: text }); }

function syncfs(populate) {
  return new Promise((resolve, reject) =>
    pyodide.FS.syncfs(populate, err => (err ? reject(err) : resolve())));
}

async function loadPython() {
  progress("Descargando Python (solo la primera vez)…");
  // Worker de tipo módulo: importScripts() de pyodide.js v314 falla en Chromium (comprobado), el .mjs funciona
  const { loadPyodide } = await import(PYODIDE_URL + "pyodide.mjs");
  const py = await loadPyodide({ indexURL: PYODIDE_URL });

  progress("Cargando el coach…");
  const resp = await fetch(new URL("pogo_coach.zip", self.location).href, { cache: "no-cache" });
  if (!resp.ok) throw new Error("No se pudo cargar pogo_coach.zip (" + resp.status + ")");
  py.unpackArchive(await resp.arrayBuffer(), "zip", { extractDir: "/home/pyodide/app" });

  // Caché persistente de datos de PvPoke en IndexedDB
  py.FS.mkdirTree("/persist");
  py.FS.mount(py.FS.filesystems.IDBFS, {}, "/persist");
  pyodide = py;
  await syncfs(true);

  py.runPython(`
import os, sys
os.environ["POGO_CACHE_DIR"] = "${CACHE_DIR}"
sys.path.insert(0, "/home/pyodide/app")
import pogo_coach.browser as api
`);
  api = py.globals.get("api");
}

async function boot() {
  if (!api) await loadPython();          // si falla aquí, el reintento empieza de cero
  progress("Cargando datos de PvPoke…");
  const init = JSON.parse(api.init());   // si falla (p. ej. sin red), se reintenta solo esto
  await syncfs(false);
  if (!init.ok) throw new Error(init.error);
  return init.result;
}

async function call(fn, args) {
  if (!ready) ready = boot();
  const info = await ready;
  if (fn === "init") return { ok: true, result: info };
  const f = api[fn];
  if (!f) return { ok: false, error: "Función desconocida: " + fn };
  const out = JSON.parse(f(...(args || [])));
  await syncfs(false);   // persistir lo que se haya descargado
  return out;
}

// Las llamadas se atienden de a una: Python no es reentrante y así no se solapan las sincronizaciones de IndexedDB.
let queue = Promise.resolve();
self.onmessage = (ev) => { queue = queue.then(() => handle(ev)); };

async function handle(ev) {
  const { id, fn, args } = ev.data;
  try {
    const out = await call(fn, args);
    self.postMessage({ id, ...out });
  } catch (err) {
    ready = null;  // permitir reintentar la inicialización
    self.postMessage({ id, ok: false, error: String(err && err.message ? err.message : err) });
  }
}
