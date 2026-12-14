"use strict";
/* Hilo principal: interfaz de chat, ajustes y comunicación con el worker de Python. */

const PAID = "De pago: necesita saldo en la cuenta del proveedor; revisa sus precios.";
const PROVIDERS = {
  none: { hint: "Respondo preguntas en español con reglas y los datos de PvPoke, sin IA ni cuentas. Para explicaciones más libres, elige un proveedor." },
  groq: { model: "openai/gpt-oss-20b", hint: "Plan gratuito sin tarjeta, con límites por minuto y por día. Clave en console.groq.com/keys." },
  openrouter: { model: "openrouter/free", hint: "Un solo acceso a modelos de muchas empresas. Los «:free» no cuestan (límite diario bajo sin saldo); el resto, según su precio. Clave en openrouter.ai/keys." },
  gemini: { model: "gemini-flash-latest", hint: "Plan gratuito de Google AI Studio, con límites. Clave en aistudio.google.com/apikey." },
  anthropic: { model: "claude-opus-5-5", hint: "Claude. " + PAID + " Clave en la Claude Console (platform.claude.com). Para gastar menos, toca «Cargar» y elige un modelo Haiku o Sonnet." },
  openai: { model: "", hint: "ChatGPT. " + PAID + " Clave en platform.openai.com/api-keys. Toca «Cargar» para elegir modelo." },
  mistral: { model: "mistral-small-latest", hint: "Revisa en console.mistral.ai si tu plan tiene uso gratuito. Clave en console.mistral.ai." },
  deepseek: { model: "deepseek-chat", hint: PAID + " Clave en platform.deepseek.com." },
  xai: { model: "", hint: "Grok. " + PAID + " Clave en console.x.ai. Toca «Cargar» para elegir modelo." },
  cerebras: { model: "", hint: "Revisa en cloud.cerebras.ai si tu plan tiene uso gratuito. Toca «Cargar» para elegir modelo." },
  together: { model: "", hint: "Muchos modelos abiertos. " + PAID + " Clave en api.together.ai. Toca «Cargar» para elegir modelo." },
  custom: { model: "", hint: "Cualquier servicio compatible con la API de OpenAI: escribe su URL base, la clave y el id del modelo." },
};
// Enlace de apoyo (donaciones). Vacío = el botón no aparece. Ver README, sección «Apoyar el proyecto».
const SUPPORT_URL = "https://link.mercadopago.cl/felipealbarran";
const SUPPORT_LABEL = "Apoyar el proyecto (Mercado Pago)";

const LS = {
  provider: "pogo.provider", base: "pogo.base.custom",
  key: (p) => "pogo.key." + p, model: (p) => "pogo.model." + p, models: (p) => "pogo.models." + p,
};
// migración desde la versión que solo admitía Gemini
if (localStorage.getItem("pogo.geminiKey")) {
  localStorage.setItem(LS.key("gemini"), localStorage.getItem("pogo.geminiKey"));
  if (localStorage.getItem("pogo.geminiModel")) localStorage.setItem(LS.model("gemini"), localStorage.getItem("pogo.geminiModel"));
  if (!localStorage.getItem(LS.provider)) localStorage.setItem(LS.provider, "gemini");
  ["pogo.geminiKey", "pogo.geminiModel", "pogo.modelList"].forEach((k) => localStorage.removeItem(k));
}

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
const getProvider = () => localStorage.getItem(LS.provider) || "none";
const getKey = (p = getProvider()) => (p === "none" ? "" : localStorage.getItem(LS.key(p)) || "");
const getModel = (p = getProvider()) => localStorage.getItem(LS.model(p)) || (PROVIDERS[p] && PROVIDERS[p].model) || "";
const getBase = (p = getProvider()) => (p === "custom" ? localStorage.getItem(LS.base) || "" : "");
const hasAI = () => getProvider() !== "none" && getKey().length > 0;

function setStatus(text, warn = false) {
  statusEl.textContent = text;
  statusEl.classList.toggle("warn", warn);
}

