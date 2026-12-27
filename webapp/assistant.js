"use strict";
/* Asistente con botones, selector de ataques, menú lateral y botones de seguimiento.
 * Llama directamente a las herramientas deterministas (no usa IA). Usa globales de app.js:
 * rpc, addMsg, addTyping, humanError, pythonReady, busy, updateSendState, $, SUPPORT_URL.
 */

const FORMATS_MAIN = [
  ["gbl-great", "Super Ball"], ["gbl-ultra", "Ultra Ball"], ["gbl-master", "Master Ball"],
  ["pp-championship", "Play! Pokémon"], ["pp-laic2027", "LAIC 2027"],
];
const isPP = (f) => f.startsWith("pp-");
const teamSize = (f) => (isPP(f) ? 6 : 3);

const ACTIONS = [
  { id: "build", label: "Armar equipo", icon: "🧩", tool: "build_team", modes: true,
    // dos orígenes: «desde Pokémon base» (completa con el ranking de PvPoke) o «solo con mis Pokémon»
    get hint() {
      return st.buildMode === "pool"
        ? "Elige tus Pokémon (3 a 12, o un equipo guardado, p. ej. tu equipo de torneo) y armo los mejores equipos de 3 de GBL usando solo esos."
        : "Elige uno o más Pokémon base (hasta 2 en GBL, 5 en Play! Pokémon) y completo el equipo con el ranking de PvPoke.";
    },
    get onlyGBL() { return st.buildMode === "pool"; },
    get picks() {
      return st.buildMode === "pool"
        ? [{ key: "pool", label: "Tus Pokémon", min: 3, max: () => 12, saved: true }]
        : [{ key: "seeds", label: "Pokémon base", min: 1, max: (f) => teamSize(f) - 1, saved: true }];
    },
    count: { key: "alts", label: "Cuántos equipos proponer", options: [3, 5, 10, 20] },
    extra: () => ({ alternatives: st.alts }) },
  { id: "team", label: "Analizar equipo", icon: "📊", tool: "analyze_team",
    picks: [{ key: "team", label: "Tu equipo", min: 1, max: teamSize, saved: true }] },
  { id: "report", label: "Fortalezas y debilidades", icon: "⚖️", tool: "team_report",
    picks: [{ key: "team", label: "Tu equipo", min: 2, max: teamSize, saved: true }] },
  { id: "improve", label: "¿A quién cambio?", icon: "🔁", tool: "improve_team",
    picks: [{ key: "team", label: "Tu equipo", min: 2, max: teamSize, saved: true }] },
  { id: "sim", label: "Combate 1 vs 1", icon: "⚔️", tool: "simulate_battle", shields: true,
    picks: [{ key: "pokemon_a", label: "Tu Pokémon", min: 1, max: () => 1, single: true },
            { key: "pokemon_b", label: "Rival", min: 1, max: () => 1, single: true }] },
  { id: "counters", label: "Counters", icon: "🎯", tool: "find_counters",
    picks: [{ key: "target", label: "Pokémon a vencer", min: 1, max: () => 1, single: true }] },
  { id: "info", label: "Ficha", icon: "📄", tool: "pokemon_info",
    picks: [{ key: "name", label: "Pokémon", min: 1, max: () => 1, single: true, noMoves: true }] },
  { id: "preview", label: "Qué 3 llevar", icon: "🃏", tool: "team_preview", onlyPP: true,
    hint: "Play! Pokémon: con tu lista y la del rival, qué 3 llevar.",
    picks: [{ key: "my_team", label: "Tu equipo", min: 3, max: () => 6, saved: true },
            { key: "their_team", label: "Equipo rival", min: 3, max: () => 6, saved: true }] },
  { id: "top", label: "Ranking", icon: "🏆", tool: "top_rankings", picks: [], top: true },
];
const ROLES = [["overall", "General"], ["leads", "Leads"], ["switches", "Switches"], ["closers", "Closers"],
               ["chargers", "Chargers"], ["attackers", "Attackers"], ["consistency", "Consistencia"]];
const SHIELDS = [["all", "Todos"], ["0-0", "0-0"], ["1-1", "1-1"], ["2-2", "2-2"], ["1-0", "1-0"], ["0-1", "0-1"],
                 ["2-1", "2-1"], ["1-2", "1-2"]];
const LS_TEAMS = "pogo.teams";

// st.pickMoves[clave del selector][especie] = {fast, charged:[...]}: ataques de ESE equipo (cada selector y cada
// equipo guardado tiene los suyos). Sin entrada = set recomendado por PvPoke.
const st = { action: "build", format: "gbl-great", picks: {}, pickMoves: {}, editing: null, shields: "all",
             role: "overall", n: 20, query: {}, alts: 3, trios: 10, buildMode: "base" };
const speciesCache = new Map();   // formato -> [[id, nombre, rank, tipos]]
const movesCache = new Map();     // "formato:id" -> {fast, charged, default}
const nameOf = new Map();         // id -> nombre
let otherFormats = null;

