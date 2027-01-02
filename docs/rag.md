# Flintbox RAG

Flintbox RAG turns files, folders and websites into **knowledge bases** that any Flintbox model can search, and adds a
**research chat** that answers from them with citations. Knowledge bases are shared: a Flintbox chat can attach any of
them (right panel › Context), and Flintbox Data Prep can turn them into training data.

- [Pipeline](#pipeline)
- [Sources](#sources)
- [Pictures](#pictures)
- [Folders on a NAS](#folders-on-a-nas)
- [Website crawler](#website-crawler)
- [Chunking](#chunking)
- [Embeddings](#embeddings)
- [Search](#search)
- [Research chat](#research-chat)
- [Knowledge graph](#knowledge-graph)
- [Incremental indexing](#incremental-indexing)
- [Watching folders](#watching-folders)
- [Database schema](#database-schema)
- [Inspecting the database](#inspecting-the-database)
- [Choosing an embedding model](#choosing-an-embedding-model)
- [Choosing a chat model](#choosing-a-chat-model)
- [Limits](#limits)

## Pipeline

```
sources ──► text extraction ──► chunking ──► FTS5 index (always)
 files,        PDF (+ OCR),      400 chars,   └► embedding vectors (when the knowledge base has a model)
 folders,      Office, HTML…     by headings
 websites
                                 question ──► keywords, top 40 ────┐
                                          ├─► identifiers, top 10 ─┼─► rank fusion ─► ranking model ─► top k, each
                                          └─► vectors, top 40 ─────┘                  (optional)          with its neighbours
```

## Sources

A knowledge base has any number of sources:

| Source | What is indexed |
|---|---|
| File | One file of a supported type, up to 30 MB (PDF: 200 MB) |
| Folder | Every supported file below it, recursively. These folders are skipped: `.git`, `node_modules`, `.venv`, `venv`, `__pycache__`, `.idea`, `.vscode`, `dist`, `build`, `.next`, `.cache`, `target`, `site-packages` |
| Network folder | A folder on a NAS or another computer, see [below](#folders-on-a-nas) |
| Any other file | A single file you choose may also be of a type that is not in the list below, if it has text in it. Other files (an old `.doc`, a zip) are refused with a message |
| Upload | Files dropped into the window, stored in the knowledge base's upload folder |
| Website | Every page below an address, see [Website crawler](#website-crawler) |

**Supported file types (56):**
- plain text and markup: `.txt .md .markdown .rst .org .tex .log .srt .vtt`;
- data: `.csv .tsv .json .jsonl .yaml .yml .toml .ini .cfg .xml`;
- web: `.html .htm .css .scss .vue .svelte`;
- documents: `.pdf .docx .pptx .xlsx .odt`;
- notebooks: `.ipynb`;
- source code: `.py .js .ts .tsx .jsx .java .kt .c .h .cpp .hpp .cs .go .rs .rb .php .swift .scala .sql .sh .ps1 .bat .lua .r .m`.

And ten picture types, when the knowledge base takes them: `.jpg .jpeg .png .webp .bmp .gif .tif .tiff .heic .heif`, see [below](#pictures).

How the text is extracted (`doctext.py`):
- **PDF** with `pypdf`, page by page; headers and footers that repeat on most pages are kept once. Pages without text
  (scans) are read with the **text recognition built into Windows**: offline, nothing to install, in the languages
  whose Windows language pack includes it; at most 300 scanned pages per file. The index run says which file is
  incomplete and which pages could not be read.
- **Word and OpenDocument:** paragraphs, headings (recognised by their outline level, in any language), tables,
  footnotes (Word). **PowerPoint:** slides with titles, tables and speaker notes. **Excel:** every sheet as a table with
  its name; dates and times as shown in Excel.
- **CSV / TSV** as tables. **HTML** is reduced to its readable text, without scripts, styles and navigation markup.
- Text files that are not UTF-8 are read as UTF-16 (with a byte order mark) or Windows-1250; web pages in the encoding they
  name.

## Pictures

*Pictures in the folders* in the details of a knowledge base has three settings:

| Setting | What is indexed | Needs |
|---|---|---|
| **Leave them out** | Nothing | |
| **Read the text in them** (new knowledge bases) | The printed text: receipts, signs, labels, screenshots | Windows; no model |
| **Read and describe them** | The text and a description of 2 to 4 sentences | A model that can see pictures, from any connection |

- Knowledge bases made with 1.3.0 or older leave pictures out until you choose something else.
- **Text** is read by the text recognition built into Windows, on this computer, about 5 pictures a second. HEIC and WebP need the codec that Windows
  offers in the Microsoft Store. Pictures below 50 pixels are skipped; of a TIFF with
  several pages the text of up to 50 pages is read.
- **Descriptions:** choose the model and the *Description language*, which should be the one you ask in. For the Flintbox engine, download the model with *It should also see pictures* on.
  Another `llama-server` needs the model's `mmproj` file.
  Flintbox sends each picture once, made smaller (768 pixels), and keeps the result: a rebuild or another search mode does not ask the model again.
  If the model cannot be reached, documents are indexed as usual and the pictures follow with the next run.
- **Privacy:** a model on this computer keeps the pictures here. A cloud service gets every picture in the folders.
- Photos are found by what the description says. A small model gets things wrong, so check the picture itself. Faces, places and dates are not
  recognised.

**How well does it work?** With 400 pictures, pictures with text were among the first five results for nearly every question, photos for 86 %.
Among 3,600 pictures it was only about 6 of 10 photos: [the measurement](search-test.md#pictures). For a whole photo library use a photo program such as
Immich or PhotoPrism, for films a media server such as Jellyfin. Films are not read, but their subtitles (`.srt`, `.vtt`) are.

## Folders on a NAS

*network folder (NAS)* takes the address of a shared folder: `\\NAS\documents`. `//NAS/documents`, `smb://NAS/documents` and a connected drive such as
`Z:\documents` work too. Flintbox checks at once whether it can read the folder and says what is wrong when it cannot: the computer does not
answer, there is no such folder, the sign-in is refused.

- **Sign-in:** Flintbox uses the one that Windows has for that computer and stores no password. Open the folder in the Windows Explorer once, sign in
  and tick *Remember my credentials*. Add only computers you trust: Windows offers them its sign-in.
- **Reading only:** the files stay on the NAS and are never changed.
- **When the NAS is switched off,** or lost in the middle of a run, its documents stay in the knowledge base and can be searched. What was not
  read yet follows with the next run. The rest of Flintbox goes on meanwhile.
- **Changes** are noticed with [*Watch for changes*](#watching-folders); a NAS that does not report them is looked through every 20 seconds.
- NFS, FTP and WebDAV are not read directly. Connect such a folder in Windows, and add it as a folder.

## Website crawler

Given an address, the crawler visits **every page below it**: the same host, under the same path prefix. For
example, `https://example.com/docs/` covers `/docs/…` but not `/blog/…`.

| Behaviour | Detail |
|---|---|
| Discovery | Breadth-first over links, for a whole site also seeded by its sitemaps: those listed in `robots.txt`, plus `/sitemap.xml` and `/sitemap_index.xml`, including nested and gzipped sitemaps |
| Politeness | Respects `robots.txt`, `<meta name="robots">` `noindex` / `nofollow`, and `rel="nofollow"` links; at most **6** parallel requests per site |
| Deduplication | Normalised URLs: fragment removed, tracking parameters dropped (`utm_*`, `fbclid`, `gclid`, session ids), the address a page gives as its own (`canonical`) is used when it names the same page; variants that name it (`?id=5&color=red`) are one document unless their text differs. Pages with identical content are stored once |
| Attachments | Linked PDF, DOCX, PPTX, XLSX, ODT, TXT, MD and CSV files under the same scope are indexed as documents. Images, audio, video and archives are skipped |
| Depth | *Whole site* (default), *1 page*, or *N levels* of links from the start page |
| Page limit | **3000** pages per source by default; adjustable per source |
| Failure handling | If a site cannot be reached at all during a refresh, its previously indexed pages are **kept**, not deleted. The same holds for pages that cannot be read this time because the site is busy, refuses them (401, 403) or its sitemap does not answer; the run says so. Pages that the site reports as gone (404, 410) are taken out |

## Chunking

Documents are split into **chunks of at most about 400 characters**, or 800 in a knowledge base without an embedding model. By meaning
a small passage is found better, because its vector stands for one thing; by words a longer one is. You can change the size per
knowledge base (`chunk_chars`); where running text has to be cut, neighbours overlap by a tenth of it. The size is only a limit: headings,
pages, paragraphs and table rows decide where a chunk ends. For the chat model, chunks are [put together again](#search).

1. A chunk starts at a heading or a new page where possible; very short sections are kept together.
2. Its first line says where it is from: `[page 3] Travel rules › Hotels`. Search and the model both see it. When short pages
   or slides share a chunk, each one keeps its own `[page n]` line; two sheets never share one.
3. A table that is longer than a chunk is cut between rows, and **every part repeats the column names**.
4. A paragraph that is too long is split at line breaks, then at sentence ends, and only then hard.
5. Fragments of 20 characters or less are dropped.

When embeddings are computed, every chunk is also prefixed with its document title.

Knowledge bases made with 1.1.0 or older keep working as they are. Their page offers **Rebuild this knowledge base** once: that reads
and embeds every document again in the new way.

The reasons for all of this, what runs at the same time and what was tried and not taken are in the chapter *The pipeline in technical detail* of the
[Flintbox RAG User Manual](manuals/Flintbox-RAG-User-Manual.pdf).

## Embeddings

An embedding model is **optional and set per knowledge base**. Without one, search is keyword-only and still works
with no setup. With one, every chunk gets a vector and search also finds passages by meaning.

- **Any OpenAI-compatible `/embeddings` endpoint** works: Ollama, llama.cpp `--embedding`, LM Studio, vLLM, or a
  cloud API. The chat model is never used for embeddings.
- Chunks are embedded in **batches of 32**.
- Vectors are **L2-normalised** and stored as float32 BLOBs, so cosine similarity is a dot product.
- **Task prefixes** are added for models trained with them:

  | Model family | Document prefix | Query prefix |
  |---|---|---|
  | nomic-embed | `search_document: ` | `search_query: ` |
  | E5 | `passage: ` | `query: ` |
  | mxbai-embed | — | `Represent this sentence for searching relevant passages: ` |

- **Changing the model** clears every vector of the knowledge base. The next index run re-embeds all files and pages:
  vectors of different models are not comparable.

## Search

`knowledge_search` and the research chat use **hybrid search with reciprocal rank fusion (RRF)**:

1. **Keyword:** the SQLite FTS5 index, ranked by BM25. It uses the `unicode61` tokenizer with diacritics folded, so `kotes` matches `kötés`. The query is prepared like this:
   - Hungarian and English stop words and terms shorter than 3 characters are removed.
   - Words of 7 or more characters match on their stem: the word without its last 3 characters, at least 5 characters, as a prefix. This crude stemming helps agglutinative languages such as Hungarian.
   - Words of 5 or 6 characters match as a prefix.
   - Up to 16 terms are combined with `OR`.

   The top **40** chunks are taken.
2. **Identifiers:** words with digits, such as `E12`, `KX-40` or `3.11`, are also searched as they are. Their matches count double.
3. **Vector:** for every selected knowledge base that has an embedding model, the query is embedded and the **40**
   nearest chunks by cosine similarity are taken. Knowledge bases with the same embedding model share one list of 40.
4. **Fusion:** every chunk scores `Σ weight / (60 + rank)` over the lists it appears in (weight 1, identifiers 2, vectors 1.5).
5. **Ranking model** (optional, below): reads the first ones again and sorts them: up to 24, of long passages at least 12.
6. **Surroundings:** what goes to a chat model gets the chunk before and the chunk after each result, best results first, as long as
   all of it fits into `rag.max_chars`. Results that touch become one excerpt. Rows of a table stay alone.

The best **k** win (default 8, `rag.k` in the config).

The vectors of a knowledge base are kept **in memory** after the first search and read again only when it changed. Up to
256 MB they are compared exactly. Larger ones are kept as one bit per number (1/32 of the size); these find 800
candidates, which are then compared exactly.

### Ranking model

*Knowledge bases › Download* gets [bge-reranker-v2-m3](https://huggingface.co/gpustack/bge-reranker-v2-m3-GGUF)
(438 MB, Apache-2.0, multilingual; its checksum is fixed in Flintbox). It reads the question together with each excerpt,
which is slower but more accurate than comparing vectors. It runs in its own `llama-server` on the **processor**, so
the graphics card stays free for the chat model, answers only this computer, and stops after 10 idle minutes. If it
fails, the order of step 4 is used.

### How good is it?

With `bge-m3` and the ranking model, the text that the chat model gets held the answer for **97 %** of 225 test questions; with 1.1.0 it
was 91 %. Without the ranking model it is 90 %, and a search takes under 0.1 instead of about 3 seconds. The [search test](search-test.md)
has all measurements: by kind of question and language, passage sizes, how many passages the ranking model should read, and what was tried and
not taken. `tests/test_rag_eval.py` runs the search by words on every change and fails when a group of questions falls below its limit.

The results go to the model with:
- the knowledge base, the document title and path;
- the chunk's position in the document (`part 3/12`).

Up to `rag.max_chars` characters (default 9000) are passed.

If the embedding server is unreachable during a search, the keyword results are still returned.

### Checking the answer

When an answer is complete, Flintbox compares it with the excerpts it was written from (`citecheck.py`). This also holds for conversations of the
Flintbox app that use a knowledge base, and for answers [from the web](#answers-from-the-web). What does not fit stands under the answer as *n statements to check against the sources*; the
answer itself is not changed.

1. **Figures and identifiers**, without a model, with every connection: each `[n]` (also `[n — file name]`) must be an excerpt the model was given, and the numbers and
   names such as `E21` or `KX-40` of a statement must be in the excerpts it cites, or without a citation in any of them. Numbers written as
   words count (`harminc`, `thirty`), and so do `4 000`, `4,000` and `4000`. Calculations and code are left out, and so is the
   difference of two figures beside it (`53 vs. 50, +3`) when it is right.
2. **The sense**, with models that Flintbox runs itself (its own engine and PolyStrata): the model looks at up to 12 statements once more and says
   for each whether an excerpt says it, says something else, or whether no excerpt says it. This takes a few seconds, and *Stop* ends it.
   *Settings › Advanced* or `rag.check` switches it off. Other connections are not asked, because that would cost a second request.

#### Answers from the web

When the model searched the web or opened pages for an answer, these take the place of the excerpts:

- **Addresses:** a web address in the answer must be in a search result, in a page, in one of your messages, or be a page that was opened. The
  front page of a site that was seen is fine. What is left is an address from the model's memory, which may not exist.
- **Figures and the sense** as above, compared with the search results and the part of the pages that the model read.

A statement marked here is not necessarily wrong: models like to add what they remember to what they found, and the line under the answer shows
where that happened. Answers after other work, such as running commands or reading files, are not checked, because no page speaks of that work.

Nothing under an answer means that nothing was found, not that the answer is proven. [How much it finds](search-test.md#does-the-check-of-the-answers-work)

Excerpts keep their number during one request: a second search goes on with the next number, and an excerpt found again has the one it had.

## Research chat

Flintbox RAG's chat is a constrained agent built for questions:

- **Tools:** only `knowledge_search`, `web_search` and `web_fetch`. It cannot change files or run commands.
- **Method:**
  1. It reasons first (shown as a collapsible block).
  2. It searches the selected knowledge bases, rewording the query when the first excerpts do not answer the question.
  3. Only then does it search and read the web, and only if web access is on.
- **Citations:** `[n]` for knowledge-base excerpts with the document name, the URL for web pages. It says what it
  could not find instead of guessing.
- **Per conversation:** which knowledge bases are searched, whether web access is allowed (bar above the input), and whether the
  [guard](security.md#prompt-injection-guard) is on (menu below the input). A new conversation starts with the guard as set in Flintbox and is then
  independent of it. There is no permission mode, because the chat has no tool that changes anything.

Models that reason (Qwen3, QwQ-style `<think>` output) do this best. A small model gains the most from a knowledge
base with a good embedding model.

## Knowledge graph

*Knowledge graph* in the sidebar, or *Graph* in a knowledge base's details, shows the terms of a knowledge base, what
appears together, and the topics they form. `graph.py` makes it from the indexed passages by counting, without a model:

1. **Terms.** Words are joined with their inflected forms (`pumps` → `pump`, `kompresszorokhoz` → `kompresszor`), but only
   when the base form occurs too. Two words that are mostly seen together become a phrase. Codes such as `KX-40` and
   names are recognised. Stop words, addresses and code blocks are left out, and so are words in more than half of the passages.
2. **Ranking.** Phrases, codes, names and words from headings count more; frequent in few passages counts more than
   spread thinly over many. The best 40, 80 or 140 are shown (40 by default below 200 chunks, 80 above).
3. **Connections.** Two terms are connected when they share passages more often than chance explains (normalised pointwise
   mutual information). Each term keeps its four strongest.
4. **Topics.** Louvain community detection. Topics of three or more terms get a colour, at most eight; the rest is *Other*.

The same knowledge base always gives the same picture. On the eleven short documents of the search benchmark, 62 % of the
terms in a topic come from the topic's main document (`tests/test_graph.py`); small knowledge bases whose documents share
general words can get mixed topics. The result is kept in memory until the index changes. Above 6,000
passages an even sample is read. 3,000 passages take about 2 seconds.

| Request | Answer |
|---|---|
| `GET /api/rag/graph/{id}?limit=40` | `nodes`, `edges`, `groups`, `docs` |
| `GET /api/rag/graph/{id}/passages?term=…&other=…` | the passages with the term, or with both |

It shows that two things belong together, not how: read the passages, or let *Ask about it* put the question to the model.

## Incremental indexing

*Index* processes only what changed since the last run:

| Source | Changed when |
|---|---|
| File | Its modification time differs by one second or more, or its size differs |
| Web page | The SHA-1 of its extracted text differs |
| Removed file or page | It is deleted from the index (unless its site was unreachable this run) |

*Full re-index* re-processes every file and page. Changing the embedding model triggers a full re-embedding on the next
run.

A local source that is not there during a run (an unplugged drive, an unreachable network share) keeps its previous
index; the run reports it as *not found*. Remove the source to drop its documents.

## Watching folders

Switch on *Watch for changes and update automatically* in a knowledge base, and Flintbox keeps its index current by itself:

- **What is watched:** the folder, drive and single-file sources. Websites are not watched; press *Refresh* for them.
- **How:** Flintbox uses the operating system's change notifications (`ReadDirectoryChangesW` on Windows), so an idle
  watcher costs nothing, even on a whole drive. Changes are collected for 2.5 seconds, then only the changed files are
  processed: new and modified files are extracted, chunked and embedded, deleted or moved-away files and folders leave
  the index. The rest of the drive is not walked again.
- **Skipped:** the folders Flintbox never indexes (`.git`, `node_modules`, `.venv` and the like), Office lock files
  (`~$…`) and temporary download files.
- **Catching up:** when watching starts (Flintbox starts, the switch is turned on, a drive is plugged back in), one normal
  incremental index picks up whatever changed in files and folders while nothing was watching.
- **Drives without notifications:** some network shares do not send them. Flintbox then polls that source every 20
  seconds; the knowledge base shows *polling*.
- **Errors:** if an update fails (for example the embedding server is not running), the same files are tried again a
  minute later.
- **Which app watches:** Flintbox and Flintbox RAG both can; whichever starts first runs the watchers for every knowledge base
  (`~/.flintbox/rag/watch.lock`), and its state is in `~/.flintbox/rag/watch.json`. The watchers run only while one of these
  apps (or the VS Code extension's Flintbox server) is running.

## Database schema

All knowledge bases live in one SQLite database: `~/.flintbox/rag/rag.db` (WAL mode).

| Table | Columns | Meaning |
|---|---|---|
| `collections` | `id, name, description, embed_provider, embed_model, pictures, vision_provider, vision_model, vision_lang, sources (JSON), web (JSON: per-site depth and limit), chunk_chars, created, indexed, rev, format` | One row per knowledge base |
| `docs` | `id, coll, path, title, mtime, size, n_chunks, hash, picture` | One row per file or web page; `path` is the file path or URL; `hash` is set for web pages, `picture` keeps what was read from a picture (JSON) |
| `chunks` | `id, coll, doc, ord, text, vec` | One row per chunk; `ord` is its position in the document; `vec` is the normalised float32 vector (NULL without an embedding model) |
| `chunks_fts` | `text` | FTS5 index over `chunks.text`, kept in sync by triggers |

Timestamps are Unix seconds.

## Inspecting the database

Any SQLite browser can open `rag.db`, for example [DB Browser for SQLite](https://sqlitebrowser.org/). **Open it
read-only** (`Open Database Read Only`, or the `-R` command-line switch), and preferably while Flintbox RAG is not
indexing. Edits made outside Flintbox can break the FTS index.

Useful queries:

```sql
-- knowledge bases, their embedding model and size
SELECT c.name, c.embed_model, COUNT(DISTINCT d.id) AS docs, COUNT(k.id) AS chunks,
       SUM(k.vec IS NOT NULL) AS with_vector, datetime(c.indexed, 'unixepoch', 'localtime') AS indexed
FROM collections c LEFT JOIN docs d ON d.coll = c.id LEFT JOIN chunks k ON k.doc = d.id
GROUP BY c.id;

-- largest documents
SELECT title, path, n_chunks, size FROM docs ORDER BY n_chunks DESC LIMIT 20;

-- the chunks of one document, in order
SELECT ord, length(text), text FROM chunks
WHERE doc = (SELECT id FROM docs WHERE path = 'https://example.com/docs/') ORDER BY ord;

-- keyword search exactly as Flintbox runs it
SELECT d.title, snippet(chunks_fts, 0, '[', ']', '…', 12)
FROM chunks_fts JOIN chunks k ON k.id = chunks_fts.rowid JOIN docs d ON d.id = k.doc
WHERE chunks_fts MATCH 'keyword' ORDER BY rank LIMIT 10;

-- vector dimension of a knowledge base (bytes / 4)
SELECT length(vec) / 4 AS dims FROM chunks WHERE vec IS NOT NULL LIMIT 1;
```

The vector space itself can be viewed in Flintbox Model Builder › Insight › *Vector space*. It shows a 2-D PCA projection of
the chunks, where a question lands, and its nearest excerpts.

## Choosing an embedding model

| Model (Ollama) | Size | Dimensions | Use |
|---|---|---|---|
| `bge-m3` | ~1.2 GB | 1024 | **Recommended** for non-English and mixed-language text; long inputs (8k tokens) |
| `nomic-embed-text` | ~270 MB | 768 | English text, low memory |
| `mxbai-embed-large` | ~670 MB | 1024 | English text, higher quality |

`bge-m3` and `nomic-embed-text` can be downloaded from Flintbox RAG with one click. Others are found in the Models hub under *Embedding*.

## Choosing a chat model

The [search test](search-test.md) shows how often the passages hold the answer. [Speed test](speed-test.md) compares five models on the same questions: speed, right answers and how long they search. Give the
model 32k of context when it fits: with 16k a long search has to be summarized on the way.

## Limits

- Text recognition needs Windows. It reads printed text; handwriting and poor scans give errors, and tables in scans or
  PDFs lose their columns.
- Pictures inside PDF and Office documents are not read, except pages that are scans.
- Pages that render their content only with JavaScript give little or no text.