function readyStatus(info) {
  const mode = hasAI() ? `IA: ${getModel() || "elige un modelo en ⚙"}` : "Modo gratis";
  setStatus(`${mode} · datos ${info && info.gamemaster ? info.gamemaster.slice(0, 10) : "?"}`);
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
// ---------- conversación persistente ----------
// La conversación actual se guarda en el teléfono (sobrevive a cerrar la app). «+» la archiva en vez de borrarla;
// las archivadas se recuperan desde ☰ → Conversaciones anteriores. Se guardan como máximo ARCH_MAX.
const LS_CONV = "pogo.conv.current", LS_ARCH = "pogo.conv.archive";
const ARCH_MAX = 15, MSG_MAX = 120;
const newConv = () => ({ id: Date.now().toString(36), started: new Date().toISOString(), msgs: [] });
function loadJSON(k, def) { try { return JSON.parse(localStorage.getItem(k)) ?? def; } catch { return def; } }
let conv = loadJSON(LS_CONV, null) || newConv();
let storageWarned = false;

function persist(key, value) {
  try { localStorage.setItem(key, JSON.stringify(value)); return true; }
  catch {
    // sin espacio: se descartan las conversaciones archivadas más antiguas y se reintenta
    const arch = loadJSON(LS_ARCH, []);
    while (arch.length) {
      arch.pop();
      try { localStorage.setItem(LS_ARCH, JSON.stringify(arch)); localStorage.setItem(key, JSON.stringify(value)); return true; }
      catch { /* sigue recortando */ }
    }
    if (!storageWarned) { storageWarned = true; console.warn("Sin espacio para guardar la conversación"); }
    return false;
  }
}
function saveConv() {
  if (conv.msgs.length > MSG_MAX) conv.msgs = conv.msgs.slice(-MSG_MAX);
  persist(LS_CONV, conv);
}
function convTitle(c) {
  const first = c.msgs.find((m) => m.k === "me");
  return first ? first.t.slice(0, 70) : "(sin preguntas)";
}
function archiveCurrent() {
  if (!conv.msgs.some((m) => m.k === "me")) return null;
  const arch = loadJSON(LS_ARCH, []);
  const entry = { ...conv, title: convTitle(conv), archived: new Date().toISOString() };
  arch.unshift(entry);
  persist(LS_ARCH, arch.slice(0, ARCH_MAX));
  return entry;
}
function archivedConvs() { return loadJSON(LS_ARCH, []); }
function deleteArchived(id) { persist(LS_ARCH, archivedConvs().filter((c) => c.id !== id)); }

// Dibuja la conversación guardada (con sus botones de seguimiento)
function drawConv() {
  log.innerHTML = "";
  if (!conv.msgs.length) { welcome(); return; }
  conv.msgs.forEach((m, i) => {
    const d = addMsg(m.k, m.t, m.m, { noRecord: true });
    d.dataset.idx = i;
    if (m.teams && window.renderFollowups) d.appendChild(window.renderFollowups(m.teams));
  });
}
function startNewConv(undoable = true) {
  const archived = archiveCurrent();
  conv = newConv();
  saveConv();
  drawConv();
  if (pythonReady) rpc("reset").catch(() => {});
  if (archived && undoable) {
    const n = addMsg("note", "La conversación anterior quedó guardada en ☰ → Conversaciones anteriores.", null, { noRecord: true });
    const undo = document.createElement("button");
    undo.type = "button"; undo.className = "mini"; undo.textContent = "↶ Deshacer";
    undo.onclick = () => restoreConv(archived.id, false);
    n.appendChild(document.createElement("br"));
    n.appendChild(undo);
  }
}
// Abre una conversación archivada; la actual (si tiene preguntas) se archiva para no perderla
function restoreConv(id, archiveCurrentFirst = true) {
  const target = archivedConvs().find((c) => c.id === id);
  if (!target) return;
  deleteArchived(id);
  if (archiveCurrentFirst) archiveCurrent();
  conv = { id: target.id, started: target.started, msgs: target.msgs };
  saveConv();
  drawConv();
  if (pythonReady) rpc("reset").catch(() => {});
  if (hasAI()) addMsg("note", "Conversación recuperada. La IA no recuerda lo anterior; los botones y equipos sí funcionan.", null, { noRecord: true });
}
window.convApi = { archivedConvs, restoreConv, deleteArchived, startNewConv };

function setMsgTeams(d, teams) {
  const i = Number(d.dataset.idx);
  if (!Number.isNaN(i) && conv.msgs[i]) { conv.msgs[i].teams = teams; saveConv(); }
}

function addMsg(kind, content, meta, opts = {}) {
  if (!opts.noRecord) {
    conv.msgs.push({ k: kind, t: content, m: meta || null });
    saveConv();
  }
  const d = document.createElement("div");
  if (!opts.noRecord) d.dataset.idx = conv.msgs.length - 1;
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
      const r = await rpc("command", text);
      typing.remove();
      addMsg("cmd", r.reply, `${r.seconds} s`);
    } else {
      const r = await rpc("chat", text, getKey(), getModel(), getProvider(), getBase());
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
  if (/402|Payment Required|insufficient|credits/i.test(msg)) return "El proveedor de IA pide saldo para esta clave o modelo. Elige un modelo gratuito (en OpenRouter, los terminados en «:free») o usa el modo gratis (Ajustes → Sin IA).\n\n" + msg;
  if (/429|RESOURCE_EXHAUSTED|quota|rate limit/i.test(msg)) return "Límite de peticiones del plan gratuito alcanzado. Espera un minuto, cambia de modelo o usa el modo gratis (Ajustes → Sin IA).\n\n" + msg;
  if (/API key not valid|API_KEY_INVALID|Invalid API Key|401|403|Unauthorized/i.test(msg)) return "El proveedor rechazó la clave. Revísala en Ajustes.\n\n" + msg;
  if (/404|not found|does not exist|model_not_found/i.test(msg)) return "Ese modelo no está disponible para tu clave. Pulsa «Cargar» en Ajustes y elige otro.\n\n" + msg;
  if (/red|network|sin respuesta/i.test(msg)) return "Sin conexión. El modo gratis funciona sin red si los datos ya están guardados.\n\n" + msg;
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
  ["Armar equipo", "Arma un equipo de Liga Super Ball alrededor de "],
  ["Analizar equipo", "Analiza mi equipo de Liga Super Ball: "],
  ["Fortalezas y debilidades", "¿Cuáles son las fortalezas y debilidades de mi equipo?: "],
  ["¿A quién cambio?", "¿A quién sustituyo en mi equipo y por quién?: "],
  ["Practicar en GBL", "Con mi equipo de Play! Pokémon, ¿qué tríos uso para practicar en GBL?: "],
  ["Play! Pokémon: qué 3 llevar", "Torneo Play! Pokémon. Mi equipo: … Equipo del rival: … ¿Qué 3 llevo?"],
  ["Counters", "¿Cuáles son los mejores counters de "],
];
// Modo gratis: cada acceso rápido abre el asistente con botones en esa acción
const CHIPS_FREE = [
  ["Armar equipo", "build"], ["Analizar equipo", "team"], ["Fortalezas y debilidades", "report"],
  ["¿A quién cambio?", "improve"], ["Qué 3 llevar", "preview"], ["Practicar en GBL", "practice"],
  ["Combate", "sim"], ["Counters", "counters"], ["Ranking", "top"], ["Ficha", "info"],
];
function renderChips() {
  const box = $("chips");
  box.innerHTML = "";
  const ai = hasAI();
  const help = document.createElement("button");
  help.type = "button";
  help.className = "chip help";
  help.textContent = "❓ Ayuda";
  help.onclick = () => window.showHelp && window.showHelp();
  box.appendChild(help);
  for (const [label, val] of ai ? CHIPS_AI : CHIPS_FREE) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "chip";
    b.textContent = label;
    b.onclick = ai
      ? () => { input.value = val; autosize(); updateSendState(); input.focus(); input.setSelectionRange(val.length, val.length); }
      : () => window.openAssistant && window.openAssistant(val);
    box.appendChild(b);
  }
}