const norm = (s) => s.normalize("NFKD").replace(/[̀-ͯ]/g, "").toLowerCase().replace(/[^a-z0-9]/g, "");
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
const btn = (cls, text, onclick) => { const b = el("button", cls, text); b.type = "button"; b.onclick = onclick; return b; };
const action = (id = st.action) => ACTIONS.find((a) => a.id === id);
const fmtFor = (a) => a.fixedFormat || st.format;
const fmtLabel = (f) => (FORMATS_MAIN.find((x) => x[0] === f) || [f, (otherFormats || []).find((x) => x.key === f)?.title || f])[1];
const pretty = (id) => nameOf.get(id) || String(id).split("_").map((w) => w.charAt(0).toUpperCase() + w.slice(1)).join(" ");

async function loadSpecies(fmt) {
  if (!speciesCache.has(fmt)) {
    const list = await rpc("species", fmt);
    speciesCache.set(fmt, list);
    for (const [id, name] of list) nameOf.set(id, name);
  }
  return speciesCache.get(fmt);
}
async function loadMoves(fmt, id) {
  const k = fmt + ":" + id;
  if (!movesCache.has(k)) movesCache.set(k, await rpc("moves", id, fmt));
  return movesCache.get(k);
}

function savedTeams() { try { return JSON.parse(localStorage.getItem(LS_TEAMS) || "[]"); } catch { return []; } }
function storeTeams(t) { localStorage.setItem(LS_TEAMS, JSON.stringify(t)); }
const clone = (o) => JSON.parse(JSON.stringify(o || {}));
const movesFor = (key) => st.pickMoves[key] || (st.pickMoves[key] = {});

// Guarda el equipo con los ataques explícitos de CADA miembro (los elegidos o, si no, el set de PvPoke
// vigente al guardar), para que el equipo guardado no cambie si PvPoke cambia sus recomendaciones.
function saveTeam(members, format, movesMap, suggested = "") {
  const name = (prompt("Nombre para este equipo:", suggested) || "").trim();
  if (!name) return false;
  if (savedTeams().some((x) => x.name === name) && !confirm(`Ya existe «${name}». ¿Reemplazarlo?`)) return false;
  saveTeamNamed(name, members, format, movesMap);
  return true;
}

function saveTeamNamed(name, members, format, movesMap) {
  const moves = {};
  for (const id of members) {
    const own = movesMap && movesMap[id];
    const def = movesCache.get(format + ":" + id)?.default;
    const m = own || def;
    if (m) moves[id] = { fast: m.fast, charged: m.charged.filter(Boolean) };
  }
  // conserva la posición del equipo en la lista si ya existía
  const list = savedTeams();
  const entry = { name, members: members.slice(), format, moves };
  const at = list.findIndex((x) => x.name === name);
  if (at >= 0) list[at] = entry; else list.push(entry);
  storeTeams(list);
}

// Especificación que entiende el motor: id simple o {name, fast_move, charged_moves}
function specWith(movesMap, id) {
  const m = movesMap && movesMap[id];
  return m ? { name: id, fast_move: m.fast, charged_moves: m.charged.filter(Boolean) } : id;
}
const spec = (key, id) => specWith(st.pickMoves[key], id);
// ¿Difieren los ataques del set de PvPoke? (si aún no se conoce el set, cuenta como propio)
function isCustom(movesMap, fmt, id) {
  const m = movesMap && movesMap[id];
  if (!m) return false;
  const d = movesCache.get(fmt + ":" + id)?.default;
  return !d || m.fast !== d.fast || m.charged.filter(Boolean).join() !== d.charged.join();
}

// ---------- render del asistente ----------
const sheet = $("assistant-body");

