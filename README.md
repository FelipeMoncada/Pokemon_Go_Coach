# Pokémon GO PvP Coach

Chatbot de entrenamiento para el PvP de Pokémon GO, en dos formatos:

- **GO Battle League (GBL)**: equipos de 3; Liga Super Ball, Ultra Ball, Master Ball y copas temporales.
- **Play! Pokémon**: equipo registrado de hasta 6, se eligen 3 por juego y las listas del rival son visibles.

Construye y analiza equipos, simula enfrentamientos y consulta rankings que se actualizan solos desde los
datos públicos de [PvPoke](https://github.com/pvpoke/pvpoke). La IA (Gemini, API de Google) solo **conversa**.
Todos los números (rankings, daños, resultados) los calcula código determinista mediante *function calling*,
de modo que el modelo no los inventa.

## Arquitectura

```
usuario ──► CLI / web ──► CoachAgent (Gemini REST, function calling)
                               │  (sin clave: modo de comandos)
                               ▼
                         Toolbox (tools.py) ── herramientas deterministas
                               │
     ┌─────────────────────────┼──────────────────────────┐
     ▼                         ▼                          ▼
gamemaster.py             battle.py                  analysis.py
especies, ataques,        simulador 1v1 por          formatos, meta, análisis de equipo,
tipos, PC/IV, filtros     turnos (ratings 0-1000)    sugerencias, counters, team preview
de copas
     ▲
data.py ── descarga y caché de src/data de PvPoke (gamemaster + rankings), TTL 24 h
```

| Herramienta | Qué hace |
|---|---|
| `top_rankings` | Top de PvPoke por formato y rol (overall, leads, closers, switches, chargers, attackers, consistency) |
| `pokemon_info` | Tipos, estadísticas, ataques (élite marcados), debilidades, legalidad y ranking en el formato |
| `move_info`, `type_effectiveness` | Datos PvP de un ataque; multiplicador de tipos |
| `simulate_battle` | 1v1 en escenarios 0-0, 1-1 y 2-2 de escudos, o uno concreto, con registro opcional |
| `analyze_team` | Cobertura del meta, amenazas, perfil de tipos, legalidad; con 6 Pokémon, los mejores tríos |
| `suggest_team_members` | Candidatos del ranking ordenados según cuánto mejoran la cobertura del equipo |
| `find_counters` | Mejores respuestas del meta a un Pokémon |
| `team_preview` | Play! Pokémon: qué 3 llevar frente a la lista de 6 del rival |

Formatos: `gbl-great`, `gbl-ultra`, `gbl-master`, `pp-championship`, `pp-laic2027`, y cualquier copa
del gamemaster de PvPoke como `copa:pc` (p. ej. `mountain:1500`). `python -m pogo_coach cmd /formatos` los lista.

## Instalación

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env              # y pega tu GEMINI_API_KEY
python -m pogo_coach update       # descarga gamemaster y rankings actuales
```

La clave se obtiene gratis en Google AI Studio (https://aistudio.google.com/apikey). El nivel gratuito tiene
límites de peticiones por minuto y por día que varían según el modelo; los vigentes se consultan en AI Studio.
Una sola respuesta del coach puede gastar varias peticiones (una por cada ronda de herramientas).
`python -m pogo_coach models` lista los modelos disponibles para tu clave; el modelo se elige con `GEMINI_MODEL`.

## Uso

```bash
python -m pogo_coach chat -v      # chat en terminal (-v muestra las herramientas usadas)
python -m pogo_coach serve        # interfaz web en http://127.0.0.1:8000 (uso local: no tiene autenticación)
python -m pogo_coach cmd /equipo gbl-great Medicham, Azumarill, Registeel
python -m pogo_coach cmd "/preview pp-championship Medicham, Azumarill, Registeel, Lickitung, Stunfisk Galarian, Altaria | Melmetal, Clefable, Cramorant, Quagsire, Florges, Corsola Galarian"
```

Sin `GEMINI_API_KEY` el chat y la web pasan al **modo de comandos** (`/ayuda`). Para fijar ataques se usa
`Nombre:RAPIDO/CARGADO1/CARGADO2`, con ids en inglés. En el modo de comandos los nombres de especie aceptan
alias en español ("oscuro", "de Galar"), pero los ataques deben ir en inglés. Con IA, el modelo traduce.

**Modo gratis (sin IA).** Sin ninguna clave, el coach entiende preguntas en español con reglas explícitas
(`pogo_coach/nlu.py`): reconoce Pokémon (nombres exactos; alias «oscuro», «de Galar»; erratas solo en listas
con comas), formato, intención (ranking, ficha, combate, counters, análisis, sugerencia, qué 3 llevar) y
escudos. Siempre muestra qué entendió y no responde con datos parciales si no reconoce un nombre.

**Proveedores de IA** (opcionales, para explicaciones libres; la clave la pone cada usuario en ⚙ y queda solo
en su teléfono). Todos se llaman directamente desde el navegador (CORS verificado el 14-dic-2026):

| Proveedor | Clave `provider` | Formato | Modelo por defecto |
|---|---|---|---|
| Google Gemini | `gemini` | generateContent | `gemini-flash-latest` |
| Anthropic (Claude) | `anthropic` | Messages API (`tool_use`/`tool_result`), con `fallbacks: "default"` en los modelos que lo admiten | `claude-opus-5-5` |
| Groq, OpenRouter, OpenAI, Mistral, DeepSeek, xAI, Cerebras, Together | `groq`, `openrouter`, `openai`, `mistral`, `deepseek`, `xai`, `cerebras`, `together` | compatible con OpenAI | varía; vacío = elegir con «Cargar» |
| Cualquier otro compatible con OpenAI | `custom` + URL base (https) | compatible con OpenAI | el que se escriba |

- Claude se llama por HTTP directo y no con el SDK oficial `anthropic`: el coach corre en Pyodide dentro del
  navegador, donde el SDK no funciona. Se usa la cabecera `anthropic-dangerous-direct-browser-access`.
- Si un modelo rechaza `temperature` (algunos de razonamiento), se reintenta una vez sin ella.
- Los catálogos y precios cambian: «Cargar» lista los modelos vigentes de la clave (en OpenRouter, solo los
  gratuitos que admiten herramientas) y «✎ Escribir otro id…» permite cualquier id.
- Planes gratuitos conocidos: Groq, OpenRouter (modelos «:free») y Gemini. El resto suele requerir saldo.
- Modelos pequeños o gratuitos pueden usar mal las herramientas; el modo gratis es determinista.
- CLI/servidor: `LLM_PROVIDER=anthropic ANTHROPIC_API_KEY=… python -m pogo_coach chat` (o `OPENAI_API_KEY`,
  `MISTRAL_API_KEY`…; `LLM_MODEL`; para `custom`, `LLM_BASE_URL` y `CUSTOM_API_KEY`).

Ejemplos de preguntas al chat:
- "Tengo Medicham y Azumarill para Super Ball, ¿qué tercero me conviene?"
- "¿Qué gana mi Registeel con 1 escudo contra Clefable?"
- "Para un torneo Play! Pokémon, analiza este equipo de 6: …"
- "Mi rival registró Melmetal, Clefable, Cramorant, Quagsire, Florges y Corsola de Galar; ¿qué 3 llevo?"

## En el teléfono (Android)

`webapp/` es una web app instalable (PWA) que ejecuta el mismo código Python **dentro del navegador** con
[Pyodide](https://pyodide.org) (Python compilado a WebAssembly), en un Web Worker. No hay servidor:
- los datos de PvPoke se descargan desde el teléfono y se guardan en IndexedDB (se refrescan cada 24 h);
- la clave de Gemini se guarda solo en el navegador del teléfono y se envía únicamente a Google;
- tras la primera carga funciona sin conexión (salvo el chat con IA, que necesita a Gemini).

Construcción: `python scripts/build_webapp.py` genera `dist/webapp/`, una carpeta estática que se publica en
cualquier hosting **HTTPS** (requisito del navegador para instalar la app y usar el service worker).
El workflow `.github/workflows/webapp.yml` la construye en cada push y la publica en GitHub Pages
(Settings → Pages → Source: «GitHub Actions»): https://felipemoncada.github.io/Pokemon_Go_Coach/

Instalación en Android: abrir la URL en Chrome → menú ⋮ → «Instalar app» (o «Agregar a pantalla de inicio»)
→ abrir desde el icono → ⚙ Ajustes → pegar la clave de Gemini → «Cargar» para elegir modelo → Guardar.

Detalles verificados en Chromium con un Pixel 7 emulado (no en un teléfono real):
- arranque 2,9 s la primera vez en un equipo de escritorio con buena conexión (descarga ~10 MB de Python
  y ~3 MB de datos); 1,7 s en las siguientes, sin volver a pedir datos a GitHub; también arranca sin conexión;
- la operación más pesada (`/sugerir` en Super Ball: 80 candidatos × 50 rivales × 3 escenarios) tarda
  2,0 s en el navegador frente a 1,2 s en CPython. En un teléfono será más lento; cada respuesta
  muestra su tiempo;
- Pyodide 314 debe cargarse como módulo (`pyodide.mjs`): con `importScripts()` en un worker clásico falla
  en Chromium.

## Asistente con botones (modo gratis)

En la app, los accesos rápidos y el botón ▦ abren un asistente en el que todo se elige con toques:
- **Acción:** armar equipo (origen «desde Pokémon base» o «solo con mis Pokémon»), analizar, fortalezas y
  debilidades, sustituir, combate, counters, ficha, qué 3 llevar o ranking.
- **Formato** y **Pokémon:** un buscador muestra primero los más usados según PvPoke y filtra al escribir.
- **Extras:** escudos para los combates; rol y tamaño para los rankings.
- **Equipos guardados:** 💾 guarda el equipo en el teléfono (`localStorage`) y 📁 lo carga; mantener pulsado
  📁 lo borra.

- **✎ ataques** en cada Pokémon elegido: rápido y dos cargados, con tipo, daño y energía; ★ marca los
  ataques élite. Sin cambios se usa el set de PvPoke.
- **⇄ en cada Pokémon elegido** lo cambia por otro en el mismo lugar (en Play! Pokémon el buscador oculta los
  que repetirían número de Pokédex).
- **Editar un equipo guardado** (☰ → Mis equipos → «✎ Editar (Pokémon y ataques)»): cambiar, quitar o añadir
  Pokémon y ataques, y «💾 Guardar cambios» sobre el mismo equipo o «Como nuevo…» para una copia. Al editar no
  se ofrecen formatos donde el equipo no cabe (un equipo de 6 no se recorta a 3).
- **Cada equipo tiene sus propios ataques:** se guardan con el equipo, explícitos para todos sus miembros (el set
  de PvPoke vigente al guardar si no se cambió), y no afectan a otros equipos aunque compartan especie. Los
  resultados devuelven los ataques exactos de cada equipo, de modo que los botones de seguimiento los conservan.
- **☰ Menú** lateral: todas las acciones, «Mis equipos» con acciones directas sobre cada uno (analizar,
  fortalezas, ¿a quién cambio?, completar, practicar en GBL, qué 3 llevar, editar, borrar), ayuda y ajustes.
- **Botones bajo cada resultado (para todos los equipos o tríos propuestos; desde el 6.º, en un desplegable):** guardar, analizar, fortalezas, ¿cambio?, practicar en GBL o «✎ Ataques /
  Guardar» (abre el equipo con los selectores de ataques desplegados para ajustarlos y guardarlo).
- **Cantidad:** «Armar equipo» propone 3, 5, 10 o 20 alternativas en ambos orígenes; con «solo con mis Pokémon»
  el máximo real es el número de equipos distintos (con 6 Pokémon, 20 combinaciones de 3 antes de agrupar).
- Todos los resultados muestran el set completo de cada miembro (rápido y dos cargados). Algunas especies solo
  pueden aprender un cargado en el juego (en Super Ball: Pyukumuku, Mirror Coat; y Unown), y se avisa.

El asistente llama directamente a las herramientas (`browser.run_tool`), sin pasar por el intérprete de texto.

## Conversaciones

- La conversación actual se guarda en el teléfono (`localStorage`) y sigue ahí al cerrar y reabrir la app, con
  sus botones de seguimiento.
- «＋» empieza una conversación nueva **sin borrar la anterior**: la archiva (con «↶ Deshacer» al instante) y
  quedan las últimas 15 en ☰ → Conversaciones anteriores, desde donde se abren o borran. Abrir una archivada
  archiva a su vez la actual. Si el almacenamiento se llena, se descartan primero las archivadas más antiguas.
- Con IA, una conversación recuperada se ve completa pero el modelo no recuerda su contexto.

## Construcción y corrección de equipos (`pogo_coach/teambuilder.py`)

| Función | Qué hace | Ejemplo en el modo gratis |
|---|---|---|
| `build_team` | Única función para armar equipos. Con `seeds` (Pokémon base) completa el equipo (3 en GBL, 6 en Play! Pokémon) con el ranking de PvPoke; con `pool` (solo tus Pokémon, 3 a 12) arma los mejores equipos de 3 de GBL usando solo esos. Hasta 20 alternativas. Reemplaza a «siguiente miembro» y «practicar en GBL» | «arma un equipo con Medicham», «¿qué tercero me conviene?», «arma equipos solo con mis Pokémon: …» |
| `improve_team` | Aporte de cada miembro (cuánto empeora el equipo sin él) y mejores sustitutos | «¿a quién sustituyo en Medicham, Azumarill, Registeel?» |
| `team_report` | Fortalezas y debilidades, cada una con su dato | «fortalezas y debilidades de …» |

Criterios (discutibles, por eso explícitos):
- **Candidatos y rivales:** salen del ranking de PvPoke del formato, con el set de ataques que PvPoke recomienda.
  Los rivales pesan según su puntuación de PvPoke.
- **Orden y objetivo, según el formato:** en **GBL** de mayor a menor **puntuación de equipo** (media ponderada
  del mejor rating del equipo contra cada rival del meta, 0-1000), con la cobertura de desempate. En **Play!
  Pokémon** primero la **cobertura** (≥1 miembro gana), luego la doble, la triple y la puntuación: con listas
  abiertas y 3 de 6 por juego importa tener respuesta para cada rival.
- **En GBL, el cambio seguro y el cierre definen el equipo:** se eligen por cobertura (cubren lo que pierde el lead),
  así que dos propuestas con el mismo switch y closer cuentan como una. Se muestra la de mayor puntuación y los
  otros leads posibles con su puntuación. Vale para los dos orígenes de «Armar equipo» (con 6 Pokémon propios,
  de las 20 combinaciones de 3 quedan los equipos distintos). La agrupación usa los roles asignados.
- **Roles de GBL:** lead, switch y closer se asignan según las puntuaciones de rol de PvPoke.
- **Pokédex:** nunca se repite un número.
- **Búsqueda:** es exhaustiva cuando caben pocas combinaciones (por ejemplo, GBL con 1-2 Pokémon base). Si no, se usa
  búsqueda en haz con mejora local, que no garantiza el óptimo.
- **Sustitución recomendada:** con el mismo orden del formato (puntuación en GBL, cobertura en Play! Pokémon); se
  muestran los tres cambios.
- **Efecto del orden por puntuación:** favorece compañeros que ganan con margen a muchos rivales, por lo que varias
  alternativas pueden repetir un mismo Pokémon. El simulador no modela algunos cambios de forma (p. ej. Morpeko),
  que podrían estar sobrevalorados.
- **Fuera del modelo:** el orden de juego, el uso real de los jugadores y la información de la lista rival.

## Apoyar el proyecto (botón opcional)

`SUPPORT_URL` en `webapp/app.js` muestra un botón ♥ en la cabecera; ahora apunta a Mercado Pago. Vacío, el
botón no aparece. `.github/FUNDING.yml` añade el mismo enlace al botón «Sponsor» del repositorio, que se
activa en Settings → General → Features → Sponsorships. Pokémon es propiedad intelectual de
terceros; pedir donaciones es menos problemático que vender o poner anuncios, pero no está exento de riesgo.

## Datos y actualización

- La fuente es el repositorio de PvPoke (licencia MIT): `gamemaster.json` y `rankings/<copa>/<rol>/rankings-<pc>.json`.
  Se descarga a `data/cache/` (no se versiona) y se refresca cada 24 h (`POGO_CACHE_TTL_HOURS`) o con `update`.
  Si la red falla se usa la copia anterior. `status` muestra el timestamp del gamemaster.
- Reglas de Play! Pokémon tomadas del *Pokémon GO Tournament Handbook*, revisión del 1 de septiembre de 2026:
  equipo de 3 a 6, fijo durante el torneo; 3 por juego; lista de vista previa con especie, PC y ataques;
  sin números de Pokédex repetidos; sin Pokémon megaevolucionados salvo que un formato limitado anunciado diga
  otra cosa; mejor de 3 (finales al mejor de 5). La **Banned Pokémon List** oficial no se descarga: compruébala tú.

## Limitaciones

1. **Los rankings de PvPoke no reflejan el uso real.** Salen de simulaciones, y si existe `editorScore`
   la puntuación global pondera ese juicio editorial en un 75 % (`RankerOverall.js`). En este proyecto la
   puntuación de PvPoke se usa como *peso* de cada rival del meta, es decir, como aproximación de su
   frecuencia. Es un supuesto y no un dato medido.
2. **El simulador es propio y aproximado; no es el motor de PvPoke.** Usa la misma fórmula de daño, los mismos
   multiplicadores y la misma definición de rating, pero una política de decisión más simple (cebo solo cuando
   el rival escudaría, escudos según una aproximación determinista de `wouldShield`). No modela:
   - cambios de forma salvo el disfraz de Mimikyu,
   - la bonificación de ataques mega,
   - buffs con probabilidad menor que 1,
   - retardos de animación ni cambios de Pokémon.

   Contraste en la Liga Super Ball, sobre los 5 mejores enfrentamientos y los 5 counters que PvPoke publica de
   cada uno de los 150 primeros (n = 1500 por escenario):

   | Escenario | Acuerdo ganar/perder | Error absoluto medio del rating | Mediana |
   |---|---|---|---|
   | 0-0 escudos | 93,5 % | 33 | 0 |
   | 1-1 escudos | 90,6 % | 62 | 18 |

   Son casos extremos, más fáciles de acertar que un enfrentamiento parejo. El acuerdo en enfrentamientos
   cerrados será menor. Los tests (`tests/test_battle.py`) exigen al menos 88 % y 85 %.
3. **Las métricas de equipo son heurísticas declaradas**, no verdades del juego: cobertura, puntuación de
   equipo y el criterio maximin de `team_preview`. Se definen en `analysis.py`. El 3v3 real depende del
   orden, de los cambios y de la información disponible, y eso no se modela.
4. **Formato LAIC 2027**: sus reglas se toman de cómo PvPoke define la copa (incluye megas listadas por id).
   Eso no coincide con la regla general del manual (sin megaevolucionados), así que es un formato limitado
   que hay que verificar en laic.gg.
5. Los IVs y niveles por defecto son los de PvPoke. Si tus Pokémon tienen otros, indícalos: cambian
   *breakpoints* y resultados.

## Desarrollo

```bash
python -m pytest -q                 # requiere red la primera vez para descargar datos
python scripts/build_webapp.py      # web app para el teléfono en dist/webapp
python scripts/make_icons.py        # regenerar iconos
```

Las constantes de daño, CPM, tabla de tipos, filtros de copas y heurística de escudos derivan de PvPoke
(MIT); ver `THIRD_PARTY_PVPOKE_LICENSE.txt`. Pokémon y Pokémon GO son marcas de sus respectivos titulares.
Este proyecto no está afiliado a Niantic, The Pokémon Company ni PvPoke.
