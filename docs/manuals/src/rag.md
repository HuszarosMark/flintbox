# Architecture at a glance

<p class="lead">How a question finds its passage. Searching by words alone misses other wordings, and searching by meaning alone misses part numbers. Flintbox RAG does both, joins the lists, and can let a second model sort the best ones.</p>

[[arch:rag]]

Follow the arrows. The shape and the colour of a box say what it is; a dashed arrow is a way that is only taken sometimes.

## The techniques, and where to read more

| Technique | What it does for you | Chapter |
|---|---|---|
| **Structure-aware chunking** | Passages follow headings and pages, and a table keeps its column names in every part | *How a question is answered* |
| **Hybrid search** | BM25 word search and embedding vectors, plus a search for codes and numbers | *Search modes and embeddings* |
| **Reciprocal rank fusion** | Joins the lists by rank, so that scores which cannot be compared do not have to be | *The pipeline in technical detail* |
| **Cross-encoder reranking** | A small model reads question and passage together. In our test the text for the model held the answer for 97 % of 225 questions with it, for 90 % without | *The pipeline in technical detail* |
| **1-bit vectors** | Large knowledge bases are searched roughly first, then exactly, and need far less memory | *The pipeline in technical detail* |
| **Agentic retrieval** | The research chat rewords the question and searches again when the first passages do not answer it | *Asking questions* |
| **Knowledge graph** | Word statistics (NPMI) and community detection (Louvain) show topics, without a language model | *The knowledge graph* |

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

Flintbox RAG is one of the five Flintbox programs. The knowledge bases are shared: a Flintbox conversation can search
them, and Flintbox Data Prep can turn them into training data for Flintbox Model Builder.

!!! note "About the examples"
    The screenshots use demonstration data: a knowledge base called **Pump station handbook**, made from six short
    documents about operating a water pumping station, and a second one made from the source code of a small project. The
    chapter *The knowledge graph* uses a third one, **Station operations**, with the instructions of the same utility.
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
| **Sidebar** | *New question* (<kbd>Ctrl</kbd>+<kbd>K</kbd>), *Knowledge bases*, *Knowledge graph*, the conversation search and your recent questions |
| **Conversation** | Your questions and the answers, with the sources used |
| **Sources bar** | The knowledge bases searched in this conversation and the *Web* switch; **Manage** opens the *Knowledge bases* page |
| **Input box** | Your question, the *Guard* of this conversation (see *Privacy and where data goes*), whether the model thinks first (*Thinking: auto / on / off*) and the model picker |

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
| Pictures | `.jpg`, `.png`, `.webp`, `.heic` and more, see *Pictures* below |
| Source code | Python, JavaScript/TypeScript, Java, C/C++, C#, Go, Rust, PHP, SQL, PowerShell and about twenty more languages |

In folders, everything is indexed recursively, except folders that hold tools rather than content: `.git`,
`node_modules`, `.venv`, `__pycache__`, `build`, `dist` and similar. Files over 30 MB (PDF: 200 MB) are skipped. Scanned
PDF pages are read with the text recognition built into Windows, offline, in the languages whose Windows language pack
includes it.

## Pictures

*Pictures in the folders*, in the details of a knowledge base, says what happens with photos, receipts and screenshots:

- **Leave them out:** only documents are indexed. Knowledge bases made with 1.3.0 or older start with this.
- **Read the text in them:** Windows reads the printed text, on this computer and without a model. This is the setting of new knowledge bases.
- **Read and describe them:** choose a model that can see pictures (for the Flintbox engine, one downloaded with *It should also see pictures* on) and the language you ask in, then press *Save and index*.
  It takes one to three seconds per picture on a graphics card, and only once per picture.

Pictures with text are found very well. Photos are found well among some hundred pictures and only moderately among thousands; for a whole photo
library a photo program is the better choice. With a cloud model, every picture in the folders is sent to that service.

## The knowledge base list and details

[[fig:rag-kb-detail|The knowledge bases. Each card shows the number of documents and chunks and the search mode;
clicking a card opens its details on the right.]]

[[fig:rag-kb-panel|The details of a knowledge base.|55%]]