function render() {
  const a = action();
  sheet.innerHTML = "";
  const top = el("div", "drawer-top");
  top.append(el("h2", null, "Asistente"), btn("mini", "✕", () => $("assistant").close()));
  sheet.appendChild(top);
  const row = el("div", "seg");
  for (const x of ACTIONS) {
    row.appendChild(btn("seg-btn" + (x.id === st.action ? " on" : ""), `${x.icon} ${x.label}`, () => {
      st.action = x.id; st.editing = null; st.replacing = null; st.editTeam = null; st.saveHint = false;
      if (x.onlyPP && !isPP(st.format)) st.format = "pp-championship";
      if (x.onlyGBL && isPP(st.format)) st.format = "gbl-great";
      render();
    }));
  }
  sheet.appendChild(row);
  requestAnimationFrame(() => { const on = row.querySelector(".on"); if (on) on.scrollIntoView({ inline: "center", block: "nearest" }); });
  if (a.modes) {
    sheet.appendChild(el("label", null, "Origen"));
    const mr = el("div", "chips-row");
    for (const [k, label] of [["base", "Desde Pokémon base"], ["pool", "Solo con mis Pokémon"]]) {
      mr.appendChild(btn("chip" + (st.buildMode === k ? " on" : ""), label, () => {
        st.buildMode = k; st.replacing = null;
        if (k === "pool" && isPP(st.format)) st.format = "gbl-great";
        render();
      }));
    }
    sheet.appendChild(mr);
  }
  if (a.hint) sheet.appendChild(el("p", "hint", a.hint));

  if (!a.fixedFormat) {
    sheet.appendChild(el("label", null, "Formato"));
    const fr = el("div", "chips-row");
    const most = Math.max(0, ...a.picks.map((p) => (st.picks[p.key] || []).length));
    for (const [k, label] of FORMATS_MAIN) {
      if (a.onlyPP && !isPP(k)) continue;
      const b = btn("chip" + (st.format === k ? " on" : ""), label, () => { st.format = k; trimPicks(); render(); });
      if (a.onlyGBL && isPP(k)) { b.disabled = true; b.title = "Solo con mis Pokémon arma equipos de GBL (de 3)"; }
      // al editar un equipo guardado no se ofrece un formato donde no cabe (no se pierden Pokémon)
      if (st.editTeam && teamSize(k) < most) { b.disabled = true; b.title = "El equipo no cabe en este formato"; }
      fr.appendChild(b);
    }
    if (!a.onlyPP) {
      const sel = el("select", "chip-select");
      sel.appendChild(new Option("Otras copas…", ""));
      for (const f of otherFormats || []) sel.appendChild(new Option(f.title, f.key, false, f.key === st.format));
      sel.onchange = () => { if (sel.value) { st.format = sel.value; trimPicks(); render(); } };
      fr.appendChild(sel);
    }
    sheet.appendChild(fr);
  } else {
    sheet.appendChild(el("p", "hint", "Formato de origen: Play! Pokémon · destino: GO Battle League, Liga Super Ball."));
  }

  if (st.editTeam) {
    const nb = el("div", "note-box");
    nb.append(el("strong", null, `Editando «${st.editTeam.name}»`),
              el("div", null, "⇄ cambia un Pokémon por otro en el mismo lugar, ✎ sus ataques, ✕ lo quita. Luego «💾 Guardar cambios»."));
    if (st.editTeam.saved) nb.appendChild(el("div", "ok-text", "✓ Cambios guardados."));
    sheet.appendChild(nb);
  } else if (st.saveHint) {
    sheet.appendChild(el("p", "note-box", "Cambia los ataques que quieras con los menús y toca «💾 Guardar» para guardar el equipo con esos ataques. «Calcular» analiza el equipo."));
  }
  for (const p of a.picks) sheet.appendChild(picker(a, p));

  if (a.count) {
    sheet.appendChild(el("label", null, a.count.label));
    const cr = el("div", "chips-row");
    for (const n of a.count.options) {
      cr.appendChild(btn("chip" + (st[a.count.key] === n ? " on" : ""), String(n),
                         () => { st[a.count.key] = n; render(); }));
    }
    sheet.appendChild(cr);
  }
  if (a.shields) {
    sheet.appendChild(el("label", null, "Escudos (tuyos-rival)"));
    const sr = el("div", "chips-row");
    for (const [k, label] of SHIELDS) sr.appendChild(btn("chip" + (st.shields === k ? " on" : ""), label, () => { st.shields = k; render(); }));
    sheet.appendChild(sr);
  }
  if (a.top) {
    sheet.appendChild(el("label", null, "Rol"));
    const rr = el("div", "chips-row");
    for (const [k, label] of ROLES) rr.appendChild(btn("chip" + (st.role === k ? " on" : ""), label, () => { st.role = k; render(); }));
    sheet.appendChild(rr);
    sheet.appendChild(el("label", null, "Cuántos"));
    const nr = el("div", "chips-row");
    for (const n of [10, 20, 30, 50]) nr.appendChild(btn("chip" + (st.n === n ? " on" : ""), String(n), () => { st.n = n; render(); }));
    sheet.appendChild(nr);
  }

  const problem = validate(a);
  if (problem) sheet.appendChild(el("p", "hint", problem));
  const actions = el("div", "sheet-actions");
  const go = btn("primary", "Calcular", run);
  go.id = "assistant-go";
  go.disabled = !!problem || !pythonReady || busy;
  if (st.editTeam) {
    const p0 = a.picks[0];
    const members = st.picks[p0.key] || [];
    const save = btn("primary", "💾 Guardar cambios", () => {
      saveTeamNamed(st.editTeam.name, members, fmtFor(a), movesFor(p0.key));
      st.editTeam.saved = true; render();
    });
    save.disabled = members.length < 2;
    const saveAs = btn("ghost", "Como nuevo…", () => {
      if (saveTeam(members, fmtFor(a), movesFor(p0.key), st.editTeam.name + " (2)")) render();
    });
    go.className = "ghost";
    actions.append(saveAs, go, save);
  } else {
    actions.append(btn("ghost", "Cerrar", () => $("assistant").close()), go);
  }
  sheet.appendChild(actions);
}

