# Flintbox RAG

Flintbox RAG turns files, folders and websites into **knowledge bases** that any Flintbox model can search, and adds a
**research chat** that answers from them with citations. Knowledge bases are shared: a Flintbox chat can attach any of
them (right panel › Context), and Flintbox LoRA and the LLM Builder can use them as training data.

- [Pipeline](#pipeline)
- [Sources](#sources)
- [Website crawler](#website-crawler)
- [Chunking](#chunking)
- [Embeddings](#embeddings)
- [Search](#search)
- [Research chat](#research-chat)
- [Incremental indexing](#incremental-indexing)
- [Database schema](#database-schema)
- [Inspecting the database](#inspecting-the-database)
- [Choosing an embedding model](#choosing-an-embedding-model)
- [Limits](#limits)

## Pipeline

```
sources ──► text extraction ──► chunking ──► FTS5 index (always)
 files,        PDF, Office,      1600 chars,   └► embedding vectors (when the knowledge base has a model)
 folders,      HTML, code…       200 overlap
 websites
                                    query ──► BM25 top 40 ─┐
                                          └─► vector top 40 ├─► reciprocal rank fusion ─► top k excerpts
```

## Sources

A knowledge base has any number of sources:

| Source | What is indexed |
|---|---|
| File | One file of a supported type, up to 30 MB |
| Folder | Every supported file below it, recursively. These folders are skipped: `.git`, `node_modules`, `.venv`, `venv`, `__pycache__`, `.idea`, `.vscode`, `dist`, `build`, `.next`, `.cache`, `target`, `site-packages` |
| Upload | Files dropped into the window, stored in the knowledge base's upload folder |
| Website | Every page below an address, see [Website crawler](#website-crawler) |

**Supported file types (56):**
- plain text and markup: `.txt .md .markdown .rst .org .tex .log .srt .vtt`;
- data: `.csv .tsv .json .jsonl .yaml .yml .toml .ini .cfg .xml`;
- web: `.html .htm .css .scss .vue .svelte`;
- documents: `.pdf .docx .pptx .xlsx .odt`;
- notebooks: `.ipynb`;
- source code: `.py .js .ts .tsx .jsx .java .kt .c .h .cpp .hpp .cs .go .rs .rb .php .swift .scala .sql .sh .ps1 .bat .lua .r .m`.

How the text is extracted:
- PDFs with `pypdf`.
- Office formats from their XML: paragraphs in Word and ODT, slides in PowerPoint, cell values in Excel.
- HTML is reduced to its readable text, without scripts, styles and navigation markup.

## Website crawler

Given an address, the crawler visits **every page below it**: the same host, under the same path prefix. For
example, `https://example.com/docs/` covers `/docs/…` but not `/blog/…`.

| Behaviour | Detail |
|---|---|
| Discovery | Breadth-first over links, seeded by the site's sitemaps: those listed in `robots.txt`, plus `/sitemap.xml` and `/sitemap_index.xml`, including nested and gzipped sitemaps |
| Politeness | Respects `robots.txt`, `<meta name="robots">` `noindex` / `nofollow`, and `rel="nofollow"` links; at most **6** parallel requests per site |
| Deduplication | Normalised URLs: fragment removed, tracking parameters dropped (`utm_*`, `fbclid`, `gclid`, session ids), canonical links honoured. Pages with identical content are stored once |
| Attachments | Linked PDF, DOCX, PPTX, XLSX, ODT, TXT, MD and CSV files under the same scope are indexed as documents. Images, audio, video and archives are skipped |
| Depth | *Whole site* (default), *1 page*, or *N levels* of links from the start page |
| Page limit | **3000** pages per source by default; adjustable per source |
| Failure handling | If a site cannot be reached at all during a refresh, its previously indexed pages are **kept**, not deleted |

## Chunking

Documents are split into **chunks of about 1600 characters**, with **200 characters of overlap** between neighbours.
You can change the size per knowledge base (`chunk_chars`); the overlap is always one eighth of it.

The splitter respects structure:
1. It packs whole paragraphs into a chunk.
2. A paragraph that is too long is split at line breaks, then at sentence ends.
3. Only a single sentence longer than a chunk is cut hard.
4. Fragments of 20 characters or less are dropped.

When embeddings are computed, every chunk is prefixed with its document title. A chunk without its file name often
loses what it is about.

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
2. **Vector:** for every selected knowledge base that has an embedding model, the query is embedded and the **40**
   nearest chunks by cosine similarity are taken.
3. **Fusion:** every chunk scores `Σ 1 / (60 + rank)` over the lists it appears in. The best **k** win (default 5,
   `rag.k` in the config).

The results go to the model with:
- the knowledge base, the document title and path;
- the chunk's position in the document (`part 3/12`).

Up to `rag.max_chars` characters (default 9000) are passed.

If the embedding server is unreachable during a search, the keyword results are still returned.

## Research chat

Flintbox RAG's chat is a constrained agent built for questions:

- **Tools:** only `knowledge_search`, `web_search` and `web_fetch`. It cannot change files or run commands.
- **Method:**
  1. It reasons first (shown as a collapsible block).
  2. It searches the selected knowledge bases, rewording the query when the first excerpts do not answer the question.
  3. Only then does it search and read the web, and only if web access is on.
- **Citations:** `[n]` for knowledge-base excerpts with the document name, the URL for web pages. It says what it
  could not find instead of guessing.
- **Per conversation:** which knowledge bases are searched, and whether web access is allowed (bar above the input).

Models that reason (Qwen3, QwQ-style `<think>` output) do this best. A small model gains the most from a knowledge
base with a good embedding model.

## Incremental indexing

*Index* processes only what changed since the last run:

| Source | Changed when |
|---|---|
| File | Its modification time differs by more than one second |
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
  incremental index picks up whatever changed while nothing was watching.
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
| `collections` | `id, name, description, embed_provider, embed_model, sources (JSON), web (JSON: per-site depth and limit), chunk_chars, created, indexed` | One row per knowledge base |
| `docs` | `id, coll, path, title, mtime, size, n_chunks, hash` | One row per file or web page; `path` is the file path or URL; `hash` is set for web pages |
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

The vector space itself can be viewed in Flintbox LoRA › Insight › *Vector space*. It shows a 2-D PCA projection of
the chunks, where a question lands, and its nearest excerpts.

## Choosing an embedding model

| Model (Ollama) | Size | Dimensions | Use |
|---|---|---|---|
| `bge-m3` | ~1.2 GB | 1024 | **Recommended** for non-English and mixed-language text; long inputs (8k tokens) |
| `nomic-embed-text` | ~270 MB | 768 | English text, low memory |
| `mxbai-embed-large` | ~670 MB | 1024 | English text, higher quality |

Both recommended models can be pulled from Flintbox RAG with one click, or found in the Models hub under *Embedding*.

## Limits

- Vector search is an exact scan over all vectors of a knowledge base: one matrix–vector product in NumPy. It is
  fast enough for typical personal knowledge bases (tens of thousands of chunks), but it grows linearly with their number: there is no approximate index.
- Scanned PDFs without a text layer give no text (there is no OCR).
- Pages that render their content only with JavaScript give little or no text.
