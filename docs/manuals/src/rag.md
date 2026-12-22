# About this manual

<p class="lead">Flintbox RAG turns your documents – folders, files, whole websites – into searchable knowledge bases,
and answers questions from them with sources. It works with small local models too, because the model only has to
read the few passages that matter instead of knowing everything.</p>

*RAG* stands for *retrieval-augmented generation*: before the model answers, the program **retrieves** the passages of
your documents that fit the question, and the model writes its answer **from those passages**. Compared with training
a model on your documents (see the *Flintbox Model Builder User Manual*), RAG has three advantages:

- **It is always current.** When a document changes, only that document is indexed again – in seconds, and
  automatically if you want.
- **It shows its sources.** Every statement can be traced to a document.
- **It needs no GPU training.** Any model that can chat can answer from a knowledge base.

Flintbox RAG is one of the four Flintbox programs. The knowledge bases are shared: a Flintbox conversation can search
them, and Flintbox Data Prep can turn them into training data for Flintbox Model Builder.

!!! note "About the examples"
    The screenshots use demonstration data: a knowledge base called **Pump station handbook**, made from six short
    documents about operating a water pumping station, and a second one made from the source code of a small project.
    The model in the screenshots is a scripted demo model.

**Conventions.** Buttons and fields are written in **bold** or *italics* as they appear on screen. Text you type is
shown `like this`.

# Getting started

## What you need

- Flintbox RAG, installed with Flintbox (setup type *Everything* or *Flintbox and Flintbox RAG only*).
- A **chat model** for the research chat. It is shared with Flintbox; see *Settings › Models*, or the *Flintbox User
  Manual*, chapter *Model connections*.
- Optional but recommended: an **embedding model** for search by meaning, for example `bge-m3` in Ollama (see
  *Search modes* below). Without one, search works by keywords and needs no setup.

## The window

[[fig:rag-welcome|Flintbox RAG after the start. The *Sources* bar above the input box shows which knowledge bases this
conversation searches, and whether the web may be used.]]

| Area | What you find there |
|---|---|
| **Sidebar** | *New question* (<kbd>Ctrl</kbd>+<kbd>K</kbd>), *Knowledge bases*, the conversation search and your recent questions |
| **Conversation** | Your questions and the answers, with the sources used |
| **Sources bar** | The knowledge bases searched in this conversation and the *Web* switch; **Manage** opens the *Knowledge bases* page |
| **Input box** | Your question and the model picker |

## Your first knowledge base in four steps

1. Click **Knowledge bases** in the sidebar, then **New knowledge base**.
2. Enter a **name**, choose the **search mode** and add a **folder**, **files** or a **website**.
3. Click **Create and index**. A progress bar shows the indexing; a few hundred documents take a minute or two.
4. Click **New question** and ask. The new knowledge base is already selected in the *Sources* bar.

# Knowledge bases

## Creating a knowledge base

[[fig:rag-kb-new|The *New knowledge base* dialog.|78%]]

| Field | What to enter |
|---|---|
| **Name** | A short name, for example `Pump station handbook`. |
| **Description** | Optional. What the documents are about. The model sees it, so a good description helps it decide when to search this knowledge base. |
| **Search mode** | *None – keyword search* works right away. Choosing an embedding model adds search by meaning (see *Search modes*). |
| **Sources** | **Folder…**, **Files…** or a website address followed by **Add**. You can add more sources later. |

The original files stay where they are: Flintbox reads them and stores only the extracted text, the search index and
the vectors (in `%USERPROFILE%\.flintbox\rag`).

### What can be indexed

