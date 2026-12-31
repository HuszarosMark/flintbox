# Architecture at a glance

<p class="lead">How raw pages become training data. Each stage throws something away and writes down why, so that at the end you know what your model will learn from.</p>

[[arch:dataprep]]

Follow the arrows. The shape and the colour of a box say what it is; a dashed arrow is a way that is only taken sometimes.

## The techniques, and where to read more

| Technique | What it does for you | Chapter |
|---|---|---|
| **Boilerplate detection** | A line that appears on many pages of a site is a menu or a footer, and goes | *Cleaning and examples* |
| **Cleaning by a language model** | Your model rewrites a page into clean text; an answer that is no cleaned version of the page is refused | *Cleaning and examples* |
| **Synthetic examples** | The model writes questions and answers from your text, as strict JSON | *Cleaning and examples* |
| **Grounding check** | An answer whose words are not in the source is dropped | *Checking the quality of your data* |
| **Preference pairs with a judge** | A grounded answer against one without the source; a judge keeps only clear cases | *Training types* |
| **Held-out split** | The same question always lands on the same side, so that tests stay honest | *Output folder* |
| **Answer cache** | A preparation that was interrupted continues instead of starting again | *Preparing* |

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

Data Prep is one of the five Flintbox programs:

| Program | What it is for | Manual |
|---|---|---|
| **Flintbox** | The agent: chat with a model that can work on your files and tools | *Flintbox User Manual* |
| **Flintbox RAG** | Knowledge bases from your documents and websites, and a research chat | *Flintbox RAG User Manual* |
| **Flintbox Data Prep** | Training data from websites, documents and datasets | this manual |
| **Flintbox Model Builder** | Adapting existing models (QLoRA and more) and building new small ones | *Flintbox Model Builder User Manual* |
| **Flintbox Serve** | A model server for the other computers on your network | *Flintbox Serve User Manual* |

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

## How a preparation works

Before you set anything up, it helps to know what happens to a document on its way into the folder. Every source goes
through the same stages; only the start differs.

| Stage | What happens | Where you control it |
|---|---|---|
| **1. Collect** | Websites are crawled page by page; files are read and their text extracted (PDF, Word…); knowledge bases give their indexed text; Hugging Face datasets are streamed; conversations are read from Flintbox's database. | *1 · Sources* |
| **2. Normalise** | Every text is unified: Unicode, spaces, line endings, broken words. | always on |
| **3. Strip site furniture** | For websites: lines that repeat on many pages of the same site (menus, footers, sidebars) are removed. | *Clean with rules* |
| **4. Clean with the model** | The local model rewrites the text into clean running text, word for word. | *Clean with the local model* |
| **5. Clean with rules** | Page furniture lines go, wrapped lines are joined, and documents that are not real text are dropped. | *Clean with rules*, *shortest document* |
| **6. Remove duplicates** | Documents and long paragraphs seen before are dropped. | *Remove duplicates* |
| **7. Save the text** | What is left goes to `text/local.jsonl`, `text/web.jsonl` or `text/hf.jsonl`. | – |
| **8. Write examples** | Chat types: the text is cut into pieces of about 3,500 characters and the model writes questions and answers from each piece. | *Chat examples* options |
| **9. Check examples** | Every pair is checked; failed ones are dropped with a reason. | – (always on) |
| **10. Write pairs** | Preference tuning: a second, ungrounded answer for each question, and the model's verdict on it. | *Preference tuning* |
| **11. Split** | A fixed share goes to the evaluation files. | *Evaluation share* |
| **12. Describe** | `flintbox-data.json` is written with the counts, the reasons and the settings; the folder is marked complete. | – |

Stages 4, 8 and 10 use the local model; all the others are fast rules that run on the CPU. If the run stops anywhere,
the folder stays marked *not complete*, and preparing again continues from the model's saved answers.

### Example: the life of one web page

Take a page of a fictional controller manual. The crawler downloads it and extracts this text (shortened):

```
Home | Products | Support | Contact
Cookies help us deliver our services. Accept all
Alarms – PC-200 pump controller
The PC-200 raises the dry-run alarm when the measured flow stays below the
dry-run threshold for longer than the configured delay. The default delay
is 10 seconds.
Share   Tweet   Print
© 2026 Example PLC Ltd. All rights reserved.
```

