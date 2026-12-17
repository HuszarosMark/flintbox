# Flintbox – helyi agent harness

Saját, helyi modellekre (Qwen, Llama, Mistral… bármi OpenAI-kompatibilis végponton) hangolt agent, Claude Desktop-szerű
működéssel és Hermes-szerű képességekkel. Natív asztali alkalmazás (Windows), három programként:

| Program | Mire való |
|---|---|
| **Flintbox** | Az agent: chat, eszközök, pluginok/MCP, skillek, orchestráció, Hugging Face modellböngésző, modell-kapcsolatok. |
| **Flintbox RAG** | Tudásbázisok: dokumentumok és weboldalak indexelése, keresés, kérdés–válasz a dokumentumokból forrásmegjelöléssel. |
| **Flintbox LoRa** | LoRA/QLoRA tanítás kis modellekre: alapmodell választás (Hugging Face), adatkészletek, tanítás, export az Ollamába; tesztkörnyezet (mi változott az újratanítás után) és modell-elemzés (rétegek, kvantálás, memória, LoRA-változás, vektortér). |

A három program közös adatmappát (`~/.flintbox`) használ: a Flintbox RAG-ban felépített tudásbázist a Flintbox chatben a jobb panel
Kontextus fülén lehet egy beszélgetéshez bekapcsolni, a Flintbox LoRa pedig ugyanebből tud tanító adatkészletet generálni.
A modell-kapcsolatok és kulcsok is közösek. A bal sáv „Programok” részéből a többi program egy kattintással indul.

## Telepítés

Töltsd le a `Flintbox-Setup-x.y.z.exe`-t a [Releases](../../releases) oldalról és futtasd (rendszergazdai jog nem kell,
a felhasználói mappába települ, Start menü + asztali ikon). A telepítőben kiválaszthatod, melyik programok kellenek
(alapból mindhárom; közös futtatókörnyezetet használnak, így a három együtt sem nagyobb). Kell hozzá a Microsoft Edge WebView2 Runtime – Windows 11-en
gyárilag megvan.

