"use strict";
/* Asistente con botones: elegir acción, formato y Pokémon sin escribir.
 * Llama directamente a las herramientas deterministas (no usa IA). Usa globales de app.js:
 * rpc, addMsg, addTyping, humanError, pythonReady, busy, updateSendState, $.
 */

const FORMATS_MAIN = [
  ["gbl-great", "Super Ball"], ["gbl-ultra", "Ultra Ball"], ["gbl-master", "Master Ball"],
  ["pp-championship", "Play! Pokémon"], ["pp-laic2027", "LAIC 2027"],
];
const isPP = (f) => f.startsWith("pp-");
const teamSize = (f) => (isPP(f) ? 6 : 3);

const ACTIONS = [
  { id: "build", label: "Armar equipo", tool: "build_team", hint: "Elige uno o más Pokémon base (hasta 2 en GBL, 5 en Play! Pokémon) y te propongo equipos completos.",
    picks: [{ key: "seeds", label: "Pokémon base", min: 1, max: (f) => teamSize(f) - 1 }],
    extra: (a) => ({ alternatives: 3 }) },
  { id: "team", label: "Analizar equipo", tool: "analyze_team",
    picks: [{ key: "team", label: "Tu equipo", min: 1, max: teamSize, saved: true }] },
  { id: "report", label: "Fortalezas y debilidades", tool: "team_report",
    picks: [{ key: "team", label: "Tu equipo", min: 2, max: teamSize, saved: true }] },
  { id: "improve", label: "¿A quién cambio?", tool: "improve_team",
    picks: [{ key: "team", label: "Tu equipo", min: 2, max: teamSize, saved: true }] },
  { id: "suggest", label: "Siguiente miembro", tool: "suggest_team_members",
    picks: [{ key: "team", label: "Tu equipo incompleto", min: 1, max: (f) => teamSize(f) - 1, saved: true }] },
  { id: "sim", label: "Combate 1 vs 1", tool: "simulate_battle", shields: true,
    picks: [{ key: "pokemon_a", label: "Tu Pokémon", min: 1, max: () => 1, single: true },
            { key: "pokemon_b", label: "Rival", min: 1, max: () => 1, single: true }] },
  { id: "counters", label: "Counters", tool: "find_counters",
    picks: [{ key: "target", label: "Pokémon a vencer", min: 1, max: () => 1, single: true }] },
  { id: "info", label: "Ficha", tool: "pokemon_info",
    picks: [{ key: "name", label: "Pokémon", min: 1, max: () => 1, single: true }] },
  { id: "preview", label: "Qué 3 llevar", tool: "team_preview", onlyPP: true,
    hint: "Play! Pokémon: con tu lista y la del rival, qué 3 llevar.",
    picks: [{ key: "my_team", label: "Tu equipo", min: 3, max: () => 6, saved: true },
            { key: "their_team", label: "Equipo rival", min: 3, max: () => 6, saved: true }] },
  { id: "practice", label: "Practicar en GBL", tool: "practice_teams", fixedFormat: "pp-championship",
    hint: "Con tu equipo de torneo, los mejores tríos para jugar Liga Super Ball en GBL.",
    picks: [{ key: "pp_team", label: "Tu equipo de torneo", min: 3, max: () => 6, saved: true }],
    extra: () => ({ gbl_format: "gbl-great" }) },
  { id: "top", label: "Ranking", tool: "top_rankings", picks: [], top: true },
];
const ROLES = [["overall", "General"], ["leads", "Leads"], ["switches", "Switches"], ["closers", "Closers"],
               ["chargers", "Chargers"], ["attackers", "Attackers"], ["consistency", "Consistencia"]];
const SHIELDS = [["all", "Todos"], ["0-0", "0-0"], ["1-1", "1-1"], ["2-2", "2-2"], ["1-0", "1-0"], ["0-1", "0-1"],
                 ["2-1", "2-1"], ["1-2", "1-2"]];
const LS_TEAMS = "pogo.teams";

const st = { action: "build", format: "gbl-great", picks: {}, shields: "all", role: "overall", n: 20 };
const speciesCache = new Map();   // formato -> [[id, nombre, rank, tipos]]
const nameOf = new Map();         // id -> nombre
let otherFormats = null;

const norm = (s) => s.normalize("NFKD").replace(/[̀-ͯ]/g, "").toLowerCase().replace(/[^a-z0-9]/g, "");
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
const action = () => ACTIONS.find((a) => a.id === st.action);
const fmtFor = (a) => a.fixedFormat || st.format;

async function loadSpecies(fmt) {
  if (!speciesCache.has(fmt)) {
    const list = await rpc("species", fmt);
    speciesCache.set(fmt, list);
    for (const [id, name] of list) nameOf.set(id, name);
  }
  return speciesCache.get(fmt);
}

function savedTeams() { try { return JSON.parse(localStorage.getItem(LS_TEAMS) || "[]"); } catch { return []; } }
function storeTeams(t) { localStorage.setItem(LS_TEAMS, JSON.stringify(t)); }