| Part | What it does |
|---|---|
| **Description** | Editable; the model sees it. |
| **Search mode** | The embedding model. Changing it re-indexes the knowledge base. |
| **Sources** | Every folder, file and website, with **×** to remove one. Drop files onto the box below to upload them, or use *choose files*, *folder*, *network folder (NAS)* or *website*. A file that cannot be read, such as a zip, is refused. |
| **Pictures in the folders** | What happens with pictures, see *Pictures* above. |
| **Refresh** | Indexes what changed since the last run: new, changed and deleted files. |
| **Full re-index** | Processes every document again. Rarely needed. Knowledge bases made with 1.1.0 or older offer it once as **Rebuild this knowledge base**: documents are then read in the new, better way. |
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

For a whole site the crawler also reads its sitemaps. It respects `robots.txt` and *noindex* / *nofollow*, makes at most 6 requests at a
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

Under an answer there may be a line such as **2 statements to check against the sources**. Flintbox has compared the answer with the passages
and the web pages, and found a number, a name, a claim or a web address that they do not hold. Click it to see which, and look it up before you rely on it. No such line
means that nothing was found, not that everything is proven.

Click the line above the answer to see the passages the model received:

[[fig:rag-answer-sources|The passages behind the answer, with the document and its location.]]

### Incognito chat

*Incognito chat* in the sidebar asks your knowledge bases without keeping the conversation: it is only in memory and gone
after *End and forget* or when the program is closed. The knowledge bases themselves stay as they are.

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

# The knowledge graph

A search answers a question you already have. The knowledge graph helps before that: it shows, on one page, what a
collection of documents is about and which things in it belong together.

Open **Knowledge graph** in the sidebar, or press **Graph** in the details of a knowledge base.

[[fig:rag-graph|The graph of *Station operations*: every coloured area is a topic, every dot a term from the documents.]]

## Reading the graph

| What you see | What it means |
|---|---|
| **A dot** | A term of your documents: a phrase (*mechanical seal*), a name, a part number (*MS-42*) or a single word. The larger the dot, the more passages it is in. |
| **A line** | The two terms are in the same passages, more often than chance would explain. A thicker line is a stronger connection. |
| **A coloured area** | A topic: terms that have many connections with each other and few with the rest. It is named after its most connected terms. |
| **A faint line between areas** | A connection between two topics. |
| **Other** | Terms that belong to no topic of three or more. |

Different forms of a word count as one term, in English and in Hungarian: *pump* and *pumps*, *kompresszor* and
*kompresszorokhoz*.

## Looking closer

**Click a term.** Its connections stay bright, the rest steps back, and the panel on the right shows everything about it.

[[fig:rag-graph-term|The term *feed pump* is chosen: its topic, the terms it appears with, and the passages.]]

- **Appears together with** lists the connected terms, the strongest first. Click one to see only the passages that
  contain **both** – this is the reason for the line. Double-click it to go on to that term.
- **Passages** shows the text with every mention marked.
- **Documents** lists the documents the term occurs in.
- **Ask about it** opens a new question with this knowledge base selected and the question already written. If you chose
  a second term, it asks how the two are connected. Change it as you like, then press <kbd>Enter</kbd>.

**Click a topic,** in the picture or in the list on the right, to see only that topic, enlarged, with all its terms.

[[fig:rag-graph-topic|One topic opened. The list on the right shows its terms.]]

| To do this | Use |
|---|---|
| Find a term | *Find a term*: matching terms stay bright while you type; <kbd>Enter</kbd> goes to the first |
| See what one document contributes | the list *All documents* |
| See more or fewer terms | *Main terms* (40), *More terms* (80), *Many terms* (140) |
| Zoom and move | the mouse wheel, dragging, or the buttons at the bottom right; the last one shows everything again |
| Go back | <kbd>Esc</kbd>, or a click on the empty background |

When you look from far away, only the most frequent terms keep their label. Zoom in, or point at a dot, to read the others.

## Where the connections come from

Flintbox counts; it does not guess. It reads the indexed passages, picks the terms that say something about their subject,
and connects those that share passages. No language model, no graphics card and no network are used. This has three
consequences:

- **Every line can be checked.** The passages behind it are one click away.
- **It is quick.** A few thousand passages take a few seconds, and the result is kept until the knowledge base changes.
  Of very large knowledge bases an even sample of 6,000 passages is read; the panel says so.
- **It does not know what a connection means.** That *feed pump* and *mechanical seal* are connected is a fact; that the seal
  is a part of the pump is something you read in the passages – or ask the model.