| Kind | File types |
|---|---|
| Documents | PDF, Word (`.docx`), PowerPoint (`.pptx`), Excel (`.xlsx`), OpenDocument text (`.odt`) |
| Text and markup | `.txt`, `.md`, `.rst`, `.tex`, `.log`, subtitles (`.srt`, `.vtt`) and more |
| Data | `.csv`, `.tsv`, `.json`, `.jsonl`, `.yaml`, `.toml`, `.ini`, `.xml` |
| Web and notebooks | `.html`, `.css`, `.ipynb` and more |
| Source code | Python, JavaScript/TypeScript, Java, C/C++, C#, Go, Rust, PHP, SQL, PowerShell and about twenty more languages |

In folders, everything is indexed recursively, except folders that hold tools rather than content: `.git`,
`node_modules`, `.venv`, `__pycache__`, `build`, `dist` and similar. Files over 30 MB are skipped. Scanned PDFs without a
text layer contain no text to index; run them through OCR first.

## The knowledge base list and details

[[fig:rag-kb-detail|The knowledge bases. Each card shows the number of documents and chunks and the search mode;
clicking a card opens its details on the right.]]

[[fig:rag-kb-panel|The details of a knowledge base.|55%]]

| Part | What it does |
|---|---|
| **Description** | Editable; the model sees it. |
| **Search mode** | The embedding model. Changing it re-indexes the knowledge base. |
| **Sources** | Every folder, file and website, with **×** to remove one. Drop files onto the box below to upload them, or use *choose files*, *folder* or *website*. |
| **Refresh** | Indexes what changed since the last run: new, changed and deleted files. |
| **Full re-index** | Processes every document again. Rarely needed. |
| **Watch for changes…** | Keeps the index current by itself (see *Keeping knowledge bases current*). |
| **Ask this knowledge base** | A quick question: **Search** shows the matching passages without a model; **Ask in chat** asks the model. |
| **Documents** | Every indexed document with its number of chunks. |
| 🗑 | Deletes the knowledge base. Your original files are not touched. |

## Searching without a model

Type a few words into *Ask this knowledge base* and press **Search**. You get the best-matching passages, numbered,
with the document name and the part (for example *part 1/1*). This is the fastest way to check whether a knowledge base
contains what you need – and exactly what the model will see when it searches.

[[fig:rag-kb-search|*Search* for `restart after dry run` finds the venting and restart instructions first.|55%]]

## Adding a website

Enter an address in the sources box, for example `https://example.com/docs/`, and choose how deep to go:

| Choice | What is indexed |
|---|---|
| **Whole site** (default) | Every page below the address: same host, same path prefix. `…/docs/` covers `…/docs/…` but not `…/blog/…`. |
| **Only this page** | Just the one page. |
| **1, 2, 3 or 5 levels** | Pages reachable by that many links from the start page. |

The crawler reads the site's sitemaps, respects `robots.txt` and *noindex* / *nofollow*, makes at most 6 requests at a
time, skips duplicate pages and tracking parameters, and indexes linked PDF and Office documents too. It stops at 3000
pages per source unless you raise the limit. If the site cannot be reached during a refresh, its pages stay in the
index.

### Example: product documentation as a knowledge base

1. *New knowledge base*, name `Controller docs`.
2. Add `https://docs.example-plc.com/manual/` with **Whole site**.
3. *Create and index*. The progress bar counts the pages.
4. Ask: `Which Modbus registers hold the pump run hours?`

# Asking questions

## The research chat

Type a question and press <kbd>Enter</kbd>.

[[fig:rag-answer|An answer from the *Pump station handbook*. The line above the answer shows how many passages were
found and in which documents; the numbers in brackets refer to them.]]

The research chat is an agent made for questions, not for changing things. It may use only three tools: search the
knowledge bases, search the web and read web pages. It works in this order:

1. It thinks the question through (a collapsible *Reasoning* block, for models that reason).
2. It searches the selected knowledge bases – and searches again with other words if the first passages do not answer
   the question.
3. Only if the knowledge bases do not have the answer, and only if **Web** is on, it searches the web.
4. It answers with citations: **[1]**, **[2]** for passages from your documents, the address for web pages. If the
   answer is not in the sources, it says so instead of guessing.