// ---------- diálogo de ajustes ----------
const dlg = $("settings"), keyInput = $("key"), modelSel = $("model"), provSel = $("provider");

// El modelo se elige de la lista («Cargar») o se escribe su id con «Escribir otro id…»
const OTHER = "__other__";
function fillModels(p, list) {
  const current = getModel(p);
  const names = Array.from(new Set([...(list || []), current].filter(Boolean)));
  modelSel.innerHTML = "";
  if (!names.length) modelSel.appendChild(new Option("— toca «Cargar» —", ""));
  for (const n of names) modelSel.appendChild(new Option(n, n));
  modelSel.appendChild(new Option("✎ Escribir otro id…", OTHER));
  modelSel.value = current || (names.length ? names[0] : "");
  $("model-other").value = "";
  $("model-other-row").hidden = true;
}
modelSel.onchange = () => {
  const other = modelSel.value === OTHER;
  $("model-other-row").hidden = !other;
  if (other) $("model-other").focus();
};
const chosenModel = () => (modelSel.value === OTHER ? $("model-other").value.trim() : modelSel.value);
function showProvider(p) {
  $("provider-hint").textContent = PROVIDERS[p].hint;
  $("ai-fields").hidden = p === "none";
  $("base-row").hidden = p !== "custom";
  if (p === "none") return;
  $("base").value = localStorage.getItem(LS.base) || "";
  keyInput.value = getKey(p);
  keyInput.type = "password";
  $("toggle-key").textContent = "Ver";
  fillModels(p, JSON.parse(localStorage.getItem(LS.models(p)) || "[]"));
  $("models-msg").textContent = "";
}
provSel.onchange = () => showProvider(provSel.value);