### Example: getting to know unfamiliar documents

You have been given the operating instructions of a water utility and do not know where to start.

1. Index the folder and open its graph. The topics on the right are your table of contents.
2. Click the topic about the feed pumps. Its terms name what matters: the converter, the seal, the energy consumption.
3. Click *feed pump*, then *mechanical seal*. The passage says how a worn seal shows and what to do.
4. Press **Ask about it** to let the model explain the connection, with sources.

!!! tip "The graph also shows gaps"
    A topic you expected and do not see is a sign that documents are missing from the knowledge base, or that a file could
    not be read. A term that stands in the wrong topic often leads to a document that was filed in the wrong folder.

# How a question is answered

Knowing what happens between your question and the answer explains why some questions work better than others, and
what to change when an answer misses.

## 1. Indexing: from documents to chunks

When a knowledge base is indexed, every document goes through these steps:

1. **Extraction.** The text is taken out of the file: PDF pages (scanned ones by text recognition), Word headings,
    paragraphs and tables, slides with their notes, spreadsheets as tables, HTML without its markup, source code as it is.
2. **Chunking.** The text is cut into **chunks of up to about 400 characters** (800 without an
    embedding model), at headings and paragraphs where possible.
    Each chunk starts with the place it is from, such as `[page 3] Travel rules › Hotels`. A long table is cut between
    rows, and every part repeats the column names.
3. **Keyword index.** Every chunk enters a full-text index (SQLite FTS5) that knows which words occur in which chunks.
    Accents are folded, so `kotes` also finds `kötés`.
4. **Vectors** (with an embedding model). Every chunk is turned into a list of numbers – 1,024 of them with bge-m3 –
    that encodes its meaning. They are computed in batches of 32 and stored next to the text.

A 20-page PDF gives about 120–160 chunks. A knowledge base of a few thousand documents has tens of thousands of chunks,
which is still searched in a fraction of a second.

## 2. Searching: lists merged, then ranked

For a question, these searches run:

| Search | How it finds | Takes |
|---|---|---|
| **Keyword** | The question's important words are looked up in the index. Common words (*the*, *and*, *a*, *és*, *hogy*…) and words shorter than 3 letters are left out. Long words also match their other forms: words of 7+ letters match on their beginning without the last 3 letters, words of 5–6 letters match as a prefix. Chunks are ranked by BM25: rare words that occur often in a chunk count most. | the best 40 |
| **Identifiers** | Part numbers, error codes and versions (`E12`, `KX-40`, `3.11`) are looked up exactly as written. | the best 10 |
| **Meaning** | The question is turned into a vector by the same embedding model, and the chunks with the most similar vectors are taken (cosine similarity). | the best 40 |

The lists are merged by **reciprocal rank fusion**: every chunk gets a weight / (60 + its rank) from each list it is in,
and the scores are added. The weight is 1 for keywords, 1.5 for meaning and 2 for identifiers. Every step with its reasons is in the next chapter,
*The pipeline in technical detail*.

With the **ranking model** (see *Search modes and embeddings*), the first chunks (up to 24) are then read once more together with
the question and sorted by how well they answer it. The **best 8** go to the model, with their document name and position (*part 3 of 12*) and the
chunk before and after each, up to about 9,000 characters in all. So the search can look for small, exact places, and the model still
sees what stands around them.

### Example: why both searches matter

The question `pump running empty` against the *Pump station handbook*:

- **Keyword** search finds *pump* everywhere, but *running empty* occurs nowhere: the handbook says *dry run*. The best
  keyword hits are about pumps in general.
- **Meaning** search places *running empty* close to *dry run* and *without water*, and ranks *01 Dry-run protection*
  first.
- After fusion, *01 Dry-run protection* is first: high in the meaning list, present in the keyword list.

The other way round, a question with an exact code – `alarm E-217` or `register 40110` – is found by the keyword search,
where meaning search is vague. Together they cover both.

## 3. Answering: the research chat

The model receives the passages as numbered sources and the instruction to answer only from them, citing each
statement. If the first passages do not answer the question, it searches again with other words – you see each search
as a line in the answer. Only when the knowledge bases do not have the answer, and only with *Web* switched on, does
it search the web. Asked something the sources do not cover, it says so.