1. **Site furniture.** `Home | Products | Support | Contact` and the copyright line appear on every page of the site, so
    they are removed before anything else.
2. **The model** rewrites the rest. It drops the cookie notice and the share buttons and joins the broken lines:

        Alarms – PC-200 pump controller

        The PC-200 raises the dry-run alarm when the measured flow stays below the dry-run threshold for longer than the
        configured delay. The default delay is 10 seconds.

3. **The rules** find nothing more to remove; the document is long enough and mostly letters, so it stays.
4. **The examples.** From this piece the model writes, for instance:

    | Question | Answer | Check |
    |---|---|---|
    | When does the PC-200 raise the dry-run alarm? | When the measured flow stays below the dry-run threshold for longer than the configured delay, by default 10 seconds. | kept |
    | What does the text say about the delay? | The default delay is 10 seconds. | dropped: *refers to the excerpt* |
    | How do I replace the controller's battery? | Open the front panel and replace the CR2032 cell. | dropped: *not in the source* |

The second question only makes sense next to the excerpt, and the third answer is invented: the checks catch both.
What remains is a question a real user would ask, with an answer that is true to the source.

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
    Hugging Face text is ideal for *Continued pretraining* and *New model*. For the chat types, a dataset of questions and
    answers is taken over as it is: every row becomes one chat example, whatever is written in *field*. From a dataset that is
    only text, the examples are written from the first 2000 documents, and only when no other source gave any text.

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

### The answer styles compared

The style decides how long and how thorough the written answers are – and so how the trained model will answer. The
same question from the same piece of the handbook:

| Style | Answer |
|---|---|
| **Short answers** | *At most 3 times per hour; more frequent starts overheat the motor windings.* |
| **Balanced** | *A pump may be restarted at most 3 times per hour. Before a restart, open the air release valve until water comes out without bubbles and reset the alarm on the panel. More frequent starts overheat the motor windings.* |
| **Detailed explanations** | A paragraph explaining why the limit exists, followed by the venting and reset steps as a numbered list. |

Choose the style your users want from the finished model. A support assistant usually works best with *Balanced*; a
quick-reference assistant on a phone with *Short answers*; a tutor with *Detailed explanations*. Detailed answers take
the model longer to write and need a larger *Max. sequence* in Model Builder.

### Writing a good system message

The system message is the first line of every example: the role the trained model learns to play. It is optional, but
it makes the model's behaviour predictable, and you will use the same text later when you chat with the model.

| Do | Don't |
|---|---|
| Name the role and the scope: `You are the maintenance assistant of the North reservoir pumping station.` | Write a long list of rules – a small model learns the role, not twenty rules |
| Give the tone in a few words: `Answer briefly and exactly.` | Promise things the data does not teach (`You know every pump on the market`) |
| Use the language of the data | Change it between preparations of the same project – the model learns one role |

Leave it empty if the model should keep its general assistant behaviour and only learn new knowledge.

### Questions per piece: how many?

Each piece of about 3,500 characters (roughly a page of text) gives *Questions per piece* examples. A rough guide:

| Text | Questions per piece |
|---|---|
| Dense reference text: manuals, regulations, specifications | 4–6 |
| Ordinary documentation and articles | 3 (the default) |
| Thin text: news, marketing pages, stories | 1–2 |

More questions from thin text only produce near-duplicates, which the duplicate check removes anyway. With little
text and the wish for many examples, add sources instead of raising the number.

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

The folder where the result is saved. By default it is `%USERPROFILE%\.flintbox\dataprep\folders\<name>`, with a number after the name when another setup of that name has its data there; **Choose**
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

# Worked examples

The chapters above explain every option. This chapter puts them together: five complete projects from the first
source to the folder Model Builder trains on. Each one says what to choose, why, and what to look at in the result.

## Example 1 – A support assistant from your documents (QLoRA)

**Goal.** A model that answers the questions of the pumping station's operators from the handbook and the controller
manual, briefly and correctly.