// ---------- render del asistente ----------
const sheet = $("assistant-body");

function render() {
  const a = action();
  sheet.innerHTML = "";
  // acciones
  sheet.appendChild(el("h2", null, "Asistente"));
  const grid = el("div", "seg");
  for (const x of ACTIONS) {
    const b = el("button", "seg-btn" + (x.id === st.action ? " on" : ""), x.label);
    b.type = "button";
    b.onclick = () => { st.action = x.id; if (x.onlyPP && !isPP(st.format)) st.format = "pp-championship"; render(); };
    grid.appendChild(b);
  }
  sheet.appendChild(grid);
  requestAnimationFrame(() => { const on = grid.querySelector(".on"); if (on) on.scrollIntoView({ inline: "center", block: "nearest" }); });
  if (a.hint) sheet.appendChild(el("p", "hint", a.hint));

  // formato
  if (!a.fixedFormat) {
    sheet.appendChild(el("label", null, "Formato"));
    const row = el("div", "chips-row");
    for (const [k, label] of FORMATS_MAIN) {
      if (a.onlyPP && !isPP(k)) continue;
      const b = el("button", "chip" + (st.format === k ? " on" : ""), label);
      b.type = "button";
      b.onclick = () => { st.format = k; trimPicks(); render(); };
      row.appendChild(b);
    }
    if (!a.onlyPP) {
      const sel = el("select", "chip-select");
      sel.appendChild(new Option("Otras copas…", ""));
      for (const f of otherFormats || []) sel.appendChild(new Option(f.title, f.key, false, f.key === st.format));
      sel.onchange = () => { if (sel.value) { st.format = sel.value; trimPicks(); render(); } };
      row.appendChild(sel);
    }
    sheet.appendChild(row);
  } else {
    sheet.appendChild(el("p", "hint", "Formato de origen: Play! Pokémon · destino: GO Battle League, Liga Super Ball."));
  }

  for (const p of a.picks) sheet.appendChild(picker(a, p));

  if (a.shields) {
    sheet.appendChild(el("label", null, "Escudos (tuyos-rival)"));
    const row = el("div", "chips-row");
    for (const [k, label] of SHIELDS) {
      const b = el("button", "chip" + (st.shields === k ? " on" : ""), label);
      b.type = "button";
      b.onclick = () => { st.shields = k; render(); };
      row.appendChild(b);
    }
    sheet.appendChild(row);
  }
  if (a.top) {
    sheet.appendChild(el("label", null, "Rol"));
    const row = el("div", "chips-row");
    for (const [k, label] of ROLES) {
      const b = el("button", "chip" + (st.role === k ? " on" : ""), label);
      b.type = "button"; b.onclick = () => { st.role = k; render(); }; row.appendChild(b);
    }
    sheet.appendChild(row);
    sheet.appendChild(el("label", null, "Cuántos"));
    const row2 = el("div", "chips-row");
    for (const n of [10, 20, 30, 50]) {
      const b = el("button", "chip" + (st.n === n ? " on" : ""), String(n));
      b.type = "button"; b.onclick = () => { st.n = n; render(); }; row2.appendChild(b);
    }
    sheet.appendChild(row2);
  }

  const actions = el("div", "sheet-actions");
  const close = el("button", "ghost", "Cerrar"); close.type = "button"; close.onclick = () => $("assistant").close();
  const go = el("button", "primary", "Calcular"); go.type = "button"; go.id = "assistant-go";
  const problem = validate(a);
  go.disabled = !!problem || !pythonReady || busy;
  go.onclick = run;
  actions.append(close, go);
  if (problem) sheet.appendChild(el("p", "hint", problem));
  sheet.appendChild(actions);
}

function maxFor(a, p) { return p.max(fmtFor(a)); }

function trimPicks() {
  const a = action();
  for (const p of a.picks) {
    const list = st.picks[p.key] || [];
    st.picks[p.key] = list.slice(0, maxFor(a, p));
  }
}

function validate(a) {
  for (const p of a.picks) {
    const n = (st.picks[p.key] || []).length;
    if (n < p.min) return `Falta elegir: ${p.label} (mínimo ${p.min}).`;
  }
  return "";
}