# The pipeline in technical detail

<p class="lead">What happens at every step, with the exact numbers, the reason for each choice, and what runs at the same time. You do not need this
chapter to use Flintbox RAG. It is for those who want to know, compare or tune.</p>

There are two pipelines. **Indexing** runs when documents change and may take minutes. **Searching** runs for every question and must be quick. So
all work that can be done ahead belongs to indexing.

## Indexing, step by step

[[arch:ragindex]]

| Step | How | Why this way |
|---|---|---|
| **1. Find what changed** | Files by their modification time, web pages by a SHA-1 of their text. Unchanged ones are skipped. | Reading and embedding cost the most. A refresh of an unchanged folder takes seconds. |
| **2. Read** | Every format becomes plain text with three marks: headings (`# …`), tables (one line per row, the cells between vertical bars) and places (`[page 3]`, `[slide 2]`, `[sheet Prices]`). A PDF page with fewer than 15 letters and digits counts as scanned and goes through the text recognition of Windows, up to 300 pages per PDF. Headers and footers that more than 60 % of the pages share are dropped. | The next step needs to know where a section, a table or a page begins. A footer on every page would match every search. |
| **3. Cut** | Chunks of at most about 400 characters, 800 without an embedding model; see below. | A vector stands for the whole chunk. The fewer topics in it, the more exact it is. |
| **4. Embed** | Title and chunk go to the embedding model, 32 chunks per request. Models trained with task prefixes get them (*nomic*, *E5*; *mxbai* for questions only). | The title says what a chunk is about when its text does not. Batches use the graphics card better than single texts. |
| **5. Store** | One SQLite file: the text, a full-text index (FTS5) and the vector, brought to length 1, as 32-bit numbers. Each document is one transaction. | No database server to install. After a crash a document is there in its old or its new form, never half. With vectors of length 1, cosine similarity is a plain dot product. |

### How a text is cut

The size is only a limit. The structure of the document decides first:

1. A chunk ends before a **heading** when it already has a third of the size, and at a **new page or slide** likewise. Very short sections stay
   together, because a chunk with ten words has little to be found by.
2. The first line says **where the chunk is from**: `[page 3] Travel rules › Hotels`. *Breakfast is included* alone says nothing; with
   its headings it can be found and cited.
3. A **table** is cut between rows, and every part repeats the column names. Without them, `| KX-40 | 12 | 3.5 |` would be three meaningless values.
4. A **paragraph** that is too long is cut at line breaks, then at the ends of sentences, and only then in the middle. Neighbouring pieces overlap by up to a tenth of the
   size (40 characters of 400), so that a thought on the border is not lost.
5. Pieces of 20 characters or less are dropped. A picture with a short label is kept.

### Why 400 characters

Small chunks are found better, large ones tell the model more. Flintbox separates the two: it **searches in small chunks and
gives the model their surroundings** (step 6 of the search). Measured on 90 questions, with an embedding model and without the ranking model:

| Chunk size | The answer is in the 9,000 characters for the model |
|---|---|
| **400** | **97 %** |
| 800 | 90 % |
| 1,600 | 89 % |

Without an embedding model it is the other way round, 800 is best: a search by words needs several of the question's words in the same chunk.

## Searching, step by step

[[arch:ragsearch]]

| Step | How | Why this way |
|---|---|---|
| **1. By words** | Full-text index, ranked by BM25; at most 16 words joined with OR; the best 40 of all chosen knowledge bases together | Exact, needs no model, and strong with names and technical terms |
| **2. By identifier** | Up to 8 part numbers, codes and versions from the question, exactly as written; the best 10 | The word search would split `KX-40` into `kx` and `40` and drop both, because they are shorter than three characters |
| **3. By meaning** | The question's vector is compared with all vectors; the best 40 of all chosen knowledge bases with the same embedding model together | Finds other wordings and other languages |
| **4. Join** | Reciprocal rank fusion | The scores of the lists cannot be compared, their ranks can |
| **5. Rank again** | The ranking model reads the question with up to 24 chunks | The most accurate judgement, too slow for all chunks |
| **6. Widen** | The best 8, with the chunk before and after each, up to 9,000 characters | Found by small chunks, answered from larger ones |

### Joining the lists: reciprocal rank fusion

