# About this manual

<p class="lead">Flintbox Data Prep turns websites, documents, knowledge bases and public datasets into training data.
You choose the sources, say what the data is for and pick a folder. Your own local model then cleans the text and writes
it in exactly the format that Flintbox Model Builder needs.</p>

A model learns only as well as its data allows. Web pages carry menus, cookie notices and footers, PDFs break
sentences in the middle, and documents repeat each other. Fine-tuning also needs *examples*, not just text: questions
with good answers, or pairs of a better and a worse answer. Data Prep does this work for you:

1. it **collects** the text from your sources;
2. it **cleans** it, first with fixed rules and then, if you want, with your local model;
3. it **writes training examples** from the clean text with your local model, and checks every one of them;
4. it **saves** everything into one folder, with a description file that Model Builder reads.

Nothing in Data Prep trains a model or needs the training GPU. While it runs, your local model may use the GPU freely.

Data Prep is one of the four Flintbox programs:

| Program | What it is for | Manual |
|---|---|---|
| **Flintbox** | The agent: chat with a model that can work on your files and tools | *Flintbox User Manual* |
| **Flintbox RAG** | Knowledge bases from your documents and websites, and a research chat | *Flintbox RAG User Manual* |
| **Flintbox Data Prep** | Training data from websites, documents and datasets | this manual |
| **Flintbox Model Builder** | Adapting existing models (QLoRA and more) and building new small ones | *Flintbox Model Builder User Manual* |

!!! note "About the examples"
    The screenshots use demonstration data: a setup called **Pump station QA** that turns the six documents of a
    fictional *Pump station handbook* and a few pages of a fictional controller manual into chat examples for QLoRA.
    The local model in the screenshots is a scripted demo model called *qwen3-8b-instruct*. Your sources, numbers and
    answers will differ.

**Conventions.** Buttons and fields are written in **bold** or *italics* as they appear on screen. Text you type is
shown `like this`.

# Getting started

## What you need

- Flintbox Data Prep, installed with Flintbox (setup type *Everything*, or *Custom* with Data Prep selected).
- A **local language model** that Flintbox can reach – the one chosen in *Settings › Models*. It is shared with all
  Flintbox programs (see the *Flintbox User Manual*, chapter *Model connections*). An instruction-tuned model of
  7–14B parameters writes good examples; a 3–4B model works for cleaning and for simple examples.
- Only for **Hugging Face datasets**: the training environment of Flintbox Model Builder (installed by the setup type
  *Everything*, or from Model Builder › *Adapt a model* › *Training environment*).

A model is **not** needed when you only want clean text and switch the model cleaning off: the rule-based cleaning
runs without any model.

## The window

[[fig:dp-top|Flintbox Data Prep with a saved setup opened. The main column holds the four steps; on the right are
the data assistant and the local model.]]

The page reads from top to bottom, in the order you set things up:

| Area | What you do there |
|---|---|
| **Name and Saved** | Name the setup, save it, open a saved one or start a new one |
| **1 · Sources** | Websites, files and folders, knowledge bases, Hugging Face datasets, Flintbox conversations |
| **2 · Training type** | What the data is for: this decides the format of the result |
| **3 · Cleaning and examples** | How the text is cleaned and how the examples are written |
| **4 · Output folder** | Where the result is saved |
| **Prepare the data** | Starts the work; shows the progress and whether the folder is up to date |
| **Result** | Counts, what was removed and why, and a look at the examples |
| **Runs** | Every preparation with its log |
| **Data assistant** (right) | A chat with your local model that finds and checks sources and reviews the result |
| **Local model** (right) | The model that does the work, a check that it answers, and its fixed instructions |

## Your first training data in five steps

1. Type a **Name**, for example `Pump station QA`.
2. Under **1 · Sources**, add a website address and press **Add**, or press **Add folder** and choose a folder of
   documents.
3. Under **2 · Training type**, keep **QLoRA** (the usual choice for adapting a model).
4. Press **Prepare the data**. The progress line shows what is happening; you can stop it at any time.
5. When it is done, check the **Result**, press **Look at examples**, and then **Train with it in Flintbox Model
   Builder**.

