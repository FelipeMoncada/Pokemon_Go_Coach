"use strict";
/* Hilo principal: interfaz de chat, ajustes y comunicación con el worker de Python. */

const DEFAULT_MODEL = "gemini-flash-latest";
const LS = { key: "pogo.geminiKey", model: "pogo.geminiModel", models: "pogo.modelList" };

const $ = (id) => document.getElementById(id);
const log = $("log"), input = $("input"), sendBtn = $("send"), statusEl = $("status");

// ---------- worker RPC ----------
const worker = new Worker("worker.js", { type: "module" });
let nextId = 1;
const pending = new Map();
let pythonReady = false;
let busy = false;

worker.onmessage = (ev) => {
  const m = ev.data;
  if (m.progress) { setStatus(m.progress); return; }
  const p = pending.get(m.id);
  if (!p) return;
  pending.delete(m.id);
  m.ok ? p.resolve(m.result) : p.reject(new Error(m.error || "Error desconocido"));
};
worker.onerror = (e) => setStatus("Error en el motor: " + (e.message || e), true);

function rpc(fn, ...args) {
  return new Promise((resolve, reject) => {
    const id = nextId++;
    pending.set(id, { resolve, reject });
    worker.postMessage({ id, fn, args });
  });
}

// ---------- ajustes ----------
const getKey = () => localStorage.getItem(LS.key) || "";
const getModel = () => localStorage.getItem(LS.model) || DEFAULT_MODEL;
const hasAI = () => getKey().length > 0;

function setStatus(text, warn = false) {
  statusEl.textContent = text;
  statusEl.classList.toggle("warn", warn);
}

function readyStatus(info) {
  const mode = hasAI() ? "IA: " + getModel() : "Sin IA (comandos)";
  setStatus(`${mode} · datos ${info && info.gamemaster ? info.gamemaster.slice(0, 10) : "?"}`, !hasAI());
}
let lastInfo = null;