BM25 gives scores such as 14.2, cosine similarity such as 0.71. Adding them would be meaningless, and scaling them depends on the question. Rank
fusion looks only at the place in each list. The first place has the rank 0:

`score = 1 / (60 + rank by words) + 2 / (60 + rank by identifier) + 1.5 / (60 + rank by meaning)`

A list that does not have the chunk adds nothing. Three examples:

| Chunk | Calculation | Score |
|---|---|---|
| First by meaning, fifth by words | 1.5/60 + 1/64 | **0.0406** |
| First by identifier only | 2/60 | 0.0333 |
| First by words only | 1/60 | 0.0167 |

- **The 60** is the usual value for this method. It makes the lists flat: being found by two searches counts more than the first place in one.
- **Identifiers count double**, because whoever writes `E-217` means exactly that.
- **Meaning counts one and a half times**, because it also finds what is worded differently.

### The ranking model: reranking

The embedding model is a *bi-encoder*: it turns question and chunk into vectors **separately**. That is why the chunks can be prepared and
thousands be compared at once. The price is accuracy, for the chunk's vector was made without knowing the question.

The ranking model is a *cross-encoder*: it reads question and chunk **together** and gives one number for how well the one answers the other. It notices
that a passage has the right words but answers something else. Nothing can be prepared, so it only gets the best results of step 4.

| Property | Value | Why |
|---|---|---|
| Model | `bge-reranker-v2-m3`, Q4_K_M, 438 MB | Multilingual, free licence (Apache 2.0), small enough for a processor |
| Reads | Up to 24 chunks: 9,600 characters in all, but always at least 12; at most 2,400 of each | 12 → 24 raised the hits on 90 questions from 89 to 96 %; 48 take twice as long and are no better |
| Runs on | The processor, with half of its threads and at most 8 | The graphics memory stays free for the chat model |
| Time | About 3 seconds more per search on a laptop (i7-11800H) | It reads all the text of 24 chunks; comparing vectors is only arithmetic |
| Starts | With the first search that needs it; stops after 10 idle minutes | No memory in use while nobody asks. The first question takes longer |
| When it fails | The order of step 4 is used, and it is tried again after 5 minutes | A search must never fail because of an extra |

Its order **replaces** that of step 4; the two are not mixed. What it did not read stays behind what it read.

### Large knowledge bases: 1-bit vectors

A vector of bge-m3 has 1,024 numbers, which is 4 kB per chunk. Up to 256 MB, about 65,000 chunks, a knowledge base stays complete in memory and is compared
exactly. Above that, Flintbox keeps only the **sign of each number**, 1/32 of the size. Comparing signs is very fast but rough. So it only
chooses 800 candidates, whose complete vectors are then read from the disk and compared exactly. All knowledge bases together may use about 1 GB; the one that was not
used for longest gives way first.

There is no approximate index such as HNSW: at this size it is not needed, it would take more memory, and it would have to be maintained with every change.

### Surroundings

For each of the 8 results Flintbox also takes the chunk before and after, the best result first, as long as everything fits into 9,000 characters. Chunks that touch
become one excerpt, without the doubled overlap. Table rows get no neighbours: the row next to them is about something else.

### From excerpts to the answer

Your question is searched **before** the model starts, so even a small model that does not use tools well gets the passages. They are numbered and marked as
outside text (see *Privacy and where data goes*). If they are not enough, the model searches again in other words. Such a search returns 6 results unless the model asks for
another number (15 at most), within half the context length of the chat model counted in characters, at least 3,000 and at most 14,000.

## What runs at the same time, and what does not

| Part | At the same time | Why |
|---|---|---|
| **Pages of a website** | 6 requests per site | Quick, without burdening the site |
| **Embedding** | 32 chunks in one request, one request after the other | The model server computes them together; more requests would only wait there |
| **Picture descriptions** | 2 at a time; the text in pictures is read ahead for 20 | A vision model on a small graphics card has no room for more |
| **Ranking model** | 4 chunks at a time, on up to 8 threads | Uses the processor without blocking the computer |
| **Comparing vectors** | All chunks in one calculation (NumPy) | A single matrix product |
| **Several knowledge bases** | Each has its own index run | They do not depend on each other |
| **Searching while indexing** | Yes | SQLite's write-ahead log lets others read while one writes |
| **Documents of one knowledge base** | No, one after the other | The embedding model is the bottleneck, and a stopped run has a clear state |
| **The searches by words, identifier and meaning** | No, one after the other | Together with embedding the question they take under 0.1 s in the measurement; the ranking model takes 3 s |
| **Several searches by the model** | No, one after the other | The model decides about the next one from the result |