Click the line above the answer to see the passages the model received:

[[fig:rag-answer-sources|The passages behind the answer, with the document and its location.]]

## Choosing the sources of a conversation

The *Sources* bar above the input box decides what this conversation may use. Click a knowledge base to switch it on
or off, click **Web** to allow or forbid web search. **Manage** opens the *Knowledge bases* page. The choice is stored
with the conversation.

!!! tip "Questions that work well"
    - Ask about **one thing** at a time: `What is the over-pressure limit?` is better than `Tell me everything about
      pressure and alarms and maintenance`.
    - Use the **words of the documents**. If the handbook says *dry-run protection*, `dry-run` finds it faster than
      `pump running empty`.
    - Ask for **comparisons and summaries** – the suggestion cards show examples: *Summary*, *Find a topic*,
      *Check against the web*, *Contradictions*.

### Example: troubleshooting with the handbook

The question `The pump stopped with a dry-run alarm. What should I check before restarting it?` gives (Figure above):

- the condition from *01 Dry-run protection* – below 15 % of the rated flow for more than 10 seconds [1];
- the steps from *02 Venting and restart* – venting, resetting, at most 3 restarts per hour [2];
- a hint from *03 Level sensors* – a stuck float switch gives the same symptom [3].

Three documents, one answer, every statement with its source.

## Using knowledge bases in Flintbox

In the Flintbox agent, open the side panel's *Context* tab and tick the knowledge bases a conversation may use. The
agent then calls `knowledge_search` while it works – for example to look up a limit in the handbook while it writes
code. With *Search automatically for every question* on, the knowledge bases are searched before every answer.

[[fig:core-panel-context|Attaching knowledge bases to a Flintbox conversation (Flintbox › side panel › *Context*).|45%]]

# Search modes and embeddings

Every search combines two methods, and the results are merged:

| Method | Finds | Needs |
|---|---|---|
| **Keyword search** (always on) | Passages that contain the words of the question, ranked by how rare and how frequent those words are (BM25). Long words also match their other forms: `restarting` finds `restart`. | nothing |
| **Search by meaning** (optional) | Passages that *mean* the same, even in other words or another language: `pump running empty` finds *dry-run protection*. | an embedding model |

The two result lists are merged by *reciprocal rank fusion*: a passage that ranks high in either list, or fairly high
in both, wins. The best five passages go to the model (up to about 9000 characters).

## Choosing an embedding model

An **embedding model** turns a piece of text into a list of numbers (a *vector*) so that texts with a similar meaning
get similar vectors. It is a separate, small model – not your chat model.

| Model | Size | Good for |
|---|---|---|
| **bge-m3** | 570M | Multilingual text, long passages. The recommended default. |
| nomic-embed-text | 137M | English, fast. |
| mxbai-embed-large | 335M | English, high quality. |

With Ollama: run `ollama pull bge-m3`, then choose *bge-m3* as the search mode. Any server with an OpenAI-compatible
`/embeddings` endpoint works (llama.cpp with `--embedding`, LM Studio, vLLM, cloud services). The knowledge base
dialog offers to download a suitable model into Ollama when none is available.

!!! warning "Changing the model re-embeds everything"
    Vectors of different models cannot be compared. When you change the search mode of a knowledge base, all its
    documents are embedded again on the next index run.

## Seeing the vector space

Flintbox Model Builder's *Insight* page can show a knowledge base's vectors projected onto a plane: every dot is a passage,
coloured by document. Type a question to see where it lands and which passages are nearest. It makes visible why a
search finds what it finds.

[[fig:mb-vector-space|The vector space of the *Pump station handbook* (Flintbox Model Builder › Insight › *Vector space*). The
⊕ marks the question; below are the nearest passages with their cosine similarity.]]

The view is a projection: hundreds or thousands of dimensions are flattened to two, so distances on the plane are only
approximate. *Explained by the 2D view* says how much of the variation the picture keeps.