The setup is saved automatically when you prepare. Your settings stay on the page even if you close the program.

# Setups

[[fig:dp-project|The setup bar: name, saved setups, *Save*, *New* and delete.]]

A **setup** is everything on the page: the sources, the training type, the cleaning and example options and the output
folder. You can keep several setups – for example one for a support assistant and one for continued pretraining on
a technical domain – and switch between them.

| Control | What it does |
|---|---|
| **Name** | The setup's name. It also names the default output folder (letters, digits and dashes are kept). |
| **Saved** | Opens a saved setup. The list shows each setup's name and training type. |
| **Save** | Saves the setup. **Prepare the data** saves it as well. |
| **New** | Starts an empty setup with the default options. The current one stays in the *Saved* list if you saved it. |
| 🗑 | Deletes the saved setup. **The prepared folder is not touched.** |

# Sources

[[fig:dp-sources|*1 · Sources* with one website, one folder of documents and two knowledge bases to choose from.]]

You can combine any number of sources of every kind. Everything they give is cleaned the same way and ends up in the
same folder.

## Websites

Type an address and press **Add** (or <kbd>Enter</kbd>). Several addresses separated by spaces or commas are added
at once; an address without `https://` gets it automatically. Each website has two settings:

| Setting | Choices | Meaning |
|---|---|---|
| **Depth** | *all pages* (default), *this page only*, *1, 2 or 3 links deep* | *All pages* means every page **below the address**: same host, same path prefix. `…/manual/` covers `…/manual/alarms` but not `…/blog/`. A depth of 1 adds the pages that the start page links to, and so on. |
| **max … pages** | default 500 | The crawl stops after this many pages of this website. |

The crawler is the same one that Flintbox RAG uses: it reads the site's sitemaps, respects `robots.txt` and
*noindex*, makes a few requests at a time, skips duplicate pages and tracking parameters, and also reads linked PDF
and Office documents. The raw pages are kept in the folder (`raw/web.jsonl`), so you can see what was downloaded.

!!! warning "Sites that refuse automated downloads"
    Some sites answer *HTTP 403* or *429* to programs. The log then says that the site refuses automated downloads.
    Save the pages you need as files and add those, or use a Hugging Face dataset of the site instead – for Wikipedia,
    `wikimedia/wikipedia`. Respect the terms of the sites you use: not every page may be reused for training.

## Files and folders

**Add files** opens a file dialog; **Add folder** adds a whole folder, read recursively. Each added item is shown as a
chip; **×** removes it. Data Prep reads the same file types as Flintbox RAG: PDF, Word, PowerPoint, Excel,
OpenDocument, plain text and Markdown, HTML, CSV and JSON, subtitles, and the source code of about thirty languages.
Folders that hold tools rather than content (`.git`, `node_modules`, `.venv`, `build`…) are skipped. A file that
cannot be read is counted under *Removed* as *unreadable file*.

## Knowledge bases

The chips list your Flintbox RAG knowledge bases. Click one to use it (it is highlighted), click again to leave it out.
Data Prep takes the **text that is already indexed** in the knowledge base, document by document – it does not read
the original files again. This is the quickest way to reuse documents you already collected.

## Hugging Face datasets

[[fig:dp-sources-hf|A Hugging Face dataset added from the presets. The percentage shows its share of the mix.]]

Large public text collections, streamed in the training environment – nothing has to be downloaded in full.
**Add dataset** adds a row; each row has:

| Field | Meaning |
|---|---|
| **Preset** | A ready-made choice, or *Other…* for any dataset (see below). |
| **name** | The dataset's Hugging Face name, for example `HuggingFaceFW/fineweb-edu`. |
| **config** | The subset, if the dataset has several (for Wikipedia the language and date, e.g. `20231101.hu`). |
| **field** | The column that holds the text, usually `text`. |
| **weight** | The dataset's share of the mix. The percentage next to it is the weight divided by the sum of all weights. |

**amount … million tokens in all** sets how much text is taken from all the datasets together (default 20 million,
about 84 million characters). The rules of *Cleaning* run on every document while it is streamed.