All of this happens in the background: the window stays usable while documents are indexed.

## When a part is missing

| Missing | What happens |
|---|---|
| No embedding model chosen | Search by words and identifier; the chunks are 800 characters long |
| The embedding server does not answer a search | Search by words and identifier for this question |
| The embedding server fails while indexing | The run stops with a message. Finished documents stay, the rest follows with the next run |
| The ranking model is not there or fails | The order of the rank fusion |
| A network folder is gone | Its documents stay in the knowledge base and can be searched |

## How good it is, and what was not taken

Measured with 225 questions in Hungarian and English. *Found* means that the exact passage with the answer is in the text the chat model gets.

| | Found | Time per search |
|---|---|---|
| Without the ranking model | 90 % | under 0.1 s |
| **With the ranking model** | **97 %** | 3.1 to 3.4 s |

With the passage there, Qwen4-35B-A3B gave a right answer to 96 % of the questions, with thinking to 99 %. When an answer is wrong, it is therefore most often the search that missed.

| Tried | Result | Decision |
|---|---|---|
| Three wordings of each question, searched separately | 2 % more on one set, none on the other, one second slower | Not taken |
| 36 or 48 chunks for the ranking model | Not better, up to twice as slow | Stays at 24 |
| Chunks of 1,600 characters | Fewer answers fit into the text for the model | 400, or 800 without an embedding model |

The questions, the scripts and all results are in the repository: *docs/search-test.md* and *scripts/rag_eval*. Your documents are different; judge by your own questions.

## What you can change

| Setting | Where | Effect |
|---|---|---|
| Embedding model | Details of a knowledge base › *Search mode* | Adds the search by meaning; everything is embedded again |
| Ranking model | *Knowledge bases* › *Rank the results again with a small model* | 90 → 97 % found in our test, about 3 seconds more |
| `rag.k` (8) | `config.json` | Number of results for the first search of a question |
| `rag.max_chars` (9,000) | `config.json` | Characters for the model. More helps only if its context has room |

# Search modes and embeddings

Every search combines two methods, and the results are merged:

| Method | Finds | Needs |
|---|---|---|
| **Keyword search** (always on) | Passages that contain the words of the question, ranked by how rare and how frequent those words are (BM25). Long words also match their other forms: `restarting` finds `restart`. | nothing |
| **Search by meaning** (optional) | Passages that *mean* the same, even in other words or another language: `pump running empty` finds *dry-run protection*. | an embedding model |

The two result lists are merged by *reciprocal rank fusion*: a passage that ranks high in either list, or fairly high
in both, wins. The best eight passages go to the model (up to about 9000 characters).

## The ranking model

A small extra model can check the first results: it reads the question together with each passage and puts the best
answers on top. In Flintbox's own test with 225 questions, the text for the model
held the answer for 97 % of them with it and for 90 % without.

1. Open **Knowledge bases**. Above the list, press **Download** (438 MB) in the note about more accurate answers.
2. When it has arrived, a switch takes the place of the note: *Rank the results again with a small model*.

It runs on the processor, so the graphics card stays free for the chat model. Expect about three seconds more per
question on a laptop processor. It works for all knowledge bases, with and without an embedding model.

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

For a folder on a NAS or another computer, click **network folder (NAS)** and enter its address, such as `\\NAS\documents`. If the NAS
needs a password, open the folder in the Windows Explorer once, sign in and tick *Remember my credentials*: Flintbox uses that sign-in.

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

# Worked examples

## Example 1 – A maintenance handbook that answers questions

**Goal.** Operators ask the pump station handbook in their own words.

1. **New knowledge base** › name `Pump station handbook`, description `Operation and maintenance of the North reservoir
    pumping station`.
2. **Search mode:** `bge-m3` (operators write *pump running empty*, the handbook says *dry run*).
3. **Folder…** › the handbook folder. **Create and index.**
4. Check with **Search**: `restart after dry run` should show *02 Venting and restart* first.
5. **New question**: `The pump stopped with a dry-run alarm. What should I check before restarting it?`