// ---------- markdown mínimo y seguro (se escapa todo el HTML primero) ----------
function esc(s) {
  return s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function inline(s) {
  return s
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[^*\w])\*([^*\n]+)\*(?!\w)/g, "$1<em>$2</em>")
    .replace(/(^|[^_\w])_([^_\n]+)_(?!\w)/g, "$1<em>$2</em>");
}
function renderMarkdown(src) {
  const lines = esc(src.replace(/\r/g, "")).split("\n");
  const out = [];
  let i = 0;
  const isTableRow = (l) => /^\s*\|.*\|\s*$/.test(l);
  const cells = (l) => l.trim().replace(/^\||\|$/g, "").split("|").map((c) => inline(c.trim()));
  while (i < lines.length) {
    const l = lines[i];
    if (/^```/.test(l)) {
      const buf = [];
      i++;
      while (i < lines.length && !/^```/.test(lines[i])) buf.push(lines[i++]);
      i++;
      out.push(`<pre><code>${buf.join("\n")}</code></pre>`);
    } else if (isTableRow(l) && i + 1 < lines.length && /^\s*\|?[\s:-]+\|[\s|:-]*$/.test(lines[i + 1])) {
      const head = cells(l);
      i += 2;
      const rows = [];
      while (i < lines.length && isTableRow(lines[i])) rows.push(cells(lines[i++]));
      out.push("<table><thead><tr>" + head.map((c) => `<th>${c}</th>`).join("") + "</tr></thead><tbody>" +
        rows.map((r) => "<tr>" + r.map((c) => `<td>${c}</td>`).join("") + "</tr>").join("") + "</tbody></table>");
    } else if (/^#{1,6}\s/.test(l)) {
      out.push(`<h4>${inline(l.replace(/^#{1,6}\s+/, ""))}</h4>`);
      i++;
    } else if (/^\s*[-*•]\s+/.test(l)) {
      const items = [];
      while (i < lines.length && /^\s*[-*•]\s+/.test(lines[i])) items.push(inline(lines[i++].replace(/^\s*[-*•]\s+/, "")));
      out.push("<ul>" + items.map((x) => `<li>${x}</li>`).join("") + "</ul>");
    } else if (/^\s*\d+[.)]\s+/.test(l)) {
      const items = [];
      while (i < lines.length && /^\s*\d+[.)]\s+/.test(lines[i])) items.push(inline(lines[i++].replace(/^\s*\d+[.)]\s+/, "")));
      out.push("<ol>" + items.map((x) => `<li>${x}</li>`).join("") + "</ol>");
    } else if (l.trim() === "") {
      i++;
    } else {
      const buf = [];
      while (i < lines.length && lines[i].trim() !== "" && !/^(```|#{1,6}\s|\s*[-*•]\s+|\s*\d+[.)]\s+)/.test(lines[i]) &&
             !isTableRow(lines[i])) buf.push(inline(lines[i++]));
      out.push(`<p>${buf.join("<br>")}</p>`);
    }
  }
  return out.join("");
}

// ---------- mensajes ----------
function addMsg(kind, content, meta) {
  const d = document.createElement("div");
  d.className = "msg " + kind;
  if (kind === "ai") d.innerHTML = renderMarkdown(content);
  else d.textContent = content;
  if (meta) {
    const m = document.createElement("div");
    m.className = "meta";
    m.textContent = meta;
    d.appendChild(m);
  }
  log.appendChild(d);
  log.scrollTop = log.scrollHeight;
  return d;
}
function addTyping() {
  const d = document.createElement("div");
  d.className = "msg";
  d.innerHTML = '<span class="typing" aria-label="Pensando"><span></span><span></span><span></span></span>';
  log.appendChild(d);
  log.scrollTop = log.scrollHeight;
  return d;
}

// ---------- envío ----------
function updateSendState() { sendBtn.disabled = busy || !pythonReady || input.value.trim() === ""; }

async function send(text) {
  text = text.trim();
  if (!text || busy || !pythonReady) return;
  busy = true;
  updateSendState();
  addMsg("me", text);
  const typing = addTyping();
  try {
    if (text.startsWith("/") || !hasAI()) {
      const r = await rpc("command", text.startsWith("/") ? text : "/ayuda");
      typing.remove();
      if (!text.startsWith("/")) addMsg("note", "Sin clave de Gemini solo hay modo de comandos. Añádela en Ajustes (⚙).");
      addMsg("cmd", r.reply, `${r.seconds} s`);
    } else {
      const r = await rpc("chat", text, getKey(), getModel());
      typing.remove();
      const tools = (r.toolCalls || []).map((c) => c.name + (c.error ? " (error)" : "")).join(", ");
      addMsg("ai", r.reply || "(respuesta vacía)", `${r.seconds} s` + (tools ? ` · herramientas: ${tools}` : ""));
    }
  } catch (err) {
    typing.remove();
    addMsg("error", humanError(err.message));
  } finally {
    busy = false;
    updateSendState();
  }
}

function humanError(msg) {
  if (/429|RESOURCE_EXHAUSTED|quota/i.test(msg)) return "Gemini: límite de peticiones alcanzado (plan gratuito). Espera un minuto o cambia de modelo.\n\n" + msg;
  if (/API key not valid|API_KEY_INVALID|403|401/i.test(msg)) return "Gemini rechazó la clave. Revísala en Ajustes.\n\n" + msg;
  if (/404|not found/i.test(msg) && /models\//i.test(msg)) return "El modelo no existe para tu clave. Pulsa «Cargar» en Ajustes y elige otro.\n\n" + msg;
  if (/red|network|sin respuesta/i.test(msg)) return "Sin conexión. Los comandos funcionan sin red si los datos ya están guardados.\n\n" + msg;
  return msg;
}

$("form").addEventListener("submit", (e) => {
  e.preventDefault();
  const t = input.value;
  input.value = "";
  autosize();
  send(t);
});
input.addEventListener("input", () => { autosize(); updateSendState(); });
input.addEventListener("keydown", (e) => {
  // En el móvil Enter inserta salto de línea; en teclado físico Enter envía (Shift+Enter = salto)
  if (e.key === "Enter" && !e.shiftKey && !matchMedia("(pointer: coarse)").matches) {
    e.preventDefault();
    $("form").requestSubmit();
  }
});
function autosize() { input.style.height = "auto"; input.style.height = Math.min(input.scrollHeight, 140) + "px"; }

// ---------- accesos rápidos ----------
const CHIPS_AI = [
  ["Top Super Ball", "¿Cuál es el top 10 actual de la Liga Super Ball en GBL?"],
  ["Analizar equipo", "Analiza mi equipo de Liga Super Ball: "],
  ["Completar equipo", "Tengo estos dos para Super Ball, ¿qué tercero me conviene?: "],
  ["Combate 1v1", "¿Quién gana con 1 escudo cada uno: "],
  ["Play! Pokémon: qué 3 llevar", "Torneo Play! Pokémon. Mi equipo: … Equipo del rival: … ¿Qué 3 llevo?"],
  ["Counters", "¿Cuáles son los mejores counters de "],
];
const CHIPS_CMD = [
  ["Top Super Ball", "/top gbl-great 10"],
  ["Analizar equipo", "/equipo gbl-great Medicham, Azumarill, Registeel"],
  ["Sugerir", "/sugerir gbl-great Medicham, Azumarill"],
  ["Combate", "/sim Medicham vs Azumarill"],
  ["Qué 3 llevar", "/preview pp-championship A, B, C, D, E, F | G, H, I, J, K, L"],
  ["Formatos", "/formatos"],
  ["Ayuda", "/ayuda"],
];
function renderChips() {
  const box = $("chips");
  box.innerHTML = "";
  for (const [label, text] of hasAI() ? CHIPS_AI : CHIPS_CMD) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "chip";
    b.textContent = label;
    b.onclick = () => { input.value = text; autosize(); updateSendState(); input.focus();
      input.setSelectionRange(text.length, text.length); };
    box.appendChild(b);
  }
}

// ---------- diálogo de ajustes ----------
const dlg = $("settings"), keyInput = $("key"), modelSel = $("model");

function fillModels(list) {
  const current = getModel();
  const names = Array.from(new Set([current, DEFAULT_MODEL, ...(list || [])]));
  modelSel.innerHTML = "";
  for (const n of names) {
    const o = document.createElement("option");
    o.value = o.textContent = n;
    modelSel.appendChild(o);
  }
  modelSel.value = current;
}

$("btn-settings").onclick = async () => {
  keyInput.value = getKey();
  keyInput.type = "password";
  $("toggle-key").textContent = "Ver";
  fillModels(JSON.parse(localStorage.getItem(LS.models) || "[]"));
  $("models-msg").textContent = "";
  dlg.showModal();
  if (pythonReady) {
    try {
      const s = await rpc("status");
      $("data-info").textContent = `Gamemaster de PvPoke: ${s.gamemasterTimestamp || "?"} · última actualización forzada: ${s.lastUpdateUtc || "nunca"} · archivos en caché: ${s.cachedFiles}. Se refrescan solos cada 24 h.`;
    } catch (e) { $("data-info").textContent = e.message; }
  }
};
$("toggle-key").onclick = () => {
  const show = keyInput.type === "password";
  keyInput.type = show ? "text" : "password";
  $("toggle-key").textContent = show ? "Ocultar" : "Ver";
};
$("load-models").onclick = async () => {
  const key = keyInput.value.trim();
  if (!key) { $("models-msg").textContent = "Primero escribe la clave."; return; }
  if (!pythonReady) { $("models-msg").textContent = "El motor aún está cargando."; return; }
  $("models-msg").textContent = "Consultando…";
  try {
    const list = (await rpc("models", key)).map((m) => m.name)
      .filter((n) => /gemini/i.test(n) && !/embedding|image|tts|audio|live/i.test(n));
    localStorage.setItem(LS.models, JSON.stringify(list));
    fillModels(list);
    $("models-msg").textContent = `Clave válida. ${list.length} modelos disponibles.`;
  } catch (e) { $("models-msg").textContent = humanError(e.message); }
};
$("update-data").onclick = async () => {
  if (!pythonReady) return;
  const btn = $("update-data");
  btn.disabled = true;
  btn.textContent = "Descargando…";
  try {
    const r = await rpc("update");
    $("data-info").textContent = `Actualizado. Gamemaster: ${r.gamemaster_timestamp}. Rankings: ${r.rankings_updated.join(", ")}` +
      (r.failed.length ? `. Fallaron: ${r.failed.join("; ")}` : "");
    lastInfo = { gamemaster: r.gamemaster_timestamp };
    readyStatus(lastInfo);
  } catch (e) { $("data-info").textContent = humanError(e.message); }
  btn.disabled = false;
  btn.textContent = "Actualizar datos de PvPoke ahora";
};
$("clear-key").onclick = () => { keyInput.value = ""; };
dlg.addEventListener("close", () => {
  if (dlg.returnValue !== "save") return;
  const k = keyInput.value.trim();
  k ? localStorage.setItem(LS.key, k) : localStorage.removeItem(LS.key);
  localStorage.setItem(LS.model, modelSel.value || DEFAULT_MODEL);
  renderChips();
  if (pythonReady) readyStatus(lastInfo);
});
// cerrar tocando fuera de la hoja
dlg.addEventListener("click", (e) => { if (e.target === dlg) dlg.close(); });

$("btn-new").onclick = async () => {
  if (busy) return;
  log.innerHTML = "";
  if (pythonReady) await rpc("reset").catch(() => {});
  welcome();
};

function welcome() {
  addMsg("ai", hasAI()
    ? "Hola. Puedo analizar equipos de **GO Battle League** (3) y **Play! Pokémon** (6, eliges 3), consultar rankings de PvPoke y simular combates. Dime tu equipo y el formato."
    : "Hola. Sin clave de Gemini puedes usar comandos (toca **Ayuda**). Para conversar, añade tu clave en **Ajustes** (⚙).");
}

// ---------- arranque ----------
async function start(first = true) {
  if (first) { renderChips(); welcome(); }
  const t0 = performance.now();
  try {
    lastInfo = await rpc("init");
    pythonReady = true;
    readyStatus(lastInfo);
    console.info(`Motor listo en ${((performance.now() - t0) / 1000).toFixed(1)} s`);
  } catch (err) {
    setStatus("No se pudo iniciar", true);
    const d = addMsg("error", humanError(err.message) + "\n\nToca aquí para reintentar.");
    d.style.cursor = "pointer";
    d.onclick = () => { d.remove(); setStatus("Reintentando…"); start(false); };
  }
  updateSendState();
}

if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("sw.js").catch((e) => console.warn("Service worker:", e));
}
start();