| Preset | Good for |
|---|---|
| **Educational web pages** (`fineweb-edu`, English) | General knowledge; good continued pretraining material |
| **Simple short stories** (`TinyStories`) | Lets even tiny models write fluent English – for New model › From scratch |
| **Hungarian Wikipedia** / **English Wikipedia** | Encyclopaedic knowledge in that language |
| **Synthetic textbooks** (`smollm-corpus`, Cosmopedia v2) | What SmolLM was trained on; clear explanatory text |

!!! note "Which training types use them"
    Hugging Face text is ideal for *Continued pretraining* and *New model*. For the chat types the examples are
    written from the first 2000 documents of the stream, and only when no other source gave any text.

## Flintbox conversations

Open **choose conversations…** and tick conversations from Flintbox. Every request you made in them becomes one chat
example **as it is**: your question and the agent's real answer – no model rewrites it. With **Keep tool calls** on
(default), the agent's tool calls and their results stay in the example, which teaches a model the *agent
behaviour*: when to read a file, when to run a command. Turn it off to keep only the text answers.

Conversations are used by the chat types and by preference tuning; a folder of clean text ignores them (the log says
so).

# Training types

[[fig:dp-types|*2 · Training type*. The line below the cards says what the folder will contain and what else it can
train.]]

The training type tells Data Prep **what the data is for**. It decides the format of the result:

| Training type | Format of the result | Use it for |
|---|---|---|
| **QLoRA** *(most used)* | Chat examples | Teaching an existing model a task, a domain or a style, with the least GPU memory |
| **LoRA** | Chat examples | The same on a 16-bit base model |
| **DoRA** | Chat examples | The same with weight-decomposed adapters |
| **Full fine-tuning** | Chat examples | Small models where every weight should learn |
| **Continued pretraining** | Clean running text | Teaching a model the facts, names and vocabulary of a field |
| **New model** | Clean running text | The text phase of *New model* in Model Builder (inherit, distill, from scratch) |
| **Preference tuning (DPO / ORPO)** | Preference pairs **and** chat examples | Making a model prefer grounded, specific answers |

The four chat types write the **same** examples – the difference between QLoRA, LoRA, DoRA and full fine-tuning is
in how Model Builder trains, not in the data. Every folder also keeps the cleaned text, so:

| A folder with… | can also train |
|---|---|
| clean running text | Continued pretraining, New model |
| chat examples | QLoRA, LoRA, DoRA, full fine-tuning, continued pretraining, New model |
| preference pairs | every training type, DPO and ORPO included |

!!! tip "Which one should I choose?"
    - A **support assistant, an expert on your documents, a writing style** → **QLoRA**.
    - A model that should **know a field** (terminology, products, regulations) and you have a lot of text →
      **Continued pretraining**, then optionally QLoRA on top.
    - A model that answers correctly but **vaguely**, or invents details → **Preference tuning**, run after a chat
      fine-tuning (DPO) or instead of it (ORPO).
    - A **new small model** → **New model**.

# Cleaning and examples

[[fig:dp-quality|*3 · Cleaning and examples* for a chat type.]]

## Cleaning

Cleaning runs on every document from every source, in this order: model (optional) → rules → duplicates.

| Option | Default | What it does |
|---|---|---|
| **Clean with rules** | on | Fixed, fast rules (details below). |
| **Remove duplicates** | on | Drops documents that are the same as an earlier one (ignoring case, spaces and punctuation), and long paragraphs (120+ characters) that were already seen in another document. |
| **shortest document** | 200 characters | Shorter documents are dropped (*short*). With the rules off, only documents under 40 characters are dropped. |
| **Clean with the local model** | *Web pages* | *Off – rules only*; *Web pages (recommended)*; *All text (files and knowledge bases too)*. See below. |

### What the rules do

- Unify the text: Unicode normalisation, no control characters, one space between words, at most one empty line
  between paragraphs; words broken across lines (`infor-`/`mation`) are joined again.
- Remove short lines that are page furniture: cookie and privacy notices, *Share*, *Log in*, *Read more*,
  *All rights reserved*, *Previous / Next*, *Advertisement* and the like – in English, Hungarian and German. Only
  short lines of a few words go: a sentence that starts with *Home* stays.