The answer combines three documents with their numbers (see *The research chat*). Switch on **Watch for changes** so
that an updated procedure is searchable seconds after it is saved.

## Example 2 – Product documentation from a website

**Goal.** Answers from a manufacturer's online manual, always current.

1. **New knowledge base** › name `Controller docs` › add `https://docs.example-plc.com/manual/` with **Whole site**.
2. Choose `bge-m3`; **Create and index**. The progress bar counts the pages.
3. Ask: `Which Modbus registers hold the pump run hours?`
4. Once a month, press **Refresh**: only pages whose text changed are indexed again; pages that disappeared are
    removed.

!!! tip "Start at the right address"
    `https://docs.example-plc.com/manual/` indexes the manual; `https://example-plc.com/` would index the shop, the
    news and the careers pages too. Start as deep as the content you want.

## Example 3 – Your code as a knowledge base

**Goal.** Questions about a code base without opening an editor: *Where is the alarm limit read?*

1. **New knowledge base** › name `pump-monitor source` › **Folder…** › the project folder. Folders such as `.git`,
    `node_modules`, `.venv` and `build` are skipped by themselves.
2. Search mode *keyword* is often enough for code (identifiers are exact words); `bge-m3` helps for questions in plain
    language.
3. In Flintbox, tick the knowledge base in the side panel's *Context* tab: the agent then looks things up while it
    works, without reading every file.

## Example 4 – Comparing your documents with the web

**Goal.** Check whether your handbook's limits match the manufacturer's current recommendations.

1. In the *Sources* bar, select *Pump station handbook* and switch on **Web**.
2. Ask: `Compare our dry-run protection settings with the pump manufacturer's current recommendation.`

The model searches the handbook first, then the web, and cites both: *[1]* for the handbook, the address for web pages.
Contradictions are named – the *Contradictions* suggestion card asks for exactly this.

# Choosing models for RAG

## The chat model

The chat model reads the passages and writes the answer. Because the passages carry the facts, a small model does
well: a 4–8B instruction-tuned model with a context of at least 16k tokens answers most questions correctly. Models
that reason (Qwen3 and similar) rephrase their searches better when the first passages miss. Larger models write
better summaries of many sources.

To run a large mixture-of-experts model on a small graphics card, *New model connection* offers **PolyStrata** here as
well: it installs the engine, downloads the model and chooses it. The *Flintbox User Manual*, chapter *PolyStrata*,
explains the choices.

## The embedding model

| Your documents and questions | Recommended |
|---|---|
| Hungarian, German or mixed languages | `bge-m3` |
| English only, little memory | `nomic-embed-text` |
| English only, best quality | `mxbai-embed-large` |
| Source code, exact identifiers | keyword search is often enough |

Flintbox adds the special prefixes some embedding models were trained with (*search_query:*, *passage:*…) by itself.
The embedding model runs separately from the chat model – in Ollama both can be loaded at once; bge-m3 needs about
1.2 GB of memory.

[[fig:rag-settings-models|*Settings › Models* in Flintbox RAG: the same connections as in Flintbox. The chat model is
chosen here; the embedding model per knowledge base.]]

# Organising knowledge bases

[[fig:rag-kb-list|Several focused knowledge bases: each card shows its documents, chunks and search mode.]]

- **One topic per knowledge base.** *Pump station handbook*, *Controller docs* and *pump-monitor source* separately
  are better than one *Everything*: you choose per conversation, and the model sees which source a passage came from.
- **Write a description.** The agent in Flintbox reads it to decide when to search a knowledge base.
- **Keep sources clean.** Drafts, old versions and duplicates make the search return outdated passages. Index the
  current folder, not the archive.
- **Size.** Tens of thousands of chunks per knowledge base are fine. The vectors stay in memory after
  the first search, so collections with hundreds of thousands of chunks are searched quickly too.

# Privacy and where data goes

- Documents are read where they are; only their text, the index and the vectors are stored, in
  `%USERPROFILE%\.flintbox\rag\rag.db`.
- With a local chat model and a local embedding model, nothing leaves your computer except the websites you choose to
  index and, with *Web* on, the web searches.
- With a cloud model, the passages found for each question are sent to that service with the question.
- **Text from outside is treated as data.** A document or website can contain sentences meant to steer AI models. The
  guard marks such text, shows warning signs, and asks before the model opens a web address that did not appear in the conversation. Your keys
  never leave in a web request.