const maxFor = (a, p) => p.max(fmtFor(a));
function trimPicks() {
  const a = action();
  for (const p of a.picks) st.picks[p.key] = (st.picks[p.key] || []).slice(0, maxFor(a, p));
}
function validate(a) {
  for (const p of a.picks) {
    if ((st.picks[p.key] || []).length < p.min) return `Falta elegir: ${p.label} (mínimo ${p.min}).`;
  }
  return "";
}

// Buscador con sugerencias. replaceIdx = posición a sustituir (o null para añadir al final).
function searchBox(a, p, chosen, replaceIdx) {
  const qkey = p.key + (replaceIdx == null ? "" : ":" + replaceIdx);
  const wrap = el("div", "search-wrap");
  const input = el("input", "search");
  input.type = "search";
  input.placeholder = replaceIdx == null ? "Escribe para buscar (en inglés)…" : `Buscar reemplazo de ${pretty(chosen[replaceIdx])}…`;
  input.autocomplete = "off";
  input.dataset.pick = p.key;
  if (replaceIdx != null) input.dataset.replace = String(replaceIdx);
  input.value = st.query[qkey] || "";   // lo escrito sobrevive a cada redibujado
  const list = el("div", "sugg");
  let seq = 0;
  const refresh = async () => {
    const mine = ++seq;
    const all = await loadSpecies(fmtFor(a));
    if (mine !== seq) return;              // llegó una búsqueda más reciente
    const q = norm(input.value);
    const others = chosen.filter((_, j) => j !== replaceIdx);
    const taken = new Set(others);
    // En Play! Pokémon no se repite número de Pokédex
    const dexOf = new Map(all.map((x) => [x[0], x[4]]));
    const takenDex = isPP(fmtFor(a)) ? new Set(others.map((id) => dexOf.get(id)).filter((d) => d != null)) : new Set();
    const hits = [];
    for (const s of all) {
      if (taken.has(s[0]) || takenDex.has(s[4]) || (replaceIdx != null && s[0] === chosen[replaceIdx])) continue;
      if (!q || norm(s[1]).includes(q) || norm(s[0]).includes(q)) hits.push(s);
      if (hits.length >= 8) break;
    }
    list.innerHTML = "";
    if (!q) list.appendChild(el("span", "hint", "Más usados según PvPoke:"));
    for (const [id, name, rank, types] of hits) {
      const b = btn("sugg-btn", null, () => {
        if (replaceIdx == null) chosen.push(id);
        else {
          delete movesFor(p.key)[chosen[replaceIdx]];   // el reemplazo empieza con el set de PvPoke
          chosen[replaceIdx] = id;
          st.replacing = null;
        }
        st.query[qkey] = "";
        render();
      });
      b.append(el("span", null, name), el("small", null, `#${rank} · ${types}`));
      list.appendChild(b);
    }
    if (!hits.length) list.appendChild(el("span", "hint", "Sin resultados en este formato."));
  };
  input.oninput = () => { st.query[qkey] = input.value; refresh(); };
  wrap.append(input, list);
  refresh();
  return wrap;
}

function picker(a, p) {
  const box = el("div", "picker");
  const max = maxFor(a, p);
  const chosen = st.picks[p.key] || (st.picks[p.key] = []);
  box.appendChild(el("label", null, `${p.label} (${chosen.length}/${max})`));
  if (chosen.length >= 2 && !p.single && !st.editTeam) {
    box.appendChild(el("p", "hint", "⇄ cambia un Pokémon por otro en su lugar · ✎ sus ataques · ✕ lo quita."));
  }
  chosen.forEach((id, i) => {
    box.appendChild(memberCard(a, p, chosen, id, i));
    if (st.replacing && st.replacing.key === p.key && st.replacing.index === i) box.appendChild(searchBox(a, p, chosen, i));
  });
  if (p.saved && !st.editTeam) box.appendChild(savedRow(a, p, chosen, max));
  if (chosen.length < max && !st.replacing) box.appendChild(searchBox(a, p, chosen, null));
  return box;
}