Opcionális külső eszközök: [uv](https://docs.astral.sh/uv/) (a `uvx` MCP szerverekhez és a LoRA tanítási környezethez),
Node.js (`npx` MCP szerverekhez), git (plugin-katalógus frissítése, plugin telepítés).

## Fejlesztői futtatás

```powershell
.\start.ps1                       # böngészős mód: http://127.0.0.1:7860
uv run flintbox-desktop               # Flintbox asztali ablak forrásból
uv run flintbox-rag                   # Flintbox RAG
uv run flintbox-lora                  # Flintbox LoRa
uv run flintbox --app rag --port 7870 # bármelyik böngészős módban (core | rag | lora)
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
| **Tudásbázis (Flintbox RAG)** | PDF, Word, PowerPoint, Excel, Markdown, kód, HTML és weboldalak indexelése (inkrementálisan). Egy webcím megadásakor a teljes webhelyet bejárja az adott útvonal alatt, a legmélyebb aloldalig (linkek + sitemap.xml, PDF/DOCX mellékletek, robots.txt betartása, állítható mélység és oldalkorlát); frissítéskor csak a megváltozott oldalakat dolgozza fel újra. Kulcsszavas (BM25) keresés beállítás nélkül, beágyazó modellel (pl. `bge-m3` Ollamában) hibrid szemantikus keresés. Beszélgetéshez csatolva minden kérdéshez automatikusan keres, a modell forrásmegjelöléssel válaszol; `knowledge_search` eszköz is. A Flintbox RAG-ban közvetlenül is kérdezhetsz a tudásbázistól (az aktív modell a találatokból válaszol). |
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
| **LoRA tanítás (Flintbox LoRa)** | **Gyors varázsló kis modellekhez** (alapmodell a gépedhez illő méretből → adat → cél, a paramétereket a Flintbox választja), adatkészlet generálása tudásbázisból (a helyi modell kérdés–válasz párokat ír a dokumentumaidból), a kész modell futtatása a Flintbox llama.cpp motorjával (alapmodell GGUF + LoRA adapter) vagy betöltése az Ollamába (GGUF q8_0 konverzió). Tanítás fül: elszigetelt környezet (`~/.flintbox/train-env`, GPU/CPU torch egy kattintással), adatkészlet a saját beszélgetéseidből (tool hívásokkal együtt) vagy JSONL importból (messages / ShareGPT / Alpaca), QLoRA 4-bit, csak az asszisztens-válaszokon tanul, élő loss-grafikon, tesztprompt, merge és GGUF export (llama.cpp mappa megadásával), Ollama/llama.cpp használati útmutató. 6 GB VRAM-on reálisan ~4B modellig. |
| **Tesztelés (Flintbox LoRa)** | Tesztkészletek kézzel vagy adatkészletből – a kivett példák kikerülnek a tanításból, így nem bemagolt kérdéseken mér. Egy futásban az alapmodell, több tanítás adaptere (egyszeri modellbetöltéssel, adapterváltással) és bármely kapcsolt modell (pl. az Ollamába exportált változat). Pontok: egyezés a referenciával (token-F1, ROUGE-L), kulcsszavak, a referencia perplexitása, változás az alapmodellhez képest, opcionális LLM-bíró; győzelem/vereség az alap ellen, szószintű eltérés-kiemelés, futásról futásra grafikon. |
| **Flintbox motor (llama.cpp)** | Beépített futtató: a `llama-server` (az Ollamában is benne van, vagy saját llama.cpp mappa) GPU-backend felismeréssel (CUDA > ROCm > Vulkan). LoRA tanítás után alapból ide megy: közös, kvantált alapmodell GGUF (Q4_K_M…F16, minden tanítás ugyanazt használja) + a LoRA külön adapter GGUF-ként, állítható erősséggel. Első használatkor indul, a programmal együtt áll le; `--fit` automatikus GPU-elosztás, KV-cache kvantálás, MoE szakértők CPU-ra (`--n-cpu-moe`), spekulatív dekódolás vázlatmodellel. Letöltött GGUF-ek egy kattintással futtathatók. Beállítások › Motor. |
| **Elemzés (Flintbox LoRa)** | Felismeri a modellt (Hugging Face repó, GGUF, Ollama, helyi mappa, tanítás) a fájlfejlécekből – súlyok letöltése nélkül. Rétegtérkép komponensek (figyelem, lineáris/SSM, MLP, MoE szakértők, PLE, MTP…) vagy kvantálási típus szerint, tenzorlista rétegenként; kvantálás-eloszlás és méret más kvantálásokkal, „befér-e” jelzéssel; memória-kalkulátor (kontextus, KV-cache f16/q8, MoE-offload tanács llama.cpp kapcsolókkal); LoRA után réteg × modul hőtérkép a ‖ΔW‖ vagy a relatív változás szerint, szinguláris érték-spektrum és effektív rang, két tanítás összevetése (cos hasonlóság modulonként); tudásbázis vektortere 2D-ben (PCA), egy kérdés helyével és a legközelebbi részletekkel. |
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
  apps.py         a három program (Flintbox / Flintbox RAG / Flintbox LoRa) leírása, egymás indítása
  plugins.py      Claude plugin/skill marketplace, MCP registry, slash parancsok
  connect.py      modell-kapcsolatok: helyi szerver-felismerés, teszt, kontextus-felismerés
  rag.py          tudásbázis: szövegkinyerés, darabolás, FTS5 + embedding hibrid keresés
  hub.py          Hugging Face böngésző, szűrők, Ollama pull, GGUF letöltés
  insight.py      modell-elemzés: safetensors/GGUF fejléc, rétegek, kvantálás, LoRA ΔW, vektortér
  engine.py       Flintbox motor: llama-server keresése/indítása, GGUF + LoRA export
  evals.py        tesztkörnyezet: tesztkészletek, futások, pontozás (eval_script.py a tanítókörnyezetben fut)
  tasks.py        háttérfeladatok (indexelés, letöltés, adatkészlet-generálás)
  train.py        LoRA környezet, adatkészletek, tanítási jobok (train_script.py fut külön venvben)
  importers.py    Goose / Claude Desktop / Claude Code / Cursor / VS Code import
  tools/          fs, shell, web, hermes (memória, skillek, todo…), orchestration
  static/         web UI (build nélküli vanilla JS)
packaging/        PyInstaller spec (3 exe, közös _internal), Inno Setup script (választható komponensek), ikonok, build.ps1
```

## Tippek helyi modellhez

- 32k kontextusnál hagyd a lusta eszközbetöltést bekapcsolva; GitHub MCP-nél az `X-MCP-Toolsets` header szűkíti az eszközöket.
- Lassú gépen a subagenteknek adj kisebb modellt (Beállítások › Modellek), és állítsd a párhuzamos subagenteket 1-re, ha a szerver egyszálú.
- stdio MCP szerverekhez `npx`-hez Node.js kell (jelenleg nincs telepítve), `uvx`-hez uv (már megvan).
- A 35B MoE modell ezen a 6 GB-os GPU-n nem tanítható; tanítsd egy kisebb (1–4B) testvérmodellen, vagy bérelt GPU-n ugyanezzel a scripttel.