$("btn-settings").onclick = async () => {
  provSel.value = getProvider();
  showProvider(provSel.value);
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
  const p = provSel.value;
  const key = keyInput.value.trim();
  if (!key) { $("models-msg").textContent = "Primero escribe la clave."; return; }
  if (!pythonReady) { $("models-msg").textContent = "El motor aún está cargando."; return; }
  $("models-msg").textContent = "Consultando…";
  try {
    let list = (await rpc("models", key, p, p === "custom" ? $("base").value.trim() : "")).map((m) => m.name);
    if (p === "gemini") list = list.filter((n) => /gemini/i.test(n) && !/embedding|image|tts|audio|live/i.test(n));
    localStorage.setItem(LS.models(p), JSON.stringify(list));
    fillModels(p, list);
    if (!getModel(p) && list.length) modelSel.value = list[0];
    $("models-msg").textContent = `Clave válida. ${list.length} modelos disponibles` +
      (p === "openrouter" ? " (gratis y con soporte de herramientas)." : ". Elígelo en el menú «Modelo».");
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
dlg.addEventListener("close", async () => {
  if (dlg.returnValue !== "save") return;
  const p = provSel.value;
  const changed = p !== getProvider();
  localStorage.setItem(LS.provider, p);
  if (p !== "none") {
    const k = keyInput.value.trim();
    k ? localStorage.setItem(LS.key(p), k) : localStorage.removeItem(LS.key(p));
    const m = (chosenModel() || "").trim();
    m ? localStorage.setItem(LS.model(p), m) : localStorage.removeItem(LS.model(p));
    if (p === "custom") localStorage.setItem(LS.base, $("base").value.trim());
  }
  if (changed && pythonReady) await rpc("reset").catch(() => {});
  renderChips();
  if (pythonReady) readyStatus(lastInfo);
});
// cerrar tocando fuera de la hoja
dlg.addEventListener("click", (e) => { if (e.target === dlg) dlg.close(); });

$("btn-new").onclick = () => { if (!busy) startNewConv(); };

function welcome() {
  addMsg("ai", hasAI()
    ? "Hola. Puedo analizar equipos de **GO Battle League** (3) y **Play! Pokémon** (6, eliges 3), consultar rankings de PvPoke y simular combates. Dime tu equipo y el formato."
    : "Hola. Toca **☰** (arriba) para ver todas las opciones y tus equipos, o un botón de abajo para abrir el asistente y elegir todo con toques (incluidos los ataques). **❓ Ayuda** explica cada función. También puedes escribir en español, por ejemplo «arma un equipo con Medicham». Funciona gratis y sin cuentas.", null, { noRecord: true });
}

// ---------- arranque ----------
async function start(first = true) {
  if (first) {
    renderChips();
    // se dibuja cuando assistant.js ya cargó (los botones de seguimiento viven allí)
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", drawConv, { once: true });
    else drawConv();
  }
  const t0 = performance.now();
  try {
    lastInfo = await rpc("init");
    pythonReady = true;
    readyStatus(lastInfo);
    console.info(`Motor listo en ${((performance.now() - t0) / 1000).toFixed(1)} s`);
  } catch (err) {
    setStatus("No se pudo iniciar", true);
    const d = addMsg("error", humanError(err.message) + "\n\nToca aquí para reintentar.", null, { noRecord: true });
    d.style.cursor = "pointer";
    d.onclick = () => { d.remove(); setStatus("Reintentando…"); start(false); };
  }
  updateSendState();
}

if (SUPPORT_URL) {
  const a = $("support");
  a.href = SUPPORT_URL;
  a.title = a.ariaLabel = SUPPORT_LABEL;
  a.hidden = false;
}

if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("sw.js").catch((e) => console.warn("Service worker:", e));
}
start();