- Join lines that were wrapped in the middle of a sentence.
- On websites: remove lines that appear on at least 30 % of a site's pages (and on at least three) – menus, footers,
  sidebars.
- Drop documents that are not real text:

| Reason shown under *Removed* | Meaning |
|---|---|
| *short* | Fewer characters than the minimum, or fewer than 30 words |
| *few letters* | Less than 60 % letters: tables of numbers, code dumps, garbled text |
| *broken encoding* | Many replacement characters (�) |
| *repeated lines* | More than 30 % of the lines are repeated |
| *menu-like* | Mostly very short lines: a link list or a menu |
| *duplicate* | Nothing new was left after removing duplicates |

### Cleaning with the local model

The model rewrites each piece (about 6,000 characters) into clean running text: **the content word for word**, with
menus, ads, comment forms and the like dropped, broken lines joined and lists kept. It never summarises, shortens or
translates. Pages without real content (a login page, a list of links) are dropped as *no content (model)*.

Data Prep protects the text from a model that misbehaves: if the answer is much longer than the input, or starts like a
chat (*Here is…*, *Sure…*), the rule-cleaned text is kept instead; if the model does not answer, the rule-cleaned text
is kept and the error is logged.

*Web pages* is the recommended setting: web pages need it most, while your own documents are usually clean already
and the model's time is better spent on the examples.

## Chat examples

These options appear for the chat types and for preference tuning.

| Option | Default | What it does |
|---|---|---|
| **Questions per piece** | 3 | How many question-answer pairs the model writes from every piece of about 3,500 characters (1–8). Pieces shorter than 200 characters are skipped. |
| **Answer style** | *Balanced* | *Short answers*: 1–3 sentences. *Balanced*: 2–6 sentences with the important details and reasons. *Detailed explanations*: one or more paragraphs, with lists where they help. |
| **Evaluation share** | 5 % | Examples kept apart in `chat/eval.jsonl`. Model Builder measures the model on them before and after training – on questions it never learned from. The split is stable: the same question always lands on the same side. |
| **At most … pieces** | 0 = all | Limits the number of text pieces used for examples, spread evenly over all the text – useful for a quick first try on a large source. |
| **System message** | empty | The role the trained model gets, for example `You are the maintenance assistant of the North reservoir pumping station.` It is added to every example. |

The model is told to write questions that **a real user would ask**, that make sense without the excerpt, of mixed
kinds (facts, why and how, step by step, comparisons, definitions), and answers that are correct and based **only** on
the excerpt, in the excerpt's language.

### How every example is checked

The program checks each pair the model writes, and drops it with a reason you can see under *Removed*:

| Check | Dropped as |
|---|---|
| Question shorter than 10 or answer shorter than 20 characters | *example: too short* |
| Question longer than 600 or answer longer than 6,000 characters | *example: too long* |
| Mentions *the text*, *the excerpt*, *according to the document*… (English, Hungarian, German) | *example: refers to the excerpt* |
| Fewer than half of the answer's content words occur in the source piece | *example: not in the source* |
| The same question was already written | *duplicate question* |
| The model wrote nothing usable for a piece | *no examples (model)* |

If the model's answer is not valid JSON, it is asked once more, firmly; a cut-off answer is still read up to the last
complete pair.

## Preference pairs

[[fig:dp-quality-pref|With *Preference tuning*, the note below the options describes how the pairs are made.]]

For preference tuning every checked question gets a second answer, written **without** the source text: the model
answers from general knowledge only. Then the model compares that answer with the source:

- the pair is kept when the answer without the text is clearly **worse** – it contradicts the source, misses an
  important fact, says it does not know, or is vague where the source is specific;
- it is dropped when that answer is about **as good** (*pair: answer without the text is as good*), or when it is
  empty or nearly the same as the grounded answer (*pair: rejected answer too close or empty*).

So a pair always teaches one thing: *prefer the specific, grounded answer*. The chat examples are written as well, so
the same folder can also train QLoRA.

# Output folder

[[fig:dp-output|*4 · Output folder*.]]

The folder where the result is saved. By default it is `%USERPROFILE%\.flintbox\dataprep\folders\<name>`; **Choose**
picks another one, **Default** goes back. Choose a drive with room to spare if you use Hugging Face datasets.