function picker(a, p) {
  const box = el("div", "picker");
  const max = maxFor(a, p);
  const chosen = st.picks[p.key] || (st.picks[p.key] = []);
  box.appendChild(el("label", null, `${p.label} (${chosen.length}/${max})`));
  const sel = el("div", "chips-row");
  chosen.forEach((id, i) => {
    const c = el("button", "chip on", `${nameOf.get(id) || id} ✕`);
    c.type = "button";
    c.title = "Quitar";
    c.onclick = () => { chosen.splice(i, 1); render(); };
    sel.appendChild(c);
  });
  box.appendChild(sel);

  if (p.saved) box.appendChild(savedRow(a, p, chosen, max));

  if (chosen.length < max) {
    const input = el("input", "search");
    input.type = "search";
    input.placeholder = "Escribe para buscar (en inglés)…";
    input.autocomplete = "off";
    const list = el("div", "sugg");
    const refresh = async () => {
      const all = await loadSpecies(fmtFor(a));
      const q = norm(input.value);
      const taken = new Set(chosen);
      const hits = [];
      for (const s of all) {
        if (taken.has(s[0])) continue;
        if (!q || norm(s[1]).includes(q) || norm(s[0]).includes(q)) hits.push(s);
        if (hits.length >= 8) break;
      }
      list.innerHTML = "";
      if (!q) list.appendChild(el("span", "hint", "Más usados según PvPoke:"));
      for (const [id, name, rank, types] of hits) {
        const b = el("button", "sugg-btn");
        b.type = "button";
        b.append(el("span", null, name), el("small", null, `#${rank} · ${types}`));
        b.onclick = () => { chosen.push(id); render(); focusPicker(p.key); };
        list.appendChild(b);
      }
      if (!hits.length) list.appendChild(el("span", "hint", "Sin resultados en este formato."));
    };
    input.oninput = refresh;
    input.dataset.pick = p.key;
    box.append(input, list);
    refresh();
  }
  return box;
}

function focusPicker(key) {
  const i = sheet.querySelector(`input[data-pick="${key}"]`);
  if (i && !matchMedia("(pointer: coarse)").matches) i.focus();
}

function savedRow(a, p, chosen, max) {
  const row = el("div", "chips-row saved");
  const teams = savedTeams();
  for (const t of teams) {
    const b = el("button", "chip small", `📁 ${t.name}`);
    b.type = "button";
    b.title = "Cargar equipo guardado (mantén pulsado para borrar)";
    b.onclick = () => { st.picks[p.key] = t.members.slice(0, max); render(); };
    b.oncontextmenu = (e) => {
      e.preventDefault();
      if (confirm(`¿Borrar el equipo guardado «${t.name}»?`)) { storeTeams(savedTeams().filter((x) => x.name !== t.name)); render(); }
    };
    row.appendChild(b);
  }
  if (chosen.length >= 2) {
    const s = el("button", "chip small", "💾 Guardar");
    s.type = "button";
    s.onclick = () => {
      const name = (prompt("Nombre para este equipo:", "") || "").trim();
      if (!name) return;
      const rest = savedTeams().filter((x) => x.name !== name);
      rest.push({ name, members: chosen.slice() });
      storeTeams(rest);
      render();
    };
    row.appendChild(s);
  }
  return row;
}

// ---------- ejecutar ----------
async function run() {
  const a = action();
  const fmt = fmtFor(a);
  const args = {};
  for (const p of a.picks) {
    const v = st.picks[p.key] || [];
    args[p.key] = p.single ? v[0] : v.slice();
  }
  if (a.id !== "practice") args.format = fmt;
  if (a.shields && st.shields !== "all") {
    const [x, y] = st.shields.split("-").map(Number);
    args.shields_a = x; args.shields_b = y;
  }
  if (a.top) { args.category = st.role; args.n = st.n; }
  Object.assign(args, a.extra ? a.extra(a) : {});

  const fmtLabel = (FORMATS_MAIN.find((f) => f[0] === fmt) || [fmt, (otherFormats || []).find((f) => f.key === fmt)?.title || fmt])[1];
  const names = a.picks.map((p) => (st.picks[p.key] || []).map((id) => nameOf.get(id) || id).join(", ")).filter(Boolean);
  let summary = `${a.label} · ${a.id === "practice" ? "Play! Pokémon → GBL Super Ball" : fmtLabel}`;
  if (names.length) summary += " · " + names.join(a.id === "sim" ? " vs " : " | ");
  if (a.shields) summary += ` · escudos ${st.shields === "all" ? "0-0, 1-1, 2-2" : st.shields}`;
  if (a.top) summary += ` · ${ROLES.find((r) => r[0] === st.role)[1]} · top ${st.n}`;

  $("assistant").close();
  busy = true; updateSendState();
  addMsg("me", summary);
  const typing = addTyping();
  try {
    const r = await rpc("run_tool", a.tool, JSON.stringify(args));
    typing.remove();
    addMsg("cmd", r.reply, `${r.seconds} s`);
  } catch (err) {
    typing.remove();
    addMsg("error", humanError(err.message));
  } finally {
    busy = false; updateSendState();
  }
}

async function openAssistant(actionId) {
  if (actionId) st.action = actionId;
  const a = action();
  if (a.onlyPP && !isPP(st.format)) st.format = "pp-championship";
  if (!otherFormats && pythonReady) {
    try {
      otherFormats = (await rpc("formats")).filter((f) => f.key.includes(":") && f.rankingsPublic !== false);
    } catch { otherFormats = []; }
  }
  render();
  $("assistant").showModal();
  if (pythonReady) loadSpecies(fmtFor(a)).then(() => { if ($("assistant").open) render(); }).catch(() => {});
}

$("btn-assistant").onclick = () => openAssistant();
$("assistant").addEventListener("click", (e) => { if (e.target === $("assistant")) $("assistant").close(); });
window.openAssistant = openAssistant;