// Tarjeta de un Pokémon elegido: nombre, ataques (editables) y quitar
function memberCard(a, p, chosen, id, i) {
  const card = el("div", "member");
  const head = el("div", "member-head");
  head.appendChild(el("strong", null, pretty(id)));
  const movesLine = el("span", "member-moves", "…");
  if (!p.noMoves) head.appendChild(movesLine);
  const tools = el("span", "member-tools");
  const key = p.key + ":" + id;
  if (!p.noMoves) {
    const open = st.editing === key || st.editing === "all";
    tools.appendChild(btn("mini" + (open ? " on" : ""), "✎ ataques", () => {
      st.editing = open ? null : key; render();
    }));
  }
  const replacingMe = st.replacing && st.replacing.key === p.key && st.replacing.index === i;
  tools.appendChild(btn("mini" + (replacingMe ? " on" : ""), "⇄", () => {
    st.replacing = replacingMe ? null : { key: p.key, index: i }; render();
    if (!replacingMe) requestAnimationFrame(() => sheet.querySelector(`input[data-replace="${i}"]`)?.scrollIntoView({ block: "center" }));
  }));
  tools.appendChild(btn("mini", "✕", () => {
    chosen.splice(i, 1); delete movesFor(p.key)[id]; if (st.editing === key) st.editing = null;
    st.replacing = null; render();
  }));
  head.appendChild(tools);
  card.appendChild(head);
  if (p.noMoves) return card;

  const fmt = fmtFor(a);
  const mine = movesFor(p.key);
  loadMoves(fmt, id).then((mv) => {
    const cur = mine[id] || mv.default;
    const nm = (mid) => (mv.fast.concat(mv.charged).find((m) => m.id === mid) || { name: mid }).name;
    movesLine.textContent = `${nm(cur.fast)} | ${cur.charged.filter(Boolean).map(nm).join(", ")}` + (isCustom(mine, fmt, id) ? " (tuyo)" : " (PvPoke)")
      + (mv.charged.length === 1 ? " · solo puede aprender 1 cargado" : "");
    if (st.editing !== key && st.editing !== "all") return;
    const ed = el("div", "move-editor");
    const mk = (label, list, value, allowNone, onchange) => {
      const w = el("label", "move-row");
      w.appendChild(el("span", null, label));
      const s = el("select");
      if (allowNone) s.appendChild(new Option("— ninguno —", ""));
      for (const m of list) s.appendChild(new Option(`${m.elite ? "★ " : ""}${m.name} · ${m.type} · ${m.detail}`, m.id, false, m.id === value));
      s.value = value || "";
      s.onchange = () => onchange(s.value);
      w.appendChild(s);
      return w;
    };
    const set = (fast, c1, c2) => {
      const d = mv.default;
      const charged = [c1, c2].filter(Boolean);
      const isDefault = fast === d.fast && charged.join() === d.charged.join();
      if (isDefault) delete mine[id]; else mine[id] = { fast, charged };
      render();
    };
    ed.appendChild(mk("Rápido", mv.fast, cur.fast, false, (v) => set(v, cur.charged[0], cur.charged[1])));
    ed.appendChild(mk("Cargado 1", mv.charged, cur.charged[0], false, (v) => set(cur.fast, v, cur.charged[1] === v ? "" : cur.charged[1])));
    if (mv.charged.length > 1) {
      ed.appendChild(mk("Cargado 2", mv.charged.filter((m) => m.id !== cur.charged[0]), cur.charged[1], true, (v) => set(cur.fast, cur.charged[0], v)));
    } else {
      ed.appendChild(el("p", "hint", `${mv.name} solo puede aprender un ataque cargado en el juego.`));
    }
    const foot = el("div", "chips-row");
    foot.appendChild(el("span", "hint", "★ = ataque élite (MT élite o evento)."));
    if (isCustom(mine, fmt, id)) foot.appendChild(btn("mini", "Restablecer set de PvPoke", () => { delete mine[id]; render(); }));
    ed.appendChild(foot);
    card.appendChild(ed);
  }).catch((e) => { movesLine.textContent = "(sin datos de ataques)"; console.warn(e); });
  return card;
}

function savedRow(a, p, chosen, max) {
  const r = el("div", "chips-row saved");
  for (const t of savedTeams()) {
    const b = btn("chip small", `📁 ${t.name}`, () => {
      st.picks[p.key] = t.members.slice(0, max);
      st.pickMoves[p.key] = clone(t.moves);       // los ataques de ese equipo, no los de otro
      render();
    });
    b.title = "Cargar equipo guardado (mantén pulsado para borrar)";
    b.oncontextmenu = (e) => {
      e.preventDefault();
      if (confirm(`¿Borrar el equipo guardado «${t.name}»?`)) { storeTeams(savedTeams().filter((x) => x.name !== t.name)); render(); }
    };
    r.appendChild(b);
  }
  if (chosen.length >= 2) r.appendChild(btn("chip small", "💾 Guardar", () => { if (saveTeam(chosen, fmtFor(a), movesFor(p.key))) render(); }));
  return r;
}

// ---------- ejecutar ----------
async function runTool(summary, tool, args) {
  if (busy || !pythonReady) return;
  busy = true; updateSendState();
  addMsg("me", summary);
  const typing = addTyping();
  try {
    const r = await rpc("run_tool", tool, JSON.stringify(args));
    typing.remove();
    const msg = addMsg("cmd", r.reply, `${r.seconds} s`);
    if (r.teams && r.teams.length) {
      msg.appendChild(followups(r.teams, args));
      setMsgTeams(msg, r.teams);   // se guardan con la conversación para volver a dibujar los botones
    }
  } catch (err) {
    typing.remove();
    addMsg("error", humanError(err.message));
  } finally {
    busy = false; updateSendState();
  }
}