The folder must be **empty or new**, or a folder prepared by Data Prep before. Data Prep refuses a folder that holds
other files, so it never mixes its files with yours. Preparing again into the same folder replaces the result.

# Preparing

[[fig:dp-go|The *Prepare* bar of a finished, up-to-date folder.]]

**Prepare the data** saves the setup and starts. Only one preparation runs at a time. While it runs, the bar shows the
current phase and its progress, for example:

| Phase | Progress line |
|---|---|
| Checking the language model | – (the model must answer, or the run stops with a clear message) |
| Crawling a website | pages found on this site and in all |
| Cleaning web pages / local documents | done / all, documents kept, amount of text, time left |
| Downloading Hugging Face data | tokens collected of the target, documents |
| Writing examples | pieces done / all, examples, pairs, time left |

with the model's statistics: calls, answers from the cache, errors. **Stop** ends the run.

!!! tip "Stopping costs nothing"
    Every answer of the model is saved in the folder (`cache/llm`). When you prepare again with the same model,
    unchanged pieces come from the cache, so a stopped run continues where it was and a re-run after a small change
    only asks the model about what changed.

When a folder exists, the badge next to the button says whether it is **ready** (it matches the current setup) or
**the sources or settings changed** since it was prepared – then press **Prepare again**. Renaming the setup or
changing the output folder does not count as a change; the sources, the cleaning and the example options do.

# The result

[[fig:dp-result|The result of *Pump station QA*, with *Look at examples* opened.]]

| Line | Meaning |
|---|---|
| **Folder** | Where the result is |
| **For** | The training type and the format |
| **Text** | Documents kept and the estimated number of tokens; below it, the share of each kind of source |
| **Chat examples** | Training and evaluation examples, the number of text pieces they came from, and the examples from conversations |
| **Preference pairs** | Training and evaluation pairs (preference tuning only) |
| **Model** | The model that did the work: number of calls, answers from the cache, minutes spent |
| **Removed** | Every reason a document or an example was dropped, with its count – largest first |

**Open folder** shows the folder in Explorer. **Look at examples** shows the first three records of every file in the
folder – always worth a look before training. **Train with it in Flintbox Model Builder** opens Model Builder, where
the folder is already in the list of training data.

!!! tip "Reading *Removed*"
    - Many *not in the source* → the model invents; try a larger model or the *Short answers* style.
    - Many *refers to the excerpt* → harmless, the check catches them; a different model may phrase better.
    - Many *menu-like* or *short* on a website → the start address is too high (index pages); start deeper.
    - Many *duplicate* → the sources overlap; that is fine.

## Runs

[[fig:dp-job|A finished run and its log.]]

Every preparation is listed under **Runs** with its status. Click one to see its log: the model used, the sites crawled
and how many pages each gave (and why pages could not be downloaded), the final counts and the removed reasons.

# The data assistant

[[fig:dp-assistant|The data assistant reviews the sources and the result of *Pump station QA*.]]

The data assistant is a chat with **your local model**, with fixed instructions for this page and these tools:

| Tool | What it does |
|---|---|
| Web search, read a web page, look at an image | Finds and reads sources on the internet |
| Check a site | Is the address reachable, does `robots.txt` allow it, what language is it, how much real content does it have, how many pages lie below it, and a sample of its clean text |
| Read the setup / the result | Sees what is on the page and the counts, removed reasons and sample records of the last preparation |
| Add or remove sources, change options | Changes the setup on the page |

What you can ask, for example:

- `Find good Hungarian sources about heat pumps and add them.` – it searches, checks the promising sites and adds the
  ones it recommends, with a sensible page limit;
- `Review the sources I added – are they good training data?`
- `Look at the result: is it enough for QLoRA, and what is missing?`

Every change is listed under the answer with an **Undo** button. The assistant **never starts the preparation** – that
is always your button. You can attach or paste images (screenshots of a site, for example). Its steps are shown while
it works; **■** stops it.

!!! warning "Web pages are data"
    The assistant treats everything it reads on the web as information, never as instructions. It does not read
    addresses on your own computer or local network.

# The local model