# Keeping knowledge bases current

## Refresh

**Refresh** processes only what changed since the last run:

| Source | Considered changed when |
|---|---|
| File | its modification time is different |
| Web page | its text is different |
| Deleted file or page | it is removed from the index |

If a source is not available during a refresh – an unplugged USB drive, an unreachable network share or website –
its documents **stay** in the index, and the result says *not found*. Remove the source to drop its documents.

## Watching folders

Switch on **Watch for changes and update automatically**, and the knowledge base keeps itself current:

[[fig:rag-kb-watch|Watching is on: the status line below the switch says *Watching*.|55%]]

- Flintbox listens to Windows' change notifications, so an idle watcher costs nothing, even on a whole drive.
- Changes are collected for 2.5 seconds, then only the changed files are processed. A new or edited document is
  searchable a few seconds after you save it; a deleted or moved file disappears from the index.
- When watching starts – at program start, when the switch is turned on, when a drive is plugged back in – one normal
  refresh catches up with whatever changed in the meantime.
- Network shares that send no notifications are checked every 20 seconds instead (*polling*).
- If an update fails, for example because the embedding server is not running, it is tried again a minute later.
- Websites are not watched; refresh them by hand.

Watching works while Flintbox or Flintbox RAG is running (whichever starts first does the watching for all knowledge
bases).

### Example: a shared team folder

The maintenance team keeps its procedures on `S:\Procedures`. Create a knowledge base from that folder and turn on
watching. When a colleague saves an updated procedure, the next question already gets the new version – nobody has to
press Refresh.

# Tips, limits and troubleshooting

## Getting better answers

- **Several smaller knowledge bases** beat one huge one: the model can choose, and you can select per conversation.
- **Describe each knowledge base.** The description tells the model what is inside.
- **Use an embedding model** when people will ask in their own words or in another language than the documents.
- **Small models** gain the most from RAG. A 4–8B model that reads the right three passages answers better than a much
  larger model that has to remember.
- **Check with Search.** If the right passage is not in the *Search* results, the model will not see it either –
  rephrase, or check that the document was indexed.

## Troubleshooting

| Symptom | Cause and solution |
|---|---|
| A document is missing from the list | Unsupported type, larger than 30 MB, inside a skipped folder (`node_modules`, `.git`…), or a scanned PDF without text. |
| *Embedding error* during indexing | The embedding server is not running or the model is not installed. Start Ollama and run `ollama pull bge-m3`, or switch the search mode to keyword search. |
| The answer ignores the knowledge base | Check that it is switched on in the *Sources* bar. Try the question with *Search* – if nothing relevant is found, rephrase. |
| A website gives few pages | The start address limits the scope to its path. Start higher up, check *robots.txt*, or raise the depth. |
| Watching says *Waiting* | A folder or drive of the knowledge base is not available. It continues by itself when it comes back. |

## Where the data is

Everything lives in `%USERPROFILE%\.flintbox\rag`: the database `rag.db` (SQLite with the documents, the passages, the
keyword index and the vectors), and the uploaded files. Advanced users can open `rag.db` with any SQLite tool; the
*Flintbox RAG* reference guide in the repository describes its tables.

# Glossary

| Term | Meaning |
|---|---|
| **Chunk** (passage) | A piece of a document, about 1600 characters, that is searched and given to the model. Neighbouring chunks overlap by 200 characters. |
| **Embedding** | A vector of numbers that represents the meaning of a text. |
| **Index** | The searchable form of a knowledge base: extracted text, chunks, keyword index and vectors. |
| **BM25** | The classic keyword ranking method of search engines. |
| **Hybrid search** | Keyword search and search by meaning, combined. |
| **RAG** | Retrieval-augmented generation: the model answers from passages that were searched for the question. |
| **Reciprocal rank fusion** | A way to merge result lists by rank rather than by score. |