function run() {
  const a = action();
  const fmt = fmtFor(a);
  const args = {};
  for (const p of a.picks) {
    const v = st.picks[p.key] || [];
    if (p.noMoves) args[p.key] = v[0];
    else args[p.key] = p.single ? spec(p.key, v[0]) : v.map((id) => spec(p.key, id));
  }
  args.format = fmt;
  if (a.shields && st.shields !== "all") {
    const [x, y] = st.shields.split("-").map(Number);
    args.shields_a = x; args.shields_b = y;
  }
  if (a.top) { args.category = st.role; args.n = st.n; }
  Object.assign(args, a.extra ? a.extra(a) : {});

  const names = a.picks.map((p) => (st.picks[p.key] || []).map((id) => pretty(id) + (!p.noMoves && isCustom(st.pickMoves[p.key], fmt, id) ? "*" : "")).join(", ")).filter(Boolean);
  let summary = `${a.icon} ${a.label}${a.modes && st.buildMode === "pool" ? " (solo con mis Pokémon)" : ""} · ${fmtLabel(fmt)}`;
  if (names.length) summary += " · " + names.join(a.id === "sim" ? " vs " : " | ");
  if (a.shields) summary += ` · escudos ${st.shields === "all" ? "0-0, 1-1, 2-2" : st.shields}`;
  if (a.top) summary += ` · ${ROLES.find((r) => r[0] === st.role)[1]} · top ${st.n}`;
  if (names.some((n) => n.includes("*"))) summary += " · (* ataques elegidos por ti)";
  $("assistant").close();
  runTool(summary, a.tool, args);
}

// Ejecuta una acción sobre un equipo concreto (botones de seguimiento y menú lateral)
function runOnTeam(actionId, members, format, label, movesMap, mode = "base") {
  const a = action(actionId);
  if (a.modes) st.buildMode = mode;
  const key = a.picks[0].key;
  let fmt = a.onlyPP && !isPP(format) ? "pp-championship" : format;
  if (a.onlyGBL && isPP(fmt)) fmt = "gbl-great";       // con mis Pokémon: equipos de GBL
  const args = { [key]: members.map((id) => specWith(movesMap, id)), format: fmt };
  Object.assign(args, a.extra ? a.extra(a) : {});
  const how = a.modes && mode === "pool" ? " (solo con estos)" : "";
  runTool(`${a.icon} ${a.label}${how} · ${fmtLabel(fmt)} · ${label ? label + ": " : ""}${members.map(pretty).join(", ")}`, a.tool, args);
}

// Botones bajo cada resultado para seguir trabajando con los equipos que aparecen en él
function followups(teams, args) {
  const box = el("div", "followups");
  const row = (t) => {
    const r = el("div", "fu-row");
    const lab = el("span", "fu-label", t.label);
    r.appendChild(lab);
    r.appendChild(el("span", "fu-members", t.members.map(pretty).join(", ")));
    const size = t.members.length;
    r.appendChild(btn("mini", "💾 Guardar", (e) => {
      if (saveTeam(t.members, t.format, t.moves, t.label)) { e.target.textContent = "✓ Guardado"; e.target.disabled = true; }
    }));
    if (size >= 1) r.appendChild(btn("mini", "📊 Analizar", () => runOnTeam("team", t.members, t.format, t.label, t.moves)));
    if (size >= 2) r.appendChild(btn("mini", "⚖️ Fortalezas", () => runOnTeam("report", t.members, t.format, t.label, t.moves)));
    if (size >= 2) r.appendChild(btn("mini", "🔁 ¿Cambio?", () => runOnTeam("improve", t.members, t.format, t.label, t.moves)));
    if (size >= 4 || isPP(t.format)) r.appendChild(btn("mini", "🧩 Equipos GBL con estos", () => runOnTeam("build", t.members, t.format, t.label, t.moves, "pool")));
    r.appendChild(btn("mini", "✎ Ataques / Guardar", () => openWith("team", t.format, t.members, true, t.moves)));
    return r;
  };
  // Los 5 primeros a la vista; el resto (todos, sin límite) dentro de un desplegable para no llenar la pantalla
  teams.slice(0, 5).forEach((t) => box.appendChild(row(t)));
  if (teams.length > 5) {
    const more = el("details", "fu-more");
    more.appendChild(el("summary", null, `Ver botones de los otros ${teams.length - 5} (${teams[5].label} a ${teams[teams.length - 1].label})`));
    teams.slice(5).forEach((t) => more.appendChild(row(t)));
    box.appendChild(more);
  }
  return box;
}

function openWith(actionId, format, members, editAll = false, movesMap = null, teamName = null) {
  const a = action(actionId);
  st.action = actionId;
  if (format && !a.fixedFormat) st.format = format;
  if (a.picks[0]) {
    st.picks[a.picks[0].key] = members.slice(0, a.picks[0].max(fmtFor(a)));
    st.pickMoves[a.picks[0].key] = clone(movesMap);
  }
  // con 6 Pokémon los editores desplegados ocupan demasiado: se abren de a uno con ✎
  st.editing = editAll && members.length <= 3 ? "all" : null;
  st.saveHint = editAll && !teamName;
  st.editTeam = teamName ? { name: teamName, saved: false } : null;
  st.replacing = null;
  openAssistant();
}