- **The Guard menu** below the input box switches it on or off **for the open conversation**, at any time. A new conversation starts as set in
  Flintbox. The two do not affect each other afterwards: switched off here, it stays on in Flintbox and in your other conversations. Leave it
  on unless it gets in the way. There is no *Ask before changes* here, because the research chat cannot change files or run commands.
- **Keys** are encrypted for your Windows account, other programs cannot use the program's local address without its
  access token, and an audit log records what was done. The *Flintbox User Manual*, chapter *Security and privacy*,
  explains all of it, including rules for companies.

# Frequently asked questions

**How do I make the model use only my documents?**
Switch **Web** off in the *Sources* bar. The model then answers only from the selected knowledge bases, or says it
did not find the answer.

**The answer is wrong although the document has the right text. Why?**
Try the same words with **Search**. If the right passage is not among the first eight, the model never saw it:
rephrase with the document's words, add an embedding model, or download the ranking model.

**Can I index scanned PDFs?**
Yes. Pages without text are read with the text recognition built into Windows; nothing is installed or sent anywhere.
Printed text works well. Handwriting and poor scans give errors, and tables in scans lose their columns.

**Can I search my photos?**
Yes, up to some hundred pictures: let a model that can see describe them (see *Pictures*). For text in pictures no model is needed.

**Can two people use the same knowledge base?**
Each Flintbox installation has its own index. Point both at the same shared folder with *Watch for changes*: each keeps
its own index current.

**Can Flintbox Data Prep use my knowledge bases?**
Yes. Select them under *Sources* in Data Prep: their indexed text becomes training data.

**How large can a knowledge base be?**
There is no fixed limit; files over 30 MB (PDF: 200 MB) are skipped, and each website stops at 3,000 pages unless you raise the
limit. Search stays fast with hundreds of thousands of chunks.

**Does the knowledge graph change the answers?**
No. It is a way to look at a knowledge base. Search and answers work the same with or without it.

**Why is a word I expect missing from the graph?**
It occurs only once, it is in more than half of the passages (then it says little about any of them), or other terms were
more telling. Choose *Many terms*, or use **Search**, which finds every word.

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
| A document is missing from the list | Unsupported type, larger than 30 MB (PDF: 200 MB), or inside a skipped folder (`node_modules`, `.git`…). |
| *Embedding error* during indexing | The embedding server is not running or the model is not installed. Start Ollama and run `ollama pull bge-m3`, or switch the search mode to keyword search. |
| The answer ignores the knowledge base | Check that it is switched on in the *Sources* bar. Try the question with *Search* – if nothing relevant is found, rephrase. |
| *… documents could not be read* after reading a website | PDF or Office files of the site are damaged or protected with a password; the message names them. Save them without the password and add the files themselves. |
| A website gives few pages | The start address limits the scope to its path. Start higher up, check *robots.txt*, or raise the depth. |
| Text from a web page or a wide table is not found | Knowledge bases made before version 0.24.19 may lack a part of long table rows. Press **Rebuild this knowledge base** once. |
| Watching says *Waiting* | A folder or drive of the knowledge base is not available. It continues by itself when it comes back. |

## Where the data is

Everything lives in `%USERPROFILE%\.flintbox\rag`: the database `rag.db` (SQLite with the documents, the passages, the
keyword index and the vectors), and the uploaded files. Advanced users can open `rag.db` with any SQLite tool; the
*Flintbox RAG* reference guide in the repository describes its tables.

# Glossary

| Term | Meaning |
|---|---|
| **Chunk** (passage) | A piece of a document, up to about 400 characters, that is searched. The model gets it with its neighbours. |
| **Embedding** | A vector of numbers that represents the meaning of a text. |
| **Knowledge graph** | A picture of the terms of a knowledge base and of which ones appear together. |
| **Index** | The searchable form of a knowledge base: extracted text, chunks, keyword index and vectors. |
| **BM25** | The classic keyword ranking method of search engines. |
| **Hybrid search** | Keyword search and search by meaning, combined. |
| **RAG** | Retrieval-augmented generation: the model answers from passages that were searched for the question. |
| **Reciprocal rank fusion** | A way to merge result lists by rank rather than by score. |
