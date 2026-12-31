# Flintbox Data Prep

Flintbox Data Prep turns **web sites, documents, knowledge bases and Hugging Face datasets** into training data. You
choose the sources, what the data is for (the **training type**) and a **folder**; your local language model cleans the
text and writes it in the format that training needs. Flintbox Model Builder reads the folder.

Nothing here trains, so the local model can use the GPU while Data Prep runs.

**Contents:**
1. [Sources](#1--sources)
2. [Training type](#2--training-type)
3. [Cleaning and examples](#3--cleaning-and-examples)
4. [The local model and its instructions](#4--the-local-model-and-its-instructions) · [Data assistant](#data-assistant)
5. [Output folder](#5--output-folder)
6. [Folder format](#6--folder-format)
7. [Using the folder](#7--using-the-folder)

Related: [Flintbox RAG](rag.md) (the crawler and knowledge bases) · [Flintbox Model Builder](model-builder.md) ·
[Model Builder › Results](model-builder-results.md) · [Architecture](architecture.md)

## 1 · Sources

Any combination of:

- **Web sites.** Paste an address. It is crawled the same way Flintbox RAG crawls: every page below that address on the
  same site, seeded by the site's sitemaps, respecting robots.txt. Per site: how deep to follow links (all pages, this
  page only, 1–3 links deep) and the most pages to read (500 by default). Pages that could not be downloaded are counted
  in the log by reason. The address of a single article gives that one page: for more, enter the address above it, such as `…/blog/`.
  The number of pages of each site is in the log – look at it before you train. Some sites refuse automated downloads altogether (Wikipedia answers HTTP 403): use a Hugging
  Face dataset of them instead (`wikimedia/wikipedia`), or save the pages and add them as files.
- **Files and folders:** txt, md, pdf, docx, html, source code. They are read the same way as in Flintbox RAG.
- **Flintbox conversations** (chat and preference types): the chats you choose become chat examples as they are – the
  agent's real answers, one example per request, with the tool calls and tool results unless you turn *Keep tool calls*
  off. The model writes nothing for them. This is how a model learns your working style and tool use.
- **Flintbox RAG knowledge bases:** the already extracted text of their documents and web pages.
- **Hugging Face datasets**, streamed, mixed by **weight** (weights 3 and 1 give 75 % and 25 %), up to an **amount** in
  million tokens (about 4.2 characters per token). They need the training environment (Flintbox Model Builder › Adapt a model › Training environment).
  *field* is the column with the text; a wrong one is named in the log, with the columns there are.
  For the chat and preference types, datasets whose rows are questions with answers (or `messages`) become chat examples as they are; from
  datasets that are only text, the model writes examples only when no other source gave any text.
  Presets: FineWeb-Edu, TinyStories, Hungarian and English Wikipedia, Cosmopedia.

## 2 · Training type

The training type decides the **format** of the data.

| Training type | Format | Typical use |
|---|---|---|
| **QLoRA** (most used) | chat examples | LoRA on a 4-bit quantized base model – the least VRAM per model size |
| **LoRA** | chat examples | Low-rank adapters on a 16-bit base model |
| **DoRA** | chat examples | Weight-decomposed LoRA, often a little better than LoRA at the same rank |
| **Full fine-tuning** | chat examples | Every weight of a small model learns |
| **Continued pretraining** | clean text | An existing model reads your domain text to learn its facts and words |
| **New model** | clean text | From scratch, inherited layers or distillation in Flintbox Model Builder |
| **Preference tuning (DPO / ORPO)** | preference pairs | A better and a worse answer to the same question |

Every folder also holds the cleaned text, so a chat folder can train *continued pretraining* and *new model* as well, and
a preference folder can train every type (it holds the chat examples too). The manifest lists this as `suits`.

## 3 · Cleaning and examples

**Clean with rules** (on by default), applied to every source:

- Unicode normalisation, control characters out, one space between words, lines broken in the middle of a sentence
  joined again, words hyphenated across lines rejoined.
- Page furniture out: short lines such as cookie notices, “share”, “log in”, “read more”, “all rights reserved”
  (English, Hungarian, German).
- Site-wide boilerplate out: a line that appears on many pages of the same site (menus, footers, sidebars).
- Documents dropped when they are too short (**shortest document**, 200 characters by default), have too few letters,
  broken encoding, mostly repeated lines or mostly menu-like short lines.

**Remove duplicates** (on by default): the same document twice (ignoring case, spaces and punctuation), and long
paragraphs that already appeared elsewhere.

**Clean with the local model** – *Off*, *Web pages* (default) or *All text*: the model rewrites each page into clean
running text, keeping the content word for word in its original language and dropping navigation, ads, link lists and
footers. Pages with no real content are dropped. Long documents are cleaned in pieces of about 6,000 characters. When
the answer is clearly not a cleaned version of the input (much longer, or a chatty reply), the rule-cleaned text stays.

**Chat examples** (chat and preference formats). The cleaned text is cut into pieces of about 3,500 characters; from each
the model writes question–answer pairs:

| Setting | Default | Meaning |
|---|---|---|
| Questions per piece | 3 | 1–8 |
| Answer style | Balanced | *Short* (1–3 sentences), *Balanced* (2–6), *Detailed* (paragraphs, lists) |
| Evaluation share | 5 % | Examples kept apart for testing; the same question always lands on the same side |
| At most | 0 (all) | Pieces used, spread evenly over the text |
| System message | empty | Added as the first message of every example – the role the trained model gets |

Every pair is **checked** before it is written; the reasons a pair was removed are counted in the manifest:

- the answer is valid JSON from the model (a second, firmer request is made once when it is not)
- *grounded*: at least half of the answer's content words (compared by their first five letters, so inflected Hungarian
  and German words match) occur in the source piece – otherwise “not in the source”
- the question makes sense on its own: no “the text”, “the excerpt”, “according to the document”, “a szöveg”…
- not too short or too long, and no question twice

**Preference pairs.** *Chosen* is the grounded answer above; *rejected* is the model's answer to the same question
**without** the source text. Pairs whose two answers are nearly the same (more than 60 % shared words) are dropped. Then
the model **judges** the rejected answer against the source: the pair stays only when it is clearly worse – wrong,
missing an important fact, “I don't know”, or vague where the source is specific. For questions that general knowledge
answers well (common programming facts, for example) the pair is dropped (“answer without the text is as good”), because
it would teach the model nothing or the wrong thing.

## 4 · The model and its instructions

Data Prep uses the model chosen in **Settings › Models** (shared by every Flintbox program), or another connection
chosen in the **Model** panel for Data Prep only. *Check it answers* sends a one-word request.

| Setting | Default | Meaning |
|---|---|---|
| Connection, Model | as in Settings › Models | Which model does the work. A faster one on another computer (a rented GPU, a paid service) only has to be added in *Settings › Models › New connection* |
| Connection: a rented machine | – | Flintbox starts the model on a [rented GPU](rented-machines.md#use-it-in-data-prep) for this preparation and stops the machine afterwards |
| Requests at a time | 2 | 2 suits one local GPU. A rented GPU or a service answers many at once: 16 to 64 (at most 64) |
| Price per hour | 0 | Optional. The run then shows its cost so far and the cost of the rest of the stage |
| Send my files and knowledge bases too | off | Shown for a model on another computer. Off: a setup whose own files or knowledge bases the model would read does not start; web pages and Hugging Face data may go there |

**When the model fails.** An answer cut off at the length limit counts as a failure, not as a finished piece. A piece
whose answer failed keeps the rule-cleaned text (or gives no examples) and is not cached, so preparing again asks for it
once more; the log counts them. When the model stops answering (failures in a row, at least 5 or as many as the requests
at a time), the run stops with an error instead of going on without it. What was finished is in the cache.

**Stop** also ends the requests that are on their way. The page shows *Stopping…* until the files are closed; only then can
another preparation start.

The model works with three **fixed instructions**, shown read-only in the program:

- **Cleaning** – return only the real content, word for word; answer `NONE` for pages without content.
- **Writing examples** – self-contained realistic questions of mixed kinds, answers based only on the excerpt, in the
  excerpt's language, a JSON array and nothing else.
- **Rejected answer** – answer from general knowledge, briefly, without mentioning a source.
- **Checking a pair** – compare the answer written without the source with the source: `worse` or `equal`, as JSON.
  An unreadable verdict counts as `equal`, so a doubtful pair is left out.

Thinking is switched off (`chat_template_kwargs.enable_thinking = false`) and the temperature is low (0.1 for cleaning,
0.3 for examples, 0 for checking). Every answer is cached in the folder (`cache/llm/`), keyed by the model,
the instruction and the input: a stopped or repeated preparation continues where it was, and changing a setting only
asks the model about what changed.

### Data assistant

The chat at the top of the right side: the same local model, with web access and image understanding. Ask it to

- **find sources** – “find good Hungarian pages about heat pumps and add them”: it searches the web, checks the
  promising pages with `check_site` (reachable?, robots.txt, language, how much real content, how many pages lie below
  the address, a sample of the clean text) and adds the good ones with `add_sources` (depth and page limit included);
- **review** what you added – it reads the pages and says what is useful, what is marketing or noise, what refuses
  automated downloads (and suggests a Hugging Face dataset instead, for Wikipedia for example), and removes bad sources
  with `remove_source`;
- **review the result** after a preparation – `get_result` gives it the counts, what was removed and why, and sample
  examples: is it enough for QLoRA, is it clean, what is missing;
- **set the options** – training type, cleaning, questions per piece, answer style, system message (`set_options`);
- **look at images** – attach or paste a screenshot (of a site, a table, an error) and ask about it.

It never starts the preparation: *Prepare the data* is your button. It mentions when a site's terms may not allow
reuse for training. How the assistants work: [Model Builder › Training assistant](model-builder.md#5--training-assistant).

## 5 · Output folder

By default `~/.flintbox/dataprep/folders/<name>`, with a number (`<name>-2`) when another saved setup of that name has its data there; **Choose** any other folder (another drive, for large data). It must be
empty, new, or a folder prepared here before – a non-empty foreign folder is refused. **Prepare again** rewrites the
data files but keeps the cache.

The setup (sources, type, settings, folder) can be **saved** under its name; saved setups live in
`~/.flintbox/dataprep/projects.json`. Finished folders are remembered in `~/.flintbox/dataprep/folders.json`, which
Flintbox Model Builder uses to list them.

After a run: the counts, what was removed and why, **Look at examples** (the first records of every file), **Open
folder** and **Train with it in Flintbox Model Builder**.

## 6 · Folder format

Format `flintbox-data`, version 2. All data files are UTF-8 JSON Lines (one JSON object per line).

```
<folder>/
  flintbox-data.json          the manifest (below)
  text/local.jsonl            files and knowledge bases      {"text", "source": "local", "title", "path"}
  text/web.jsonl              crawled web pages              {"text", "source": "web", "title", "url"}
  text/hf.jsonl               Hugging Face text              {"text", "source": "hf", "dataset"}
  chat/train.jsonl            chat examples                  {"messages": [...], "meta": {...}}     chat, preference
  chat/eval.jsonl
  preference/train.jsonl      preference pairs               {"prompt", "chosen", "rejected", "meta"}  preference
  preference/eval.jsonl
  raw/web.jsonl               the crawled pages before cleaning {"url", "title", "text"}
  cache/llm/                  the model's answers
  hf_spec.json, hf_progress.json   the Hugging Face download (when used)
```

A chat example:

```json
{"messages": [{"role": "system", "content": "You explain heat pumps."},
              {"role": "user", "content": "Why does a heat pump need a backup heater in very cold weather?"},
              {"role": "assistant", "content": "In very cold weather its efficiency drops, so …"}],
 "meta": {"source": "web", "title": "Heat pumps", "url": "https://example.com/heat-pumps"}}
```

The system message is present only when one was set. A preference pair uses the conversational format of TRL's
`DPOTrainer` / `ORPOTrainer`:

```json
{"prompt": [{"role": "user", "content": "…"}],
 "chosen": [{"role": "assistant", "content": "grounded answer"}],
 "rejected": [{"role": "assistant", "content": "answer without the source"}],
 "meta": {"source": "local", "title": "manual.pdf", "path": "D:\\docs\\manual.pdf"}}
```

The manifest, `flintbox-data.json`:

| Key | Meaning |
|---|---|
| `format`, `version` | `"flintbox-data"`, `2` |
| `name`, `created` | The setup's name; Unix time |
| `complete` | `true` only when the run finished – readers must refuse other folders |
| `training_type` | The chosen type: `qlora`, `lora`, `dora`, `full`, `continued`, `pretrain`, `dpo` |
| `data_format` | `text`, `chat` or `preference` |
| `suits` | Every training type the folder can train |
| `files` | `{"text": [paths], "chat": {"train", "eval"}, "preference": {"train", "eval"}}`, relative to the folder |
| `counts` | `text_docs`, `pieces`, `conversations`, `chat_train`, `chat_eval`, `pref_train`, `pref_eval` |
| `sources` | Per source (`local`, `web`, `hf`): documents and characters kept, pages crawled, datasets |
| `dropped` | What was removed and why, with counts |
| `docs`, `chars`, `tokens_est` | The cleaned text in all (tokens ≈ characters / 4) |
| `model`, `llm` | The model used; its calls, cache hits, errors and seconds |
| `signature` | Hash of the sources and settings; the program says “changed” when it differs |
| `spec` | The sources and settings the folder was made with |

Folders made by Flintbox 0.14 (`manifest.json`, `data/*.jsonl`) are older; Model Builder › New model still reads their text, but
prepare them again in Data Prep to get the new format.

## 7 · Using the folder

- **Flintbox Model Builder › Adapt a model**: step 3 lists the finished folders that can train the chosen method
  (chat examples, clean text or preference pairs); *Choose folder* opens any other.
- **Flintbox Model Builder › New model**: step 4 › *Data Prep folder* lists the folders that hold text.
- **Other tools**: the chat and preference files load directly with Hugging Face `datasets`
  (`load_dataset("json", data_files=...)`) and TRL's SFT / DPO / ORPO trainers.