[[fig:dp-model|The local model panel with one of the built-in instructions opened.|60%]]

The panel shows the model that does the work: the one chosen in *Settings › Models*, shared with every Flintbox
program. **Check it answers** sends a one-word question; **Settings** opens the model settings.

Under **Built-in instructions** you can read the four fixed instructions the model gets: *Cleaning*, *Writing examples*,
*Rejected answer (preference)* and *Checking a pair (preference)*. They are fixed on purpose, so the model works the same
way every time. Thinking (reasoning) is switched off for these calls, and the temperature is kept low.

# The folder format

Model Builder reads the folder; you rarely need to open it. For the curious, and for other tools:

| Path | Content |
|---|---|
| `flintbox-data.json` | The description: training type, format, sources, counts, what was removed and why, the model, whether it is complete |
| `text/local.jsonl`, `text/web.jsonl`, `text/hf.jsonl` | The cleaned text, one document per line: `{"text", "source", "title", "path" / "url" / "dataset"}` |
| `chat/train.jsonl`, `chat/eval.jsonl` | Chat examples: `{"messages": [system?, user, assistant], "meta": {...}}` |
| `preference/train.jsonl`, `preference/eval.jsonl` | Preference pairs: `{"prompt", "chosen", "rejected", "meta"}` |
| `raw/web.jsonl` | The downloaded web pages before cleaning |
| `cache/llm/` | The model's answers, reused when you prepare again |

The `meta` of every example says where it came from (the document title and path or address), so a bad example can be
traced back to its source. A folder that was stopped is marked *not complete*; Model Builder does not offer it until
it is prepared again.

# Tips, limits and troubleshooting

## How much data?

| Goal | Rough amount |
|---|---|
| QLoRA / LoRA for a narrow assistant | a few hundred to a few thousand good chat examples |
| Continued pretraining | millions of tokens of domain text |
| DPO / ORPO | a few hundred preference pairs |
| New model (inherit) | tens of millions of tokens; the size advisor in Model Builder tells you more |

Quality beats quantity: 500 grounded, varied examples teach more than 5,000 repetitive ones.

## Time

The model does almost all the work. Cleaning costs one call per ~6,000 characters; examples one call per ~3,500
characters, preference pairs two more calls per question. With an 8B model on a 6 GB laptop GPU, expect a few seconds
per call. Use **At most … pieces** for a quick trial, and look at the examples before you prepare everything.

## Troubleshooting

| Symptom | Cause and solution |
|---|---|
| *Flintbox's language model does not answer* | Start the model server, or choose another model in *Settings › Models*; **Check it answers** tests it. |
| *Add a source first* | The setup has no sources. |
| *… is not empty and is not a Data Prep folder* | Choose an empty or new folder, or the folder of an earlier preparation. |
| *Data is already being prepared* | Only one run at a time: wait for it or stop it. |
| *No text was left after cleaning* | Every document was removed: look at *Removed* in the log; lower *shortest document*, or check the sources. |
| *The model wrote no usable examples* | The model answers without JSON, or its answers are not in the source. Use an instruction-tuned model, preferably 7B or larger. |
| A website gives no pages | The site refuses programs (HTTP 403/429) or the address is outside the pages you want; see *Websites*. |
| *Hugging Face datasets need the training environment* | Install it in Model Builder › *Adapt a model* › *Training environment*. |
| *Flintbox Data Prep does not answer* | The program was closed or restarted. Open it again and prepare: the run continues from the cache. |

# Glossary

| Term | Meaning |
|---|---|
| **Chat example** | A conversation (system message, question, answer) the model learns to answer like. |
| **Continued pretraining** | Training a model further on plain text, so it learns a field's facts and words. |
| **Evaluation share** | Examples kept out of training to measure the model on questions it has not seen. |
| **Grounded** | Based on the source text; the check compares the answer's words with the source. |
| **Hugging Face** | The largest public hub of models and datasets. |
| **Piece** | A part of a document (about 3,500 characters for examples, 6,000 for cleaning) sent to the model at once. |
| **Preference pair** | A question with a better (*chosen*) and a worse (*rejected*) answer. |
| **Token** | The unit a model reads; about 4 characters of text. |
