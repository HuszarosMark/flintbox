# Flintbox – helyi agent harness

Saját, helyi modellekre (Qwen, Llama, Mistral… bármi OpenAI-kompatibilis végponton) hangolt agent, Claude Desktop-szerű
működéssel és Hermes-szerű képességekkel. Natív asztali alkalmazás (Windows).

## Telepítés

Töltsd le a `Flintbox-Setup-x.y.z.exe`-t a [Releases](../../releases) oldalról és futtasd (rendszergazdai jog nem kell,
a felhasználói mappába települ, Start menü + asztali ikon). Kell hozzá a Microsoft Edge WebView2 Runtime – Windows 11-en
gyárilag megvan.

Opcionális külső eszközök: [uv](https://docs.astral.sh/uv/) (a `uvx` MCP szerverekhez és a LoRA tanítási környezethez),
Node.js (`npx` MCP szerverekhez), git (plugin-katalógus frissítése, plugin telepítés).

## Fejlesztői futtatás

```powershell
.\start.ps1                       # böngészős mód: http://127.0.0.1:7860
uv run flintbox-desktop               # asztali ablak forrásból
powershell -File packaging\build.ps1   # exe + telepítő → build\installer
```

Az adatok helye: `~/.flintbox` (config, sessionök, memória, skillek).
Az első indításkor a Goose providereidet (pl. a helyi Qwen4 szerveredet) automatikusan átveszi.

## Mit tud

| Terület | Funkció |
|---|---|
| **Modellek** | Bármely OpenAI-kompatibilis szerver (llama.cpp, Ollama, LM Studio, vLLM, OpenRouter). Natív tool calling + tartalék Hermes/Qwen `<tool_call>` és `<function=…>` szövegparser, `<think>`/reasoning_content külön csatornán. Külön subagent modell állítható. |
| **Eszközök** | read/write/edit_file, list_dir, glob, grep (ripgrep ha van), run_command (PowerShell/bash, időkorlát, háttérfolyamatok: process_output/kill), web_search (DuckDuckGo kulcs nélkül, opcionálisan Tavily/Brave/SearXNG), web_fetch (HTML→szöveg, lapozás). |
| **Modell-kapcsolatok** | Goose-szerű varázsló: a futó helyi szervereket (Ollama, LM Studio, llama.cpp, vLLM, Jan, KoboldCpp…) magától megtalálja, felhős előbeállítások (OpenRouter, OpenAI, Anthropic, Gemini, Groq, Mistral, DeepSeek, Together) vagy bármely OpenAI-kompatibilis URL. Modell-lista lekérése, kontextusméret felismerése, próbaüzenet késleltetéssel, egyéni HTTP fejlécek. |
| **Tudásbázis (RAG)** | PDF, Word, PowerPoint, Excel, Markdown, kód, HTML és weboldalak indexelése (inkrementálisan). Kulcsszavas (BM25) keresés beállítás nélkül, beágyazó modellel (pl. `bge-m3` Ollamában) hibrid szemantikus keresés. Beszélgetéshez csatolva minden kérdéshez automatikusan keres, a modell forrásmegjelöléssel válaszol; `knowledge_search` eszköz is. |
| **Modellek (Hugging Face)** | Felkapott / legújabb / legnépszerűbb modellek böngészése paraméterszám-, formátum- (GGUF, MLX, AWQ, GPTQ, EXL, FP8…), kvantálás- (Q4_K_M, Q8_0…) és „befér-e a gépembe” szűrővel (GPU VRAM + RAM alapján). Egy kattintás: letöltés Ollamába vagy GGUF-ként; README, kvantálási táblázat valós fájlméretekkel. |
| **Pluginok (MCP)** | stdio, streamable HTTP, SSE. Claude Desktop-kompatibilis `mcpServers` formátum, egykattintásos import Claude Desktopból, Claude Code-ból, Cursorból, VS Code-ból és Goose-ból. **GitHub MCP beépítve** (hivatalos remote szerver – csak `GITHUB_TOKEN` kell a Beállítások › Titkok alatt). |
| **Lusta eszközbetöltés** | Sok MCP eszköznél (alap: 12 felett) a sémák nem kerülnek a promptba; az agent `tool_search`-csel tölti be, amire szüksége van – így a 32k-s kontextus nem telik meg (a Claude Code-ból ellesett módszer). |
| **Engedélyek** | Terv (csak olvas) · Kérdez · Auto-edit (a munkamappában szabadon szerkeszt) · YOLO. Inline jóváhagyó kártyák diff-előnézettel, „mindig engedélyez” sessionönként, visszajelzés az agentnek elutasításkor. |
| **Visszatekerés** | Minden fájlmódosítás előtt checkpoint; a kérésed melletti ↶ gombbal visszaállnak a fájlok és a beszélgetés. |
| **Kontextuskezelés** | Valós tokenhasználat a szervertől (gyűrű a fejlécben), régi eszközkimenetek automatikus vágása, majd LLM-es összefoglaló-tömörítés. |
| **Hermes-funkciók** | Tartós memória (USER.md a felhasználóról, MEMORY.md az agent jegyzetei, méretkorláttal) · SOUL.md identitás · önfejlesztő **skillek** (az agent maga írja/javítja őket, SKILL.md formátum, `~/.claude/skills` is betöltődik) · FTS5 keresés az összes korábbi beszélgetésben (`session_search`) · `ask_user` tisztázó kérdés. |
| **Orchestráció** | `delegate_task`: független részfeladatok párhuzamos subagenteknek (worker / explorer / verifier szerepek, korlátozott eszközkészlettel), élő subagent-kártyák a UI-ban. `todo_write` terv a jobb panelen. |
| **Önellenőrzés** | „Önellenőrzés” kapcsoló: minden módosító feladat után egy független, szkeptikus verifier subagent lefuttatja a teszteket/ellenőrzi a fájlokat; FAIL esetén a fő agent javít (állítható körszám). `verify_work` eszközként is hívható. |
| **Session kontextus** | Sessionönként: persona, saját utasítások („mi alapján válaszoljon”), tudásforrás fájlok/mappák, élő session-jegyzetek (az agent is írja, tömörítést túlélik). Projektmappából automatikusan: `AGENTS.md`, `CLAUDE.md`, `.flintbox.md`, `.cursorrules`. |
| **Bővítmények** | Claude Desktop-szerű kereső: 4800+ Claude plugin (hivatalos `claude-plugins-official` marketplace + a Claude könyvtár cache-e), Anthropic skillek (`anthropics/skills`), MCP registry (connectorok). Egy kattintásos telepítés; a plugin skilljei, `/parancsai`, agentjei (`delegate_task` szerepként) és `.mcp.json` szerverei automatikusan élnek. Saját marketplace a configban (`marketplaces`). Hookok nem támogatottak. |
| **Slash parancsok** | `/` a beviteli mezőben: plugin parancsok és minden skill (`$ARGUMENTS`, `$1`… helyettesítés). |
| **LoRA tanítás** | **Gyors varázsló kis modellekhez** (alapmodell a gépedhez illő méretből → adat → cél, a paramétereket a Flintbox választja), adatkészlet generálása tudásbázisból (a helyi modell kérdés–válasz párokat ír a dokumentumaidból), a kész modell betöltése az Ollamába (GGUF q8_0 konverzió). Tanítás fül: elszigetelt környezet (`~/.flintbox/train-env`, GPU/CPU torch egy kattintással), adatkészlet a saját beszélgetéseidből (tool hívásokkal együtt) vagy JSONL importból (messages / ShareGPT / Alpaca), QLoRA 4-bit, csak az asszisztens-válaszokon tanul, élő loss-grafikon, tesztprompt, merge és GGUF export (llama.cpp mappa megadásával), Ollama/llama.cpp használati útmutató. 6 GB VRAM-on reálisan ~4B modellig. |
| **UI** | Semleges sötét/világos téma, streamelő markdown, összecsukható gondolkodás és eszközkártyák, képbeillesztés (vision modellekhez), fájl drag&drop, munkamappa-választó natív ablakkal, keresés minden beszélgetésben, Ctrl+K új session. |

## Szerkezet

```
flintbox/
  agent.py        agent loop, prompt-összerakás, engedélyek, tömörítés, subagentek, verifikáció
  llm.py          OpenAI-kompatibilis streaming kliens + Hermes/Qwen tool-call parser
  mcp_manager.py  MCP kliens (stdio / http / sse)
  store.py        SQLite: sessionök, üzenetek, FTS5 keresés, checkpointok
  server.py       FastAPI REST + WebSocket
  desktop.py      asztali shell (pywebview / WebView2), a szerver ugyanabban a folyamatban fut
  plugins.py      Claude plugin/skill marketplace, MCP registry, slash parancsok
  connect.py      modell-kapcsolatok: helyi szerver-felismerés, teszt, kontextus-felismerés
  rag.py          tudásbázis: szövegkinyerés, darabolás, FTS5 + embedding hibrid keresés
  hub.py          Hugging Face böngésző, szűrők, Ollama pull, GGUF letöltés
  tasks.py        háttérfeladatok (indexelés, letöltés, adatkészlet-generálás)
  train.py        LoRA környezet, adatkészletek, tanítási jobok (train_script.py fut külön venvben)
  importers.py    Goose / Claude Desktop / Claude Code / Cursor / VS Code import
  tools/          fs, shell, web, hermes (memória, skillek, todo…), orchestration
  static/         web UI (build nélküli vanilla JS)
packaging/        PyInstaller spec, Inno Setup script, ikon, build.ps1
```

## Tippek helyi modellhez

- 32k kontextusnál hagyd a lusta eszközbetöltést bekapcsolva; GitHub MCP-nél az `X-MCP-Toolsets` header szűkíti az eszközöket.
- Lassú gépen a subagenteknek adj kisebb modellt (Beállítások › Modellek), és állítsd a párhuzamos subagenteket 1-re, ha a szerver egyszálú.
- stdio MCP szerverekhez `npx`-hez Node.js kell (jelenleg nincs telepítve), `uvx`-hez uv (már megvan).
- A 35B MoE modell ezen a 6 GB-os GPU-n nem tanítható; tanítsd egy kisebb (1–4B) testvérmodellen, vagy bérelt GPU-n ugyanezzel a scripttel.