1. **New** setup, name `Pump station QA`.
2. **Sources.** *Add folder* → the handbook folder. Add `https://docs.example-plc.com/manual/` with *all pages* and a
    limit of 200 pages – only the manual, not the whole company website.
3. **Training type: QLoRA.** The usual choice for teaching an existing model a task.
4. **Cleaning.** Keep *Clean with rules* and *Remove duplicates*. Set *Clean with the local model* to *All text*: the
    handbook was exported from a word processor and has broken lines.
5. **Chat examples.** *Questions per piece* 3, *Balanced* style, *Evaluation share* 10 %, and the system message
    `You are the maintenance assistant of the North reservoir pumping station. Answer briefly and exactly.`
6. **Prepare the data.**

[[fig:dp-result|The result: 44 examples for training, 4 for evaluation, and the reasons examples were removed.]]

**What to look at.** 48 examples from 11 pieces of text is small but usable for a narrow assistant. Under *Removed*,
3 answers were not in the source and 2 referred to the excerpt – the checks worked. **Look at examples** shows the
questions are what an operator would ask. Then **Train with it in Flintbox Model Builder** – see the *Flintbox Model
Builder User Manual*, *Your first QLoRA training*.

**To make it better** later: add the alarm log or a list of real operator questions as files, and raise *Questions per
piece* to 5. Preparing again reuses every cleaned page from the cache, so only the new parts cost time.

## Example 2 – Teaching a model a field (continued pretraining)

**Goal.** A model that knows the vocabulary, products and regulations of water engineering, before it is taught a task.

1. **New** setup, name `Water engineering corpus`.
2. **Sources.** Your folders of standards, technical reports and product documentation; the relevant websites with
    *all pages*; and from Hugging Face *Educational web pages* with weight 1, to keep general language skills.
3. **Training type: Continued pretraining.** The result is clean running text – no examples are written, so the model
    is needed only for cleaning.
4. **Cleaning.** *Web pages* is enough; *shortest document* 300 characters drops stubs.
5. **Amount.** Set the Hugging Face amount to about as many tokens as your own text has – your own text should not be
    drowned.
6. **Prepare the data.**

**What to look at.** *Text* in the result: millions of tokens are normal here. A few hundred thousand tokens are too
little for continued pretraining; use QLoRA with examples instead. In Model Builder, train *Continued pretraining*
first, keep the merged weights, and then train QLoRA on a chat folder with that model as the base.

## Example 3 – Specific instead of vague answers (preference tuning)

**Goal.** The model from Example 1 sometimes answers vaguely (*check the manual*). Preference tuning teaches it to
prefer the specific, grounded answer.

1. Keep the setup of Example 1 and start a second one: **New**, name `Pump station preferences`, the same sources.
2. **Training type: Preference tuning (DPO / ORPO).**
3. **Chat examples.** *Questions per piece* 4, *Short answers*, *Evaluation share* 25 % – pairs are fewer, and a
    bigger evaluation part makes the preference accuracy meaningful.

[[fig:dp-quality-pref-setup|The preference setup: short answers, four questions per piece, a quarter for evaluation.]]

4. **Prepare the data.** The progress shows the pairs as they are written:

[[fig:dp-running|A preference preparation in progress: pieces done, examples and pairs so far, the time left and the
model's calls.]]

[[fig:dp-go-ready|Finished: the badge says the folder matches the setup.]]

[[fig:dp-result-pref|The preference pairs: the prompt, the chosen answer grounded in the handbook, and the rejected
answer written without it.]]

**What to look at.** Each pair's *rejected* answer should be plausible but clearly worse: vague, generic, missing the
number. If many questions were dropped because *the answer without the text is as good*, the model already knows the
topic, and preference tuning has little to teach. The folder also holds chat examples, so it can train QLoRA too.

[[fig:dp-job-pref|The run's log: the model, the documents, the examples, the pairs and the removed reasons.]]

## Example 4 – Teaching agent behaviour from your conversations

**Goal.** A small local model that works like the Flintbox agent did in your best conversations: reads the right
files, runs the tests, answers in your style.

1. **New** setup, name `Agent behaviour`.
2. **Sources.** Open *Flintbox conversations*, tick the conversations where the agent did good work, and keep **Keep tool
    calls** on.
3. **Training type: QLoRA.** Leave the cleaning options as they are – conversations are used as they are.
4. **Prepare the data.** No model calls are needed: each request becomes one example directly.

**What to look at.** *Chat examples* says how many examples came *from conversations*. Choose conversations carefully:
the model learns from every one of them, including mistakes the agent made and you corrected. Ten excellent
conversations teach more than a hundred mixed ones.

## Example 5 – Text for a tiny model of your own (New model)

**Goal.** Training text for a mini model built from scratch in Model Builder.

1. **New** setup, name `Tiny stories`.
2. **Sources.** Hugging Face: *Simple short stories* (TinyStories), weight 1. Optionally your own short texts.
3. **Training type: New model.**
4. **Amount.** 50–200 million tokens – a model of a few million parameters learns fluent simple English from that.
5. **Prepare the data.** It needs the training environment; no model calls are made.

**What to look at.** *Text* in the result. In Model Builder › *New model*, choose *From scratch (mini)* and this folder;
the size advisor recommends the token count for each size.

# The local model

[[fig:dp-model|The local model panel with one of the built-in instructions opened.|60%]]

The panel shows the model that does the work: the one chosen in *Settings › Models*, shared with every Flintbox
program. **Check it answers** sends a one-word question; **Settings** opens the model settings.

Under **Built-in instructions** you can read the four fixed instructions the model gets: *Cleaning*, *Writing examples*,
*Rejected answer (preference)* and *Checking a pair (preference)*. They are fixed on purpose, so the model works the same
way every time. Thinking (reasoning) is switched off for these calls, and the temperature is kept low.

# Choosing the local model for Data Prep

Data Prep uses the model chosen in *Settings › Models*. *New connection* there can also set up a model itself: with the
Flintbox engine, or with PolyStrata for a large mixture-of-experts model (see the *Flintbox User Manual*). That model writes every cleaned page and every example, so it
decides the quality of the data more than any option on the page.

| Model size | Cleaning | Chat examples | Preference pairs |
|---|---|---|---|
| 1–3B | usable for simple pages | often invents or writes invalid JSON – many examples dropped | not recommended |
| 4B | good | usable; check the removed counts | usable |
| 7–9B | very good | good – the recommended size on a 6–8 GB GPU | good |
| 14B and larger | very good | very good | very good |

Further points:

- **Instruction-tuned models only.** A base model does not follow the fixed instructions.
- **Thinking is switched off** for these calls (`enable_thinking: false` for models that support it), and any
  `<think>` block is removed: reasoning would only cost time here.
- **Context.** A cleaning call sends about 1,500 tokens and receives as many; an example call about 1,000 in and up to
  a few thousand out. A context of 8,192 tokens is enough.
- **Languages.** The model must write the language of your sources well. For Hungarian or German sources choose a
  model that is good in that language; the checks themselves work in English, Hungarian and German.
- **Requests at a time.** Data Prep sends two requests at once by default. A llama.cpp server with two or more slots
  (`-np 2`) uses that; with one slot the requests simply wait. A model on a strong rented GPU or a paid service answers
  many at once: set *Requests at a time* in the *Model* panel to 16 to 64.
- **Another model for Data Prep.** The *Model* panel can choose a connection for Data Prep only, for example a faster
  model on another computer. Your own files and knowledge bases are not sent to another computer unless you switch on
  *Send my files and knowledge bases too*. With *Price per hour* the run shows what it has cost so far.
- **Check it answers** before a long run; then start with *At most 20 pieces* to see the quality, and prepare
  everything when you are happy.

[[fig:dp-model-check|*Check it answers*: the model answered.|60%]]

## A model on a rented GPU

A large model cleans better and a strong GPU answers many requests at once. Under **Connection** choose a rented machine
(add it with **Rented machines…**), and enter the model's Hugging Face name, for example `Qwen/Qwen3-32B`. When you press
**Prepare**, Flintbox starts the model there, works with it through an encrypted tunnel, and stops the machine at the end.

The machine costs money from the moment it is created, so set up the sources and the training type first. On a 24 GB card,
`Qwen/Qwen3-14B-AWQ` with 32 requests at a time is a good choice. The websites are read by your own computer: keep it awake.

Your own files and knowledge bases go there only after you switch on **Send my files and knowledge bases too**: the provider can
see what is on its machine. If the run is cut off, the finished pieces are kept on your computer. Look at the provider's
page afterwards: Lambda machines cannot stop themselves, and stopped machines still cost a little for storage.

# Checking the quality of your data

A training only learns what the data shows. Ten minutes spent here save hours of training and testing.

## A checklist before training

1. **Look at examples.** Read at least twenty. Would a real user ask these questions? Are the answers correct and in
    the right tone?
2. **Read *Removed*.** A few percent dropped is healthy; more than half dropped means the model or the sources are not
    suitable (see *Reading Removed*).
3. **Check the balance.** If one source gave most of the examples, the model will mostly learn that source. Use the
    `meta` of the examples (in the folder) to see where they came from.
4. **Check the evaluation part.** With fewer than about 20 evaluation examples the evaluation loss in Model Builder
    jumps around; raise the share for small folders.
5. **Check the language and the system message** in a few examples.

## Common problems and their fixes

| What you see | Why | Fix |
|---|---|---|
| Questions that only make sense with the document (*What does section 4 say?*) | The source is a table of contents, an index or a form | Remove that source, or start the website deeper |
| Many near-identical questions | Thin or repetitive text, too many questions per piece | Lower *Questions per piece*; add more varied sources |
| Answers longer than the questions need | *Detailed explanations* chosen for a reference assistant | Use *Balanced* or *Short answers* |
| Cookie or menu text in the cleaned text | The model cleaning was off for that source | Set *Clean with the local model* to *All text*, or start the site deeper |
| Answers in a different language than the questions | A multilingual source; a model weak in that language | Separate setups per language, or a model that is better in that language |
| The same examples in every preparation | Nothing changed: the cache gives the same answers | Change the style or the count – the cache is per instruction and text |

# Copyright, licences and privacy

Data Prep makes it easy to collect text. What you may do with it is up to you and the owners of the text.

- **Websites.** The crawler respects `robots.txt` and *noindex*, but that is not permission to train on the content.
  Check a site's terms; many forbid reuse. Your own sites, public-domain and openly licensed content (for example
  Creative Commons with attribution) are the safe choices. The data assistant mentions it when a site's terms may not
  allow reuse.
- **Hugging Face datasets** have licences of their own, shown on their pages. *FineWeb-Edu*, *Wikipedia* and
  *TinyStories* are widely used for training; read the licence before you publish a model trained on them.
- **Personal data.** Conversations, e-mails and documents may contain names, addresses or secrets. A trained model can
  repeat what it learned. Leave out sources with personal data, or remove it before you prepare.
- **Everything stays local.** Data Prep sends your text only to the model you configured. If that model is a cloud
  service, the text goes there; with a local model, nothing leaves your computer except the web pages you download.
- **Keys and access.** Keys are encrypted for your Windows account, and other programs cannot use Data Prep's local
  address without its access token. The *Flintbox User Manual*, chapter *Security and privacy*, explains this and the
  rules a company can set.
- **Check what you train on.** Websites can contain sentences meant to steer AI models. Look at the examples before you
  train: a model learns them like any other text.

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

## The records in detail

One line of `chat/train.jsonl` (wrapped here for reading):

```json
{"messages": [
    {"role": "system", "content": "You are the maintenance assistant of the North reservoir pumping station."},
    {"role": "user", "content": "How often may a pump be restarted after a trip?"},
    {"role": "assistant", "content": "At most 3 times per hour, or the motor windings overheat."}],
 "meta": {"source": "local", "title": "02 Venting and restart",
          "path": "D:\\Shared\\Pump station handbook\\02 Venting and restart.md"}}
```

One line of `preference/train.jsonl`:

```json
{"prompt": [{"role": "system", "content": "You are the maintenance assistant …"},
            {"role": "user", "content": "How often may a pump be restarted after a trip?"}],
 "chosen":   [{"role": "assistant", "content": "At most 3 times per hour, or the motor windings overheat."}],
 "rejected": [{"role": "assistant", "content": "You can usually restart a pump once the alarm has cleared."}],
 "meta": {"source": "local", "title": "02 Venting and restart", "path": "…"}}
```

One line of `text/web.jsonl`:

```json
{"text": "Alarms – PC-200 pump controller\n\nThe PC-200 raises the dry-run alarm …",
 "source": "web", "title": "Alarms – PC-200 pump controller", "url": "https://docs.example-plc.com/manual/alarms"}
```

Examples from conversations carry the agent's tool calls in the `messages` (with `tool_calls` and `tool` messages) and
the tool definitions in `tools`; their `meta` is `{"source": "conversation", "session": "<id>"}`.

The most important fields of `flintbox-data.json`:

| Field | Meaning |
|---|---|
| `format`, `version` | `flintbox-data`, 2 – how Model Builder recognises the folder |
| `name`, `created` | The setup's name and the time of the preparation |
| `complete` | `true` only when the preparation finished; Model Builder ignores unfinished folders |
| `training_type`, `data_format`, `suits` | The chosen type, the format, and every training type the folder can train |
| `signature` | A fingerprint of the sources and options – how *ready* and *changed* are decided |
| `spec` | The sources, cleaning and example options that were used |
| `sources` | Documents and characters per kind of source |
| `counts` | Text documents, chat examples (train / eval), pairs (train / eval), pieces, conversations |
| `dropped` | Every reason something was removed, with its count |
| `files` | The data files, by kind |
| `model`, `llm` | The model and its statistics: calls, answers from the cache, errors, seconds |
| `tokens_est`, `docs` | The estimated tokens and the number of documents |

Because these are plain JSON Lines files, other tools can use them as they are: most fine-tuning libraries read the
`messages` format, and the preference files follow the usual *prompt / chosen / rejected* layout.

# Frequently asked questions

**Can I edit the examples by hand?**
Yes – they are text files. Model Builder trains on whatever is in them. Keep one JSON object per line. Preparing again
overwrites your edits, so edit only a finished folder you will not prepare again, or make a copy.

**Can I combine two folders?**
Not in Data Prep itself. Put the sources of both into one setup and prepare that – the cache makes it cheap.

**Does preparing again cost the full time?**
No. Every answer of the model is cached per instruction, model and text. Unchanged pieces cost nothing; only new
sources and changed options are sent to the model again. Changing the model invalidates the cache.

**Why are there fewer examples than pieces × questions?**
The model sometimes writes fewer questions than asked (thin text), and the checks drop some. *Removed* lists them.

**Which training type should I prepare if I am not sure yet?**
*Preference tuning*: its folder holds the cleaned text, chat examples and pairs, so it can train every method.
It takes the longest to prepare.

**Can I use a cloud model for the preparation?**
Yes – any model in *Settings › Models*. Your text is then sent to that service; see *Copyright, licences and privacy*.

**Can the preparation run while I train in Model Builder?**
It can, but both then compete for the GPU if the local model runs on it. Prepare first, then train.

**Where are the setups stored?**
In `%USERPROFILE%\.flintbox\dataprep\projects.json`; the list of finished folders in `folders.json` next to it.

## Messages in the log

| Message | Meaning |
|---|---|
| `language model: … – cleaning web pages – writing chat examples` | The model and what it will do in this run |
| `crawling <address> (depth unlimited, at most N pages)` | A website starts |
| `<address>: N pages (not downloaded: HTTP 403 ×2, robots.txt ×5)` | How many pages a site gave, and why others were not downloaded |
| `the site refuses automated downloads – add its pages as files…` | Not one page could be downloaded because of HTTP 401, 403 or 429 |
| `model error on <page>: … – keeping the rule-cleaned text` | The model failed on one piece; the rule-cleaned text was used |
| `conversations become chat examples – a text folder does not use them` | Conversations were chosen for a text type |
| `prepared N documents, N characters (~N tokens) in <folder>` | The summary of the text |
| `chat examples: N train, N eval; preference pairs: …` | The summary of the examples |
| `removed: …` | Every removal reason with its count |
| `ERROR: …` | The run failed; the message says why |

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
| A website gives one page only | The address is a single article: only pages below the address are read. Enter the address above it, such as `…/blog/`. |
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