async function openAssistant(actionId) {
  if (actionId) {
    const [id, mode] = String(actionId).split(":");   // "build:pool" abre Armar equipo con «solo con mis Pokémon»
    st.action = id; st.editing = null; st.saveHint = false; st.editTeam = null; st.replacing = null;
    if (id === "build") st.buildMode = mode === "pool" ? "pool" : "base";
  }
  const a = action();
  if (a.onlyPP && !isPP(st.format)) st.format = "pp-championship";
  if (a.onlyGBL && isPP(st.format)) st.format = "gbl-great";
  if (!otherFormats && pythonReady) {
    try { otherFormats = (await rpc("formats")).filter((f) => f.key.includes(":") && f.rankingsPublic !== false); }
    catch { otherFormats = []; }
  }
  closeDrawer();
  render();
  if (!$("assistant").open) $("assistant").showModal();
  // Solo se vuelve a dibujar si faltaban nombres de Pokémon ya elegidos (p. ej. tras cargar un equipo guardado)
  const missing = () => a.picks.some((p) => (st.picks[p.key] || []).some((id) => !nameOf.has(id)));
  if (pythonReady && missing()) loadSpecies(fmtFor(a)).then(() => { if ($("assistant").open && missing() === false) render(); }).catch(() => {});
}

// ---------- menú lateral ----------
const drawer = $("drawer");
function closeDrawer() { if (drawer.open) drawer.close(); }
function renderDrawer() {
  const body = $("drawer-body");
  body.innerHTML = "";
  const top = el("div", "drawer-top");
  top.append(el("h2", null, "Menú"), btn("mini", "✕", closeDrawer));
  body.appendChild(top);

  body.appendChild(el("h3", null, "Acciones"));
  const grid = el("div", "drawer-grid");
  for (const a of ACTIONS) grid.appendChild(btn("drawer-btn", `${a.icon} ${a.label}`, () => openAssistant(a.id)));
  body.appendChild(grid);

  body.appendChild(el("h3", null, "Mis equipos"));
  const teams = savedTeams();
  if (!teams.length) body.appendChild(el("p", "hint", "Aún no hay equipos guardados. Usa 💾 en el asistente o bajo un resultado."));
  for (const t of teams) {
    const card = el("details", "team-card");
    const sum = el("summary");
    sum.append(el("strong", null, t.name), el("small", null, ` · ${fmtLabel(t.format || "gbl-great")} · ${t.members.map(pretty).join(", ")}`));
    card.appendChild(sum);
    // ataques propios de este equipo
    const mvName = (mid) => String(mid).toLowerCase().split("_").map((w) => w.charAt(0).toUpperCase() + w.slice(1)).join(" ");
    const sets = el("div", "team-sets");
    for (const id of t.members) {
      const m = (t.moves || {})[id];
      sets.appendChild(el("div", null, `${pretty(id)}: ${m ? `${mvName(m.fast)} | ${m.charged.map(mvName).join(", ")}` : "set de PvPoke"}`));
    }
    card.appendChild(sets);
    const acts = el("div", "chips-row");
    const run1 = (id) => () => { closeDrawer(); runOnTeam(id, t.members, t.format || "gbl-great", t.name, t.moves); };
    acts.appendChild(btn("mini", "📊 Analizar", run1("team")));
    if (t.members.length >= 2) acts.appendChild(btn("mini", "⚖️ Fortalezas", run1("report")));
    if (t.members.length >= 2) acts.appendChild(btn("mini", "🔁 ¿Cambio?", run1("improve")));
    if (t.members.length < teamSize(t.format || "gbl-great")) acts.appendChild(btn("mini", "🧩 Completar", run1("build")));
    if (t.members.length >= 3) acts.appendChild(btn("mini", "🧩 Equipos GBL con estos", () => {
      closeDrawer(); runOnTeam("build", t.members, t.format || "gbl-great", t.name, t.moves, "pool");
    }));
    if (t.members.length >= 3) acts.appendChild(btn("mini", "🃏 Qué 3 llevar", () => {
      st.picks.my_team = t.members.slice(0, 6);
      st.pickMoves.my_team = clone(t.moves);
      openAssistant("preview");
    }));
    acts.appendChild(btn("mini", "✎ Editar (Pokémon y ataques)", () => openWith("team", t.format || "gbl-great", t.members, true, t.moves, t.name)));
    acts.appendChild(btn("mini danger-text", "🗑 Borrar", () => {
      if (confirm(`¿Borrar «${t.name}»?`)) { storeTeams(savedTeams().filter((x) => x.name !== t.name)); renderDrawer(); }
    }));
    card.appendChild(acts);
    body.appendChild(card);
  }

  body.appendChild(el("h3", null, "Conversaciones anteriores"));
  const convs = window.convApi.archivedConvs();
  if (!convs.length) body.appendChild(el("p", "hint", "Al tocar «+» la conversación actual se guarda aquí (hasta 15)."));
  for (const c of convs) {
    const rowc = el("div", "conv-row");
    const when = new Date(c.archived || c.started).toLocaleString("es", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
    const open = btn("conv-open", null, () => { closeDrawer(); window.convApi.restoreConv(c.id); });
    open.append(el("span", null, c.title), el("small", null, `${when} · ${c.msgs.length} mensajes`));
    rowc.append(open, btn("mini danger-text", "🗑", () => {
      if (confirm(`¿Borrar la conversación «${c.title}»?`)) { window.convApi.deleteArchived(c.id); renderDrawer(); }
    }));
    body.appendChild(rowc);
  }

  body.appendChild(el("h3", null, "General"));
  const gen = el("div", "drawer-grid");
  gen.appendChild(btn("drawer-btn", "❓ Ayuda", () => { closeDrawer(); showHelp(); }));
  gen.appendChild(btn("drawer-btn", "⚙️ Ajustes", () => { closeDrawer(); $("btn-settings").click(); }));
  gen.appendChild(btn("drawer-btn", "🗨️ Nueva conversación", () => { closeDrawer(); window.convApi.startNewConv(); }));
  if (typeof SUPPORT_URL === "string" && SUPPORT_URL) {
    gen.appendChild(btn("drawer-btn", "♥ Apoyar el proyecto", () => window.open(SUPPORT_URL, "_blank", "noopener")));
  }
  body.appendChild(gen);
}
function openDrawer() { renderDrawer(); drawer.showModal(); }

const HELP_MD = `### Cómo usar el Coach PvP
**Botones** (modo gratis, sin cuentas):
- **☰ Menú** (arriba): todas las acciones, tus equipos guardados con acciones rápidas, ayuda y ajustes.
- **▦** junto al cuadro de texto, o los botones de abajo: abren el **asistente**. Eliges acción, formato y Pokémon tocando; con **✎ ataques** cambias el rápido y los cargados (★ = élite).
- En cada Pokémon elegido: **⇄** lo cambia por otro en el mismo lugar, **✎** sus ataques, **✕** lo quita.
- **＋ (arriba)** empieza una conversación nueva; la actual **no se borra**: queda en ☰ → **Conversaciones anteriores** (y puedes deshacer al instante). La conversación también se conserva al cerrar la app.
- **Editar un equipo guardado**: ☰ → Mis equipos → el equipo → **✎ Editar (Pokémon y ataques)**; cambias lo que quieras y tocas **💾 Guardar cambios** (o «Como nuevo…» para guardar una copia).
- Bajo cada resultado aparecen botones para **seguir trabajando** con ese equipo: guardar, analizar, fortalezas, ¿a quién cambio?, practicar en GBL o editar.

**Acciones**
- 🧩 **Armar equipo**: desde 1-2 Pokémon (GBL) o hasta 5 (Play! Pokémon), equipos completos con roles. En **GBL** se ordenan de mayor a menor **puntuación**, y los que comparten **cambio seguro y cierre** cuentan como un solo equipo (se listan los otros leads posibles). En **Play! Pokémon** se ordenan por **cobertura**.
- 📊 **Analizar** · ⚖️ **Fortalezas y debilidades** · 🔁 **¿A quién cambio?** (aporte de cada miembro y sustitutos).
- ⚔️ **Combate 1 vs 1** con escudos · 🎯 **Counters** · 📄 **Ficha** · 🏆 **Ranking** por rol.
- 🃏 **Qué 3 llevar** (Play! Pokémon, con la lista rival).
- 🧩 **Armar equipo → «Solo con mis Pokémon»**: con tus Pokémon (p. ej. tu equipo de torneo) arma los mejores equipos de 3 para GBL usando solo esos (antes «Practicar en GBL»).

**Cómo leer los números**
- **Rating** 0-1000 de un combate: más de 500 = gana.
- **Puntuación de equipo** (0-1000, 500 = empate): media ponderada del mejor rating del equipo contra cada rival del meta. Es el orden de los equipos propuestos.
- **Cobertura**: parte del meta (ponderada por PvPoke) a la que al menos un miembro gana; **doble**: al menos dos.
- **Roles**: lead, switch y closer según las puntuaciones de rol de PvPoke.

**También puedes escribir**, por ejemplo: «arma un equipo con Medicham», «fortalezas y debilidades de Medicham, Azumarill, Registeel».

**Límites**: rankings y sets de ataques vienen de PvPoke (simulación, no uso real); los combates son de un simulador propio aproximado (~90 % de acuerdo con PvPoke en sus enfrentamientos publicados).`;

function showHelp() { addMsg("ai", HELP_MD); }

$("btn-assistant").onclick = () => openAssistant();
$("btn-menu").onclick = openDrawer;
$("assistant").addEventListener("click", (e) => { if (e.target === $("assistant")) $("assistant").close(); });
drawer.addEventListener("click", (e) => { if (e.target === drawer) closeDrawer(); });
window.openAssistant = openAssistant;
window.renderFollowups = (teams) => followups(teams);
window.showHelp = showHelp;
