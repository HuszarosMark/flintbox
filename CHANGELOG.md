# Changelog

Versions follow [Semantic Versioning](https://semver.org) from 1.0.0 on: PATCH corrects faults, MINOR adds functions, MAJOR may break
something you rely on. The [versioning policy](VERSIONING.md) has the details. Before 1.0.0, patch builds were often not published
separately; their changes are listed under the version they belong to.

## Unreleased

- A damaged conversation, knowledge base or settings file whose backup could not be put back, for example because the disk was full, is replaced at the
  next start. Before, Flintbox started empty then, without a message, although the backups were there.
- Daily backups go on after the computer's clock was ahead for a while. Before, a copy with a date in the future counted as the newest one, and no
  other was made until that day.
- A request to delete a skill can only delete a skill. Before, a script of your own that sent `..` as its name deleted the whole data folder; the pages
  of Flintbox never send that.
- *Delete* on a skill removes the skill that you chose. Before, for one in a subfolder nothing was deleted, or another skill whose folder had the same
  name; a skill that is a single file or holds read-only files stayed too.
- The agent no longer edits a file that is marked as UTF-8 or UTF-16 but also holds text in another encoding, such as some logs. Before, changing one line
  turned every such letter in the whole file into `�`, without a word.
- `SOUL.md`, `USER.md` and `MEMORY.md` may have been saved by an older editor in ANSI or UTF-16. Before, one accented letter in such a file ended every
  message in every conversation with an error.
- *Parallel subagents* must be at least 1. With 0, a request that used a subagent or the self-check waited for ever. A 0 that is stored already counts as
  the usual 2.
- The self-check after a change counts as failed also when the model writes its verdict in bold or as a heading. Before, the agent then did not correct
  what the check had found.
- Knowledge bases also notice a changed file whose date stayed the same, as after unpacking an archive, when its size differs. Before, the old text
  stayed in the index.

## 1.9.1 – 2027-01-02

- The check of answers against their sources no longer doubts a correct difference, such as "53 vs. 50 L/min, +3 L/min". A wrong one is still shown.
- A citation that holds the name of its source, such as `[1 — pump 17.md]`, is now checked like `[1]`. Before, it was not recognized, so a wrong number
  in it went unnoticed.
- When a model gets stuck and repeats the same piece of text ("Fiííííí…"), Flintbox says so and suggests to ask again. Before, it said that the
  answer had reached the token limit and that "continue" brings the rest. Only the beginning of the repetition is kept, so that the model does not
  read it with your next question and go on with it.

## 1.9.0 – 2027-01-02

- Flintbox's own engine: big Mixture-of-Experts models with a prediction layer answer faster on a small NVIDIA card with a long context or little
  graphics memory free: Nemotron-3.5-Lightning-30B-A3B 7 to 13 %, Qwen4-35B-A3B 2 to 11 %. The memory plan keeps the experts of that layer in RAM when
  the card is short of room, so that it can be used much more often, and makes the conversation memory smaller (q8_0) when the room is worth more
  elsewhere. Where the layer was in use already, nothing changes, and a KV type that you chose yourself stays.
  [Measured speeds](docs/engine.md#measured-speeds)

## 1.8.0 – 2027-01-02

- Answers from knowledge bases and from the web are compared with their sources. Under the answer you see which numbers, names, citations and web
  addresses are not in the excerpts or pages, and with models that Flintbox runs itself also statements that these contradict or do not hold. It can
  be switched off in *Settings › Advanced*.
  [What it finds and what it misses](docs/search-test.md#does-the-check-of-the-answers-work)
- Conversations with a knowledge base answer sooner when the model searches more than once or you ask a second question: local models read the same
  excerpts again at every step, often 10 seconds or more.
- A citation such as [2] now means one excerpt only. Before, every further search started again at [1].

## 1.7.0 – 2027-01-01

- A GGUF model that you add from your own folders can see pictures without a search for the right setting: when its `mmproj` file is in the same folder,
  Flintbox offers to use it, and says how much graphics memory it takes. For a model that is already added, *File for seeing pictures* in its settings
  has a *Fill in* button.

## 1.6.0 – 2026-12-31

- VS Code extension: *Thinking: auto / on / off* in the panel decides for each chat whether the model thinks before it answers, as in Flintbox.
- VS Code extension: *Guard: strict / standard / off* in the panel. It is the setting of the Flintbox app, so a change applies to all conversations; VS Code asks before the
  guard is switched off.

## 1.5.5 – 2026-12-31

- VS Code extension: a new chat took the permission mode, file access and web switch of the earlier chat that was open before, so it could start in *Fully automatic*
  with access to the whole computer although the settings said *Ask*. It starts with your settings now.
- VS Code extension: the permission modes have the names they have in Flintbox. *YOLO* is *Fully automatic* and *Auto-edit in folder* is *Edit files freely*; what they do and the
  values in `settings.json` stay the same.
- VS Code extension: opening a chat again while it works opened the diffs of all edits of the running request once more, also of those that were answered long ago, partly
  with the message that the edit would fail. Only an open question shows its diff now.
- VS Code extension: the diffs of files that are not stored as UTF-8 (Windows-1250, UTF-16) had broken letters or did not open, with the message that the edit would fail.
  The edit itself was right.
- VS Code extension: a path that begins with `~` was looked for in the open folder, so the diff showed an existing file of your user folder as a new one.
- VS Code extension: *New chat*, *Open an earlier chat*, *Ask about the selection* and *Add problems* did nothing when the panel had not been open yet or its server was
  still starting. They open the panel and are carried out when it is ready.
- VS Code extension: when an open file could not be saved before a message, nothing said so, and the other open files, the open file's name and the selection were left out as
  well. The panel names the file now; Flintbox then works with the older text on the disk.
- VS Code extension: the question before a command names the folder it will run in when the model chose one, as Flintbox does.
- VS Code extension: *Open an earlier chat* did not list chats of the folder that were older than the 200 newest conversations of all folders and of Flintbox.
- VS Code extension: the panel hung for seconds during long answers of fast models, and longer when a chat was opened in the middle of one.

## 1.5.4 – 2026-12-31

- A tool call that a model only showed as an example in a code block, for example when asked how such calls are written, was carried out. It stays
  text now. A call that is the whole answer still counts when the model puts it into a code block.
- The guard breaks up the control tokens of Mistral (`[SYSTEM_PROMPT]`, `[/TOOL_RESULTS]`…) and Gemma 4 (`<|turn>`…) in outside text too, so that a page
  cannot begin a turn of its own with these models.
- An error that a connector answers with is treated as outside text by the guard, like its results: cleaned, marked, and commands ask afterwards.
- The search in past conversations, by the agent and in the sidebar, found nothing when the present conversation or those of the other program (Flintbox
  or Flintbox RAG) had many matches themselves.
- Half an emoji in a plan or a path, which models send now and then, cut the window off from the running answer, and the conversation could not be
  opened again. Conversations that were locked this way open now.
- A command that starts another program, such as `Start-Process -NoNewWindow` for a server, is over when it is over. The agent waited until the time
  limit and lost the output. After a time limit it also gets what the command had printed until then.
- Knowledge bases and Data Prep from a website: a site with endless addresses without a text of their own, such as an empty calendar with *next month*,
  was crawled until you pressed Stop. The crawl ends after five times the page limit now, and says so.
- Knowledge bases and Data Prep from a website: a damaged or hostile sitemap could stop the program for seconds or longer, or fill the memory.
- A small hostile Word or Excel file in a knowledge base or as an attachment could take all memory. Such a file is refused with a message now.
- Word, Excel and PowerPoint files whose parts have other names than usual, as Word for the web and some libraries write them, were taken for empty
  without a message. They are read now: rebuild a knowledge base once that has such a file with 0 passages.
- Values in the form fields of Word tables (drop-downs, date pickers, repeating rows) were missing from knowledge bases. *Refresh* does not read
  unchanged files again: rebuild a knowledge base with such forms once.
- Search by meaning in several knowledge bases at once, without the ranking model: the best passage of each one pushed out better ones, so most results
  could come from knowledge bases about something else. The closest passages of all of them win now.
- Flintbox Serve: one key with many requests at once took every place in the waiting line, and everybody else was refused. A newcomer gets a place now;
  the newest request of whoever has the most waiting is refused instead (429).
- Flintbox Serve and sharing: a client that stopped reading its answer, such as a hung program, kept its place at the model as long as its connection was
  open. After 60 seconds without reading anything its answer is ended.
- A plugin whose marketplace dropped or renamed it was missing on the *Installed* page while it went on working. It is listed now, with its switch and
  *Uninstall*.
- A model of the Flintbox engine whose port another program uses, or Windows has reserved, moves to a free one. It did so only when that program
  answered like a model server; otherwise every start failed with *couldn't bind*.
- VS Code extension: the diff that opens with the question before a write looked at the file at once, also at a path on another computer, where Windows
  then signs in with your account. For such a path it opens only when you click *show diff*.
- Model Builder, *Insight*: the values in a model's `config.json` or GGUF header were put into the page as they were, so a hostile model could replace the page
  with a foreign one. They are shown as text, and only numbers are taken where numbers belong.
- VS Code extension: a chat in which a model had called a tool with `null` as its arguments did not open any more, and the next message went to the chat
  that was open before.
- Model Builder, *Test bench*: questions that were changed and not saved yet were lost after a look at another page. They stay now, with a note that they are not
  saved.
- Conversations, knowledge bases, plugins, runs and other lists can be used with the keyboard and a screen reader: <kbd>Tab</kbd> reaches the entries, <kbd>Enter</kbd> opens
  them. Only their Delete buttons could be reached.
- Data Prep: chat examples from Hugging Face datasets that keep a text, a table or a system prompt in a column of its own (Dolly, text-to-SQL, OpenOrca) were
  taken without it, so they asked about something the model never saw. Prepare such data again to get it.
- Model Builder with the training environment in WSL: an output or data folder on a NAS was not seen by Linux, and the result of the training ended up in an
  oddly named folder. Such a folder is refused with a message before the training starts.
- Setup: *Install for all users* put the program into the profile of one user, where the other accounts could not start it. It goes to
  `C:\Program Files\Flintbox` now. An existing installation stays where it is.
- With a proxy in the Windows settings or in `HTTP_PROXY` and no exception for 127.0.0.1, every program said that its server did not start although it ran, and
  Setup could not stop Flintbox Serve. The request, with the access token of the local server, went to the proxy; it does not any more.
- The window holds the port of its server from the moment it has found it. On a computer with several accounts, a program of another signed-in user could take
  the port in between and was given the access token.
- A policy file for the whole computer counts in full only when it and its folder belong to an administrator. Any account could create it on a computer without one,
  and so loosen the permission mode of the others or read their audit log. **Administrators:** if you use a policy file, check with the page or the log that it
  is not reported as belonging to somebody else.
- On a computer with several accounts: programs of PolyStrata that Flintbox puts on a data drive can be changed only by you and administrators; every account could, and
  Flintbox starts them with your rights. It applies from the next installation or update of PolyStrata. A new data folder (`FLINTBOX_HOME`) on such a drive is
  protected in the same way.

## 1.5.3 – 2026-12-31

- Data Prep: two setups with the same name, such as *my-data*, which every new one has at first, used one folder. Preparing the second replaced the
  finished data of the first without a question. Each has a folder of its own now. If two setups of yours shared one, prepare them again.
- Model Builder, rented machines: when Stop or the time limit came after the training was complete, during the merge, the finished adapter stayed on
  the machine, and *Continue* trained the last steps again. The adapter comes home now, and *Export again* makes the GGUF on this computer.
- Knowledge bases: taking out a source while documents were being indexed could delete documents that had just been added, also in another knowledge
  base. Your files were never touched. If documents are missing, press *Refresh*.
- Knowledge bases on Windows: a file or folder whose name was changed in upper and lower case only (`report.md` to `Report.md`) stayed in the index
  under its old name too, and answers could come from the old text. The next *Refresh* takes the old one out.
- Knowledge bases from a website: pages were taken out without a message when, during a *Refresh*, the site refused them (403) or its sitemap did not
  answer. They stay now, and the run says what could not be read.

## 1.5.2 – 2026-12-31

- *Settings › Data and backups*: going back to the state before a restore, after more than one restore, emptied the data and deleted that
  safety copy, with the message that it was restored. A copy that is being restored is kept now.
- **Connectors from the registry only get what you enter for them.** The name of a setting was put together from texts of the maker, so a remote
  connector called `…/openai` could be sent the key stored for OpenAI when it was added. Settings now carry the whole name of the connector
  (`MCP_…`). Connectors you have keep working. If you added a connector of an unknown maker that is named after a service whose key you store,
  remove it and replace that key at the service.
- A text with about a thousand blank lines, from a web page, a connector or a command, stopped the whole program. The guard reads it at once now.
- **Passages of a website in a knowledge base are outside content for the guard**, like a page that the model opens itself. In Flintbox RAG a model
  that was steered by such a page could open an address of its own making without a question.
- *Edit files freely*: commands with `/Users/…`, `> /tmp/…`, `cd /`, `cd \`, another drive (`D:`), `${HOME}`, `${env:…}` or a looked-up folder such
  as the desktop ask now, like the other ways to name a place outside the working folder.
- **A key in the address of a connector** (`https://…/mcp?api_key=…`) was written to the program log with every request, and could be in the message
  on the page when the connection failed. It is left out now. If you have such a connector, delete the old `flintbox*.log` files in
  `%USERPROFILE%\.flintbox\logs`; if you sent a log to somebody, replace the key.
- The question before a write or a connector's action shows everything that is asked for and says how long it is. Flintbox showed the first 60 lines of
  a new file, VS Code the first 1,500 characters of a tool's arguments, without saying that there was more.
- Model Builder, rented machines: a checkpoint that the machine deleted while it was being copied home was taken for a broken connection and tried
  again for up to 30 minutes, and the machine was paid for meanwhile.
- Model Builder, rented machines: after a restart of the machine during a training nothing stopped it any more, and it went on costing money until you
  did. Model Builder now starts the watch on the machine again when it looks after the run. While Model Builder is closed it cannot do that.

## 1.5.1 – 2026-12-31

- The last page of the setup also offers to launch Flintbox Serve. Until now it did so only when Flintbox itself was not installed.

## 1.5.0 – 2026-12-31

- **Flintbox RAG has a guard switch** next to the box for your question. It counts for the open conversation only and can be changed at any time.
  Flintbox keeps its own setting, and a later change there does not change conversations that exist. Until now Flintbox RAG used the guard as
  set in Flintbox, but did not show it: when it was off there, it was off here too, without a sign.
- When the guard is switched on in the middle of a conversation, it also covers what was read while it was off. Before, only what came
  afterwards was marked and counted.
- The Flintbox RAG manual has a new chapter, *The pipeline in technical detail*: every step of indexing and searching with its numbers and
  reasons, how the ranking model works, what runs at the same time, and what was measured.

## 1.4.0 – 2026-12-31

- **Knowledge bases read pictures.** The printed text in photos of receipts, signs and labels and in screenshots is read by Windows, without a
  model; new knowledge bases do this by themselves. On request a model that can see also describes every picture, in the language you choose, so
  photos are found by what is in them. Existing knowledge bases leave pictures out until you change *Pictures in the folders*.
- **Models of the Flintbox engine can see.** When a model on Hugging Face can, the download has a switch *It should also see pictures*: Flintbox
  then also fetches the file needed for that and sets it up. A model you have already gets it by downloading it again with the switch on; only
  the missing file is fetched. Until now the file had to be downloaded and entered by hand.
- The [search test](docs/search-test.md#pictures) shows how well that works: very well for pictures with text, well for some hundred photos, and
  not well enough for a library of thousands.
- The database of the knowledge bases gets new columns with this version, after a backup. Flintbox 1.3.0 and older do not open it any more; the
  backup is in the `backups` folder of the data folder.

## 1.3.0 – 2026-12-30

- **Folders on a NAS** can be entered directly as a source of a knowledge base: `\\NAS\documents`. Flintbox checks the folder at once and says
  what is wrong when it cannot be read, such as a refused sign-in or a wrong name.
- Knowledge bases: when a NAS or a network drive was lost in the middle of a run, or while it was watched, its documents could be taken out of the
  knowledge base as if they had been deleted. They stay now. The files themselves were never touched. If documents are missing, press *Refresh*.
- Flintbox no longer stands still for up to 45 seconds, again and again, while a watched network folder is switched off.
- One folder in two spellings (`\\NAS\Docs`, `\\nas\docs\`) is one source. A source that was added appears in the list at once.

## 1.2.0 – 2026-12-30

- **Knowledge bases find more.** With an embedding model, documents are now cut into passages of about 400 characters instead of 800; the
  chat model also gets the passage before and after each one it is given. The ranking model reads up to 24 passages instead of 12. In a
  test with 225 questions, the text the model gets held the answer for 97 % instead of 91 %; a search takes about half a second longer.
  **Rebuild this knowledge base** once to use it; until then a knowledge base is searched as before. Without an embedding model the
  passages stay at 800 characters, which is better for a search by words.
  All measurements are on a page of their own, the [search test](docs/search-test.md).
- Knowledge bases: the sentences of a long paragraph stay one paragraph. Each of them was stored, and shown to the model, as a paragraph.

## 1.1.0 – 2026-12-29

- **Thinking on or off**: next to the model below the message box you choose for each conversation whether the model thinks before it
  answers. *Auto* leaves it to the model, as before; the default for new conversations is in *Settings › Advanced*. It works with
  llama.cpp, PolyStrata, vLLM and Flintbox Serve, for models that can think.
- Model Builder: the test bench has a switch *Think before answering*. It is off at first: models that can think, such as Qwen 3.5, answer at
  once. Until now they thought, mostly up to the length limit, and their cut-off thoughts were scored instead of an answer. Run such tests
  again. With the switch on, the thoughts have 2,048 tokens of their own; only the answer is scored, and the thoughts can be opened below it.
- Model Builder: a thinking model on another computer no longer leaves out questions as the judge.

## 1.0.3 – 2026-12-29

Corrections only. Most of them come from the first Data Prep run and training on a really rented graphics card. Updating is recommended when
you use Model Builder, Data Prep with Hugging Face datasets, or rented machines.

- Model Builder: *Set up* for Ollama no longer replaces a model of yours whose name differs in capitals only (`Support` and `support`).
- Policy file: capitals do not matter in `file_scope` and `injection_guard`. A word that does not exist no longer switches the rule off
  without a message; Flintbox then runs restricted and says why, as with a file that cannot be read.
- Search without ripgrep: a file above 20 MB is searched when it is named. In the search of a folder such files are listed as not searched.
- Knowledge bases: column names with a number sign (`Item # Description Price`) are no longer lost when a PDF is read. Pages that a website
  tells apart by `view`, `source`, `from`, `dir` or `theme` are all indexed; refresh the knowledge base to get them. Pages that `robots.txt`
  has closed since the last refresh are no longer asked for.
- Data Prep: Hugging Face datasets of questions and answers (columns such as `question` and `answer`, `instruction` and `output`, or
  `messages`) become chat examples as they are. Next to other sources they were only in the cleaned text, and a training on chat examples did
  not see them. Prepare the data again to get them. The log names datasets that are only text.
- Model Builder: the longest examples are tried before a training begins. When they do not fit on the graphics card, the batch is halved and
  the accumulation doubled; before, such a run ended with an error, in the worst case hours later. A run that failed says why on its page.
- Model Builder: after a training with a merged model the GGUF is made without downloading the base model again. A download that broke off
  cost the whole export, although nothing of it was needed. *Retry GGUF export* helps with runs that ended like that.
- Model Builder: on the test bench and in the example after a training, Qwen 3.5 stops at the end of its answer. It went on with made-up
  questions and answers until the length limit. Run such tests again; the GGUF files are not affected.
- Rented machines: a new machine with a current SSH server can be added again on Windows; *No SSH server answers* was shown although it did.
  The first setup on RunPod takes some minutes instead of more than an hour, because the Python environment no longer goes to the network volume.
  A machine that was added in another Flintbox program can be chosen as soon as the list was opened.

## 1.0.2 – 2026-12-29

Corrections only: the remaining faults of medium weight that are known. Updating is recommended to everybody, above all when you add
connectors from the registry.

- Connectors from the registry: an entry only gets the settings that are asked for it, never another key that is stored in Flintbox.
  Settings given as JSON arrive unchanged. A connector whose name begins with a digit gets its key; add it once more. A connector that you
  set up by hand is no longer replaced by a package with a similar name.
- Two Flintbox programs that use the same model: a long prompt of the other program counts as work, so its model is no longer stopped to
  make room; when the other program could not start the model, this one tries again with more reserve instead of ending with an error; and
  two programs that need the model within the same second no longer load it twice.
- The rest of an answer is shown when a model wrote a command between two code marks in the middle of a sentence. The command
  disappeared and everything after it was shown as code.
- A larger context counts as soon as the model has it. For models without a memory plan the conversation was shortened to the old size for
  up to a minute.
- The connection window takes the context size from the server that is connected now. After the address was corrected, it kept the size of
  the first server. Check *Context window* of a connection that you set up in this way.
- The conversation list is renewed again when a text is left in the search box: deleted conversations stayed in it.
- Knowledge bases: a website that is down or limits the requests no longer holds up a refresh for up to half an hour. The variants of one
  page (`?id=5&color=red`) are one document.
- Opening a link to a Word, Excel, PowerPoint or OpenDocument text file gives the model its text instead of packed bytes.
- Search without ripgrep: a file with very many matches no longer hides the other files, and a file searched alone shows up to 300 matches.
- Data Prep: documents that are rebuilt from the passages of a knowledge base (PDFs, web pages) no longer have sentences or the column
  names of long tables twice. Some short documents were dropped because of that; prepare the data again to get them.
- Model Builder: *Judge* works for test runs that were stopped or cut off, and a run that was cut off while it was judged keeps its scores.
- Model Builder: a finished build whose export was stopped is no longer called "not the finished one". Export it once more to remove the
  note.
- Model Builder: a stopped training stays on *Adapt a model* with its *Continue* button, also behind 50 newer jobs of other kinds.
- *Remove* in My models and *Delete* in the PolyStrata panel say so when another Flintbox program runs the model, instead of leaving it
  running unseen.
- A connector in the local network can sign in through the company's proxy when its sign-in service is on the internet, and
  `SSL_CERT_FILE` counts for it again.
- Audit log: entries that waited for a full disk no longer make the log look changed.

## 1.0.1 – 2026-12-28

Corrections only. Updating is recommended to everybody who uses 1.0.0.

- Rewinding a request no longer overwrites your own later work. This could happen when a file could not be restored by an earlier rewind
  because another program had it open, and the next request changed the same file.
- The permission mode chosen before the first message counts. Choosing *Plan* on the start page showed and used *Ask before changes*
  instead. The same with *Self-check*, and with a choice made while a conversation was loading.
- VS Code: a message goes to the chat that was opened last. After *New chat* it could go to the chat before.
- When the program of a model ends in the middle of an answer, the message says so also for models that fill the graphics card. In 1.0.0
  it often said only that the server had closed the connection.
- Thoughts that a model ends in the middle of a line are no longer shown as part of the answer.
- A model that went on after its Flintbox was killed can be stopped, changed and deleted. This concerns Flintbox run from source.
- Model Builder: a training that is over is no longer reported as going on at a paid machine; and before a build starts, Flintbox says
  that a training, build or test run of its own is still using the graphics card.
- Knowledge bases: documents of a website that cannot be read are named, and changed files are indexed even if the embedding server was
  busy when they changed.
- Data Prep: preference pairs are no longer lost for good after one empty answer of the judging model.
- New: the [versioning policy](VERSIONING.md).

## 1.0.0 – 2026-12-28

The first stable version. It holds what 0.24.19 has, plus the three faults its stability test found:

- When the program of a model ends in the middle of an answer, the message says so, and that sending your message again starts it
  anew. Before, it ended after a colon with nothing behind it, or was the raw text of the server's protocol (PolyStrata).
- Flintbox Serve counts requests that the other computer cancelled apart from failed ones, on its pages and in the Prometheus figures.
- Model Builder: a vocabulary that is too large for the training text is explained, with the largest one that is possible.

The finished program was tried under load with a real model on a graphics card before this release: [Stability test](docs/stability-test.md).

## 0.24.19 – 2026-12-28

A stable release: it only corrects the serious faults of 0.24.18 and before.

- PowerShell commands whose result is a table, such as `Get-ChildItem | Select-Object Name, Length`, show their output to the
  model again. Since 0.24.18 it was told that there was none.
- The guard finds keys in web searches and MCP calls again when they stand on a line of their own (since 0.24.18).
- Knowledge bases: long table rows in web pages are indexed in full again (since 0.24.18), and so are the column names of wide CSV
  and Excel files. HTML tables stay in one piece. Flintbox offers to rebuild your knowledge bases once; do it if you use web pages or
  wide tables.
- Refreshing a knowledge base with hundreds of single files no longer freezes the program (since 0.24.18), and removing many files at
  once is quick.
- Model Builder: closing the window right after *Stop* passes the stop on to the rented machine. A training in WSL is ended too.
- A mistake in a hand-edited `config.json` no longer costs you connections and keys: the file is kept among the backups before
  anything is left out, and a message says where.

## 0.24.18 – 2026-12-28

- *Always* on a command card covers only commands that stay in the folder and are not risky. Before, one *Always* let every
  later command of the conversation run, also a recursive delete outside the folder.
- Commands no longer get the environment variables that hold keys, tokens or passwords; `security.command_env` names
  exceptions.
- Writing files that other programs run by themselves (git hooks, editor tasks, shell profiles, the programs of a `.venv`)
  asks in every conversation, not only after outside content was read. With file access limited to the folder, a question of the guard no
  longer allows a write outside it.
- Many more fixes in all five programs and the VS Code extension; the [list of commits](https://github.com/HuszarosMark/flintbox/compare/v0.24.17...v0.24.18)
  names each one.

## 0.24.17 – 2026-12-28

- The documentation and the five user manuals describe the changes since 0.24.5.

## 0.24.16 – 2026-12-28

- Data Prep: a new preparation waits until the stopped one has really ended, and Stop also ends the requests that are on
  their way. Files and knowledge bases are cleaned with as many requests at a time as set, not one after the other. A
  language model on a rented machine that does nothing for 45 minutes is given up.
- A backup can be restored over a damaged database; it always failed with "another Flintbox program is working".
- VS Code: a server that cannot start is reported at once with the reason, a failed self-check is shown as failed,
  subagents are shown, and the notice that no folder is open stays.
- Setup ends the hidden server of the VS Code extension before it replaces files (from the next update on; the panel starts
  it again with your next message), and programs that are taken out lose their shortcuts and their start with Windows.
- The file search finds files in the top folder with `**/*.py`, a mistake in a search pattern is reported to the model
  instead of "No matches", and reading a huge file no longer loads all of it. Long folder searches no longer stop the program.

## 0.24.15 – 2026-12-28

- Connectors: two changes at once no longer start a program twice, a damaged plugin no longer stops all the others, long
  tool lists are read completely and again when the server changes them, and a program that hangs no longer holds up every
  message.
- Two Flintbox programs, for example the window and the VS Code server, share a sign-in to a connector without making it
  invalid for each other.
- Uninstalling or updating a plugin first ends its programs, so that its files can really be replaced.
- Updating a connector or plugin replaces the installed version completely or not at all, also when one of its files is in
  use. Plugins of a marketplace that name their skills are installed with everything else they bring.
- Connectors from the registry: optional headers may stay empty, and named arguments keep their names.
- Your own skills come first in what the agent sees, and the names of all others are listed. Skills and plugin files saved
  by PowerShell are read, `$10` in a slash command is the tenth word, and importing from VS Code and Cursor accepts files
  with comments and says when one cannot be read.
- Downloaded models are compared with the checksum Hugging Face publishes. When the beginning of a file belongs to an older
  version of it, the download starts again instead of making a mixed file. Two Flintbox programs no longer write into the
  same download, and models whose first part is small are downloaded completely.
- A file list that Hugging Face refused once is asked for again and not remembered as empty.
- A PolyStrata update that failed halfway is finished with the next installation.
- Data Prep: a Hugging Face dataset without the named text column ends with a message that lists its columns. Engine logs
  start anew above 5 MB.

## 0.24.14 – 2026-12-28

- Deleting a conversation that is still answering leaves nothing of it in the database, and what was left by earlier
  versions is removed.
- Pinned conversations stay in the list however old they are, the conversations of Flintbox RAG no longer take the place of
  the agent's, and older ones than the newest 200 can be shown. Rewinding is fast with a long history.
- Knowledge bases read documents better: paragraphs in the cells of a Word or PowerPoint table and tabs in OpenDocument
  files no longer join words, speaker notes belong to their slide, merged cells and Excel times are right, and web pages
  in older encodings keep their accents. Short pages, slides and sheets keep their own number or name. Rebuild a
  knowledge base to have this for documents that are already in it.
- A file that cannot be read as text (an old .doc, a picture, a zip) is refused with a message instead of being indexed as
  noise.
- The knowledge graph follows a document that changed, and a folder that lies below one named `build` or `dist` is watched.
- "1 level" reads the pages linked from the address and no longer everything in the site's sitemap. Starting Flintbox does
  not download the websites of a watched knowledge base again. Pages with an address of their own (`canonical`) are stored
  once, and `?ref=` stays part of an address.
- Scanned pages that could not be read are reported, one bad page no longer ends the reading, and stopping works between
  every 20 pages. Stopping a question while the ranking model loads leaves no program behind.

## 0.24.13 – 2026-12-28

- Flintbox Serve: two background servers started at the same moment no longer overwrite each other's address; the second
  one ends at once.
- The name of a shared model stays with its connection when another connection becomes the active one, and
  `name@connection` always works.
- Flintbox Serve can make a certificate on a computer with accented letters in its name, its counters for Prometheus no
  longer go down when old figures are deleted, and the key dialog always shows the present models.
- A message can no longer go to the conversation that was open before, when the next one is still loading. Pressing Enter
  twice on the start page sends once.
- A message, an approval or an answer that cannot be sent because the connection is down stays on the screen, in the app
  and in VS Code. When the server of the VS Code extension ends, the panel says so and starts it again.
- Coming back to a conversation that is still working shows every step once, answered questions stay answered, and an
  answer that ended while there was no connection is loaded.
- A new request has its rewind button at once, deleting the conversation that is answering no longer blocks the Send
  button, and the automatic title does not replace one you typed.
- Numbered lists in answers keep their numbers when there is text or an empty line between the items, and links with
  `__` or parentheses in the address work.
- An action that fails says so, for example a file that cannot be attached.
- Personas can be renamed and deleted, and several new ones no longer replace each other. Keys that were typed but not
  saved stay when another one is added.

## 0.24.12 – 2026-12-28

- With several NVIDIA cards llama.cpp now divides a model between them. The memory plan knew the first card only and
  left the rest of the model on the processor.
- The Vulkan build is asked for its work memory too, extra flags may hold a path with spaces in quotes, and the
  conversation memory of DeepSeek-type models is counted in full.
- "Fits in the GPU" on the Models page cannot be chosen without a graphics card; it showed everything.
- Newer OpenAI models (the o series, GPT-5) can be connected and used. They want `max_completion_tokens` instead of
  `max_tokens` and refuse a temperature; Flintbox now learns that from the first answer.
- Flintbox Serve: where a model answers one request at a time, people now take turns. Before, one person with many
  requests was served completely before the next one.
- Flintbox Serve: the tokens of a streamed answer count also when the client leaves before the end, and a request that had
  to wait is not answered when its key ran out of tokens, expired or was switched off meanwhile.
- Flintbox Serve: answers that are not streamed no longer show impossible speeds in the usage, a key's end date stays the
  same when the key is edited, and a request with half an emoji gets a proper error.

## 0.24.11 – 2026-12-28

- **Fixed: a stopped export left a half model that later exports used as finished,** and exporting one training could delete the base file of another. Half files
  of older versions are recognised and made again; downloads with missing parts are no longer offered.
- **Fixed in *Insight* and the inspector:** split GGUF files are read whole, weights that a repository stores twice are counted once, full fine-tunings can be opened,
  and the inspector opens its model again after a break. The test bench works with base models that have no chat template.
- **Fixed: *Stop* works at once,** also while the model reads a long prompt, while the conversation is summarized, and while a tool or connector waits.
- **Fixed: with 8,192 tokens of context the conversation was summarized at almost every step.** Several files read at once no longer make the request too long, the
  request for the summary fits too, and Flintbox says when a context is too small for its tools.
- **Fixed: calls that were cut off by the token limit** no longer block the conversation, and the model is told to write long files in parts. An answer that was cut off
  says so, a model that only thinks is stopped after three rounds, and reasoning without an opening tag is not shown as the answer.
- The page assistants of Data Prep and Model Builder keep within the context, stop at once and work with services that refuse unknown fields.
- **Fixed: on computers with a system proxy, conversations with a model on this computer were sent to the proxy.** This computer and the local network are
  now always reached directly. `OLLAMA_HOST=0.0.0.0` is understood, and *host and port are enough* also works with servers that answer every address.

## 0.24.10 – 2026-12-28

- **Fixed in Model Builder:** *Stop* works while a run is still being prepared; a run whose program was closed no longer says *Still working* for ever; a trained
  adapter stays in *My models* when merging or exporting was stopped or failed; an export that cannot start ends with a message; and a build that crashed says
  that its model is not the finished one.
- **Fixed in *Evaluation*:** the scores of the judge model were thrown away; a second test set with the same name replaced the first one and lost the examples
  taken out of the dataset; connection errors were scored as answers; and a run is judged and shown with the questions it answered, also when the test set was edited later.
- **Fixed in Model Builder with WSL:** closing the program ends the training inside Linux too, and *Continue* never runs beside a left-over one; stopping no
  longer freezes the window. *Reinstall – NVIDIA GPU* really replaces a CPU-only PyTorch, and time estimates know the RTX Ada and A laptop cards.

## 0.24.9 – 2026-12-28

- **Security, for organizations:** `allowed_providers` compares the server name as a whole, so `http://127.0.0.1` no longer lets `http://127.0.0.1.example.com`
  through; `hub_downloads: false` also stops trainings from downloading models; the policy file cannot be moved by an environment variable; long entries no longer
  break the chain of the audit log; and when the folder of a mandatory log cannot be written, Flintbox says so and delivers the entries later.
- **Security: keys in the custom headers of a connection and in the settings of MCP servers** are now encrypted, hidden in the page and kept from being sent out,
  like all other keys.
- **Security:** plugins of the Claude directory are installed in the state that was reviewed, not in the newest one; the browser cookie of the page no longer holds
  the access token; an address written as `HTTPS://` keeps its certificate check; an empty token file no longer locks every program out; and the page says
  when its access was refused instead of trying again without end.
- **Fixed: starting one model could stop another that was loading or answering.** A model somebody waits for is left alone, a server that is too busy to answer
  counts as busy, and models on the processor are no longer stopped for graphics memory they do not hold.
- **Fixed: *Stop* while a model was loading started it again,** a slow start could leave llama-server processes behind that nobody stopped, and two Flintbox
  programs started the same model twice. A model that runs in another Flintbox program is shown as such.
- A model whose port is taken by another program, or by another Windows account's Flintbox, moves to a free port instead of sending the conversation there.

## 0.24.8 – 2026-12-28

- **Security: tools that were switched off still ran when a model named them.** This concerned the organization policy `web_access: false`, *Web* off
  in a conversation, read-only subagents and the page assistants of Data Prep and Model Builder. Only tools that are offered run now.
- **Security:** in *Auto-edit*, a command that writes to a quoted path with a space or to a path from the root of the drive (`\Users\Public`) asks when
  that is outside the working folder; and incognito conversations refuse every setting that makes a model server write prompts to its log.
- **Security: the web tools no longer reach into the local network by a detour.** A public name that leads to this computer or the router is opened only
  when you wrote the address yourself, and the page assistants and the website crawler do not follow redirects there.
- A search engine you have chosen is the only one that is asked; before, the question went to Bing when it did not answer. Pages whose text is inside
  a form are readable, cells of HTML tables no longer run together, and a link to a huge file is not loaded into memory.

## 0.24.7 – 2026-12-28

- **Fixed: `edit_file` damaged files that are not UTF-8 and changed all Windows line ends.** One small edit turned every accented letter of an
  older file into a question mark, and git showed the whole file as changed. Files now keep their encoding and line ends, a text
  that cannot be stored no longer empties the file, and the VS Code panel shows the diff for such files too.
- **Fixed: the agent could wait for an answer that nobody was asked for,** when a model sent a file's content as an object instead of text.
  Arguments now get the type the tool asks for, so small models can also write JSON files.
- Rewinding says which files it could not bring back (20 MB and more), and a second attachment with the same name no longer replaces the first.
- **Fixed: knowledge bases could break while they were indexed.** When another Flintbox program was busy, one failed write left the knowledge
  bases unusable until a restart; a document that could not be stored lost its text for good; a source added during a run was never indexed;
  and changing the search mode during a run mixed old and new vectors. Damaged documents are found and read again by themselves.
- **Fixed: refreshing a website could delete pages from the knowledge base.** One broken link, one damaged attachment or a busy server ended the
  crawl, and everything not reached counted as removed. Pages are now taken out only when the site was read completely or says they are gone;
  a busy site is asked once more, and the run says what could not be read.
- An unplugged drive no longer stops the watching of the other folders of a knowledge base, and an invalid web address is refused instead of
  making the page unusable.
- **Fixed: indexing that failed looked like a success.** When the embedding model cannot be reached the run stops and says so, the knowledge
  base page shows what could not be read, and a watched file that another program has open is tried again.
- **Fixed: removing a folder also removed documents of other folders** whose name starts the same way. Two uploads with the same file name are both
  kept, dropped folders are explained instead of ignored, and the details stay as they are while a run goes on.
- **Fixed: work for a connection that was deleted went to the first connection in the list,** which could be a cloud service. This concerned
  conversations and subagents with their own model and the embedding model of a knowledge base. Now nothing is sent and Flintbox says which
  connection is missing.

## 0.24.6 – 2026-12-28

- **Fixed: after New Year, new trainings, builds and test runs were listed below the old ones** and could drop out of the list.
- **Fixed: settings could be lost when they were saved.** A key pasted after switching to the browser and back was thrown away although
  the page said *Saved*, and saving one setting undid others that had changed meanwhile, for example a freshly installed plugin or the
  daily backup switch. A page now changes only what you changed in it, and half-typed model settings stay when the list refreshes.
- **Fixed: two Flintbox programs that saved settings at the same moment lost one of the changes.** `config.json` may now also have a byte
  order mark, as Windows PowerShell and some editors write it; it was taken for damaged before.
- **Fixed: emptying *RAM to leave for your programs* stopped every automatic model start.** An empty field means the default.
- What the agent adds to its memory while you edit *Identity and memory* is no longer overwritten, and text you are typing in the side panel
  stays when the agent writes notes.

## 0.24.5 – 2026-12-27

- **Fixed: local models read the whole conversation again with every new minute.** The instructions to the model held the time; now only
  the date. In our test the first word of a follow-up question came after 0.6 instead of 17.8 seconds.
- **Fixed: with a small context, long searches were summarized at every step,** and a thinking model's summary could be empty. The
  user's request is now kept word for word, summaries leave room for the next steps, and search results are shorter in a small context.
- **Fixed: big Mixture-of-Experts files overfilled the graphics card.** The memory plan now asks llama.cpp how much the model will really
  take, and counts the layers a looped model such as Neutrino-2 runs several times. Neutrino-2 reads 124 instead of 14 tokens per second on
  a 6 GB card.
- Titles and summaries are written without thinking first (models of Flintbox's own engine).
- New: [Speed test](docs/speed-test.md) of five models and two engines in Flintbox and Flintbox RAG, and the program that measured them (`scripts/speedtest`).

## 0.24.4 – 2026-12-27

- **Fixed: a model could start on the CPU although the card was about to be free.** After stopping a model Flintbox now waits
  until the driver has given the graphics memory back before it plans the next start. A model that had to start on the CPU
  because the card was full is marked in the list, and moves to the card once there is room.
- **Fixed: the memory plan of a running model showed far too little graphics memory.** The expert cache was left out, so a full 12 GB
  card looked like "1842 of 2330 MiB". The plan also counts idle models that a start would stop.
- The memory plan names the programs that hold the graphics card when a model does not fit beside them.
- The *KV cache* setting says what it is: the precision of the conversation memory, not of the model file.

## 0.24.3 – 2026-12-27

- **Fixed: thinking models stopped thinking after the first answers.** Flintbox's own engine now gives a model its earlier reasoning
  back, as the chat templates of Qwen 4, Nemotron and others expect. Without it they saw empty thoughts and imitated them. Older
  reasoning is shortened when the context fills up. Other servers and online services never get it, and in incognito
  conversations it stays in memory like everything else.

## 0.24.2 – 2026-12-27

- **Fixed: files in new weight formats counted as 16 bits.** A 9.7 GB file of Nemotron Cascade in Q2_0 was taken for 60 GB, and most of
  it went to the processor although it fits on a 12 GB card. Sizes of unknown formats now come from the file itself.

## 0.24.1 – 2026-12-27

- **The newest llama.cpp with one click.** *Settings › Models › Memory and llama.cpp* shows whether there is a newer version and gets it
  from the project's releases: the faster CUDA build for NVIDIA cards, so Ollama is no longer needed for it. The version before is
  kept, and *Remove the downloaded version* goes back to it.
- **A model that is too new for llama.cpp says so,** and where to get a newer one, instead of the end of a log.
- The installer brings llama.cpp b13726 (was b13435).
- **Fixed: the memory planner failed on models that list a value per layer,** for example NVIDIA's Nemotron 3 and Cascade. llama.cpp
  then placed them by itself, without Flintbox's expert cache, and part of the graphics memory could stay unused.

## 0.24.0 – 2026-12-27

- **One place for models: *Settings › Models*,** in every program. The *Engine* section is gone: models that Flintbox runs itself
  are in the same list as the connections, each marked *llama.cpp* or *PolyStrata*, with start, stop, settings and log. Models
  that are not in the model picker are shown too, and the memory settings are below the list.
- **Hugging Face search in *New connection*.** *Flintbox engine › Download a model* now searches and downloads in the window
  itself, also in RAG, Data Prep and Model Builder. The *Models* page is therefore no longer in Flintbox's sidebar; Flintbox
  Serve keeps it.
- **Sign in to connectors in the browser.** Servers that want an OAuth sign-in, such as Runpod's, show **Sign in** at
  *Extensions › Connectors* instead of an error. The browser opens only when you press it, the sign-in is kept encrypted on
  this computer, and *Sign out* deletes it.
- **A model that goes in circles is stopped.** When the same call brings the same result three times, the model is told; at
  the sixth time the turn ends, whatever *Max. steps per request* is. Slow calls, such as waiting for a download, get more
  patience.
- **Actions that can cost money always ask.** Tools and commands of services that rent out computers (Runpod, Vast.ai,
  Lambda), and tools whose name speaks of buying or paying, need your OK every time, also in *Fully automatic* and with the
  guard off.
- **Manuals:** every PDF starts with an architecture diagram and the techniques behind the program.

## 0.23.0 – 2026-12-26

- **Rented GPUs for Model Builder and Data Prep.** Add a machine of RunPod, Vast.ai, Lambda or any Linux server with SSH, then
  train on it or let it run Data Prep's language model. Flintbox sets it up, sends only what the work needs and brings the
  results home.
- **It goes on without the connection.** Work on a rented machine survives a broken connection and a closed or crashed
  Flintbox, transfers go on where they broke, and small checkpoints are also kept on this computer.
- **A limit on what it costs.** Every run has a time limit that the machine itself keeps, and RunPod and Vast.ai machines stop when the
  work is done or Flintbox is gone. Lambda machines cannot stop themselves; the page says so.
- **Only confirmed machines.** A machine's identity is confirmed once and pinned, code and pickled files are not taken from it,
  and an organization can forbid rented machines (`rented_machines` in the policy).

## 0.22.0 – 2026-12-26

- **Model Builder: a stopped training run can continue.** Adapting a model now saves a checkpoint every 20 minutes. A run
  that was stopped, failed or cut off shows **Continue** and goes on from there, in the same run and folder. Finished runs
  remove their checkpoints.

- **Data Prep: its own model and speed.** The *Model* panel chooses a connection and a model for Data Prep only, and how
  many requests run at a time (2 by default, up to 64 for a rented GPU or a paid service). With a price per hour the run
  shows its cost so far.
- **Data Prep keeps your files at home.** With a model on another computer, a setup whose own files or knowledge bases
  the model would read starts only after *Send my files and knowledge bases too* is switched on.
- **Fixed: Data Prep saved answers cut off at the length limit** as cleaned text. They now count as failures and are
  asked for again next time. A model that stops answering stops the run, instead of the rest staying uncleaned.

## 0.21.3 – 2026-12-26

- **Connectors: Blender could not be added** in 0.21.2: Blender's site refuses programs the address Flintbox used (403
  Forbidden). It now takes the release file from the same site and checks it.

## 0.21.2 – 2026-12-25

- **Connectors: Blender.** The search offers the Blender project's own MCP server, which the registry does not list. It is
  optional and not part of Flintbox: it is downloaded when you add it.
- **PolyStrata beside other programs:** when a program such as Fusion holds so much graphics memory that the conversation no
  longer fits, Flintbox starts the model again with a smaller reserve and repeats the message. If that is not enough, it
  says which programs use the graphics memory instead of showing the engine's own error.

## 0.21.1 – 2026-12-25

- **The guard's level is in the chat:** a *Guard* menu next to the permission mode switches between strict, standard and
  off. It is the same setting as in *Settings › Advanced* and applies to all conversations.
- **Model Builder: a test set from a Data Prep folder.** *Test bench › New test set* takes the questions the folder keeps
  apart from training, with their reference answers. A folder made only for testing can be used whole.
- **Connectors: `.mcpb` bundles can be added from the registry,** for example Autodesk Revit's. The download is checked
  against the registry's checksum. **Autodesk Fusion** is added with one click and connects to Fusion directly.
- **Connectors with long tool descriptions work better:** Flintbox cut every description at 1024 characters, so models
  missed rules further down. Descriptions up to 5000 characters are now sent whole, and the model can read the rest of
  longer ones. In **Fusion**, scripts that open error windows are sent back, so the agent sees its errors and corrects them.
- An optional setting of a connector that has no value no longer keeps it from starting.
- In a narrow window the send button stays inside the message box; long model names no longer overlap in the test bench.

## 0.21.0 – 2026-12-25

- **Backups:** Flintbox copies conversations, knowledge bases, usage figures and settings once a day and before an update
  changes them. *Settings › Data and backups* restores a copy, also while the programs are open; what was there is backed up
  first. A damaged database or settings file is set aside and the newest good copy takes its place.
- **Database versions:** a change of the database happens completely or not at all, also when several Flintbox programs start
  at the same moment. Before, any error while adding a column, such as a busy database, counted as "already there".
- **Security: the agent's guard was tested with a model that obeys every injected order,** and these ways around it are
  closed. After reading outside content, Flintbox now asks before the agent opens an address the model put together (also in
  a path, and also when the model or a subagent wrote it down first), or one on this computer or in the local network;
  redirects into the local network are not followed. It asks before touching another computer's share, a hidden file stream,
  or its own backups, documents and logs. Names such as `run.ps1.`, `.env::$DATA` and `\\?\C:\…` are judged like the file
  they open. More files that run code later are guarded, and searches leave out matches in files that hold keys.
- Links on a web page reach the model in full, so it no longer has to guess addresses.
- **Search benchmark:** 30 more questions (no accents, English documents, questions no document answers), an optional
  check of the model's answers, and a test that fails when keyword search gets worse.
- **Documentation for your own programs:** [Local API](docs/api.md) (scripts and use without a window) and
  [Writing a plugin](docs/plugins.md). `python -m flintbox --check-plugin DIR` lists what a plugin folder provides and what is
  wrong with it. Tests check that the API page matches the server.
- **Fixed:** the changelog had no heading for 0.20.3. Tests now compare the version in every file.

## 0.20.3 – 2026-12-24

- **Fixed: a model download stopped at the first lost connection,** and one that hung could stay at 0% for minutes. Flintbox
  now connects again by itself and continues where it stopped; the download says so. A download that failed or was
  cancelled has a *Continue* button.
- **PolyStrata models: filter by size,** for example downloads of up to 20 GB.
- **Fixed: *Fastest first* sorted by the speed of the suggested size,** not of a model's fastest one, and ignored a size
  named in the filter. It now shows each model in its fastest size and sorts by that. 1-bit sizes are never suggested when a
  model has others.

## 0.20.2 – 2026-12-24

- **Flintbox Serve shows every model on this computer** on its *Server* page: what runs it (PolyStrata, llama.cpp, or
  another program such as Ollama), whether that program runs, and whether the model is offered. Before, it listed only the
  models of the Flintbox engine, without saying which of them the others could use. Models of the same name can be told
  apart by context and port.

## 0.20.1 – 2026-12-24

- **Fixed: the pages of Flintbox Serve stayed empty for many seconds** when several models of the Flintbox engine were set
  up but not running: each was asked in turn, 2 seconds per model. *Settings › Engine* of the other programs was slow for
  the same reason. A page that is still loading now says so.

## 0.20.0 – 2026-12-24

- **Flintbox Serve,** a fifth program: a computer that runs models for others needs only this one (setup type *Model server
  only*). It has everything of *Network sharing*, with the same address and key, and runs in the background without its
  window. See [docs/serve.md](docs/serve.md).
  - Access keys per person or department: models, validity, requests per minute, tokens per day, priority.
  - A fair waiting line per model, and several requests at once for models of the Flintbox engine.
  - Names of your own for models, with a second model that takes over. Models that stay loaded.
  - HTTPS with a certificate made there or your company's; allowed networks; start with Windows.
  - Usage per key and model (numbers only) with CSV export, `/health`, and `/metrics` for Prometheus.
- **HTTPS model servers** are checked against the certificates Windows trusts, so a company's own authority works. For a
  server with a certificate of its own, the connection window shows the fingerprint and asks whether to trust it.
- **Fixed: *Refresh catalog* in *Extensions* failed** ("Official: error") as soon as a marketplace had something new. When a
  refresh fails, the message now says why.
- **Performance bar above the chat:** writing speed (live while the model writes, exact when the answer is complete),
  graphics memory with the card's load and temperature, main memory with its speed in MT/s, and processor load. The
  button at the top right or *Settings › Advanced* switches it off; then nothing is measured.
- **Incognito chat** (Flintbox and Flintbox RAG, `Ctrl+Shift+N`): the conversation exists only in memory. *End and
  forget*, or closing Flintbox, removes it: no history, search, log, audit entry, memory entry or copied attachment, and
  the Flintbox engine that answered is stopped, which clears its cache. What Flintbox cannot promise is said in the window and in
  [Security](docs/security.md#incognito-conversations).
- Visited web addresses and search words are no longer written to the program log, in any conversation, and answers of
  the local API are never put into the browser's cache.

## 0.19.0 – 2026-12-24

- **Knowledge graph in Flintbox RAG:** what a knowledge base is about and how it is connected, on one page. The terms
  (phrases, names, part numbers) are grouped into coloured topics; a line means that two terms are in the same passages.
  - Click a term for its passages, its documents and the terms it appears with, or ask the model about it.
  - Search, filter by document, zoom, or open one topic. English and Hungarian word forms are counted together.
  - Made on this computer by counting, without a model or the graphics card: a few seconds for thousands of passages, and
    every connection can be checked in the text.
- **PolyStrata: every compatible model in one list,** about 2,900 at the time of writing: PolyStrata's own and all on
  Hugging Face that are built like them, each with its sizes and an estimated speed on this computer.
  - The order (*Best models*, *Fastest*, *Most downloaded*) only sorts. Before, only the first five were shown, so
    another order showed other models, and it also changed the suggested sizes.
  - The filter works while you type and also takes a size, for example `gemma abliterated q4_k_m`.
- **PolyStrata in Flintbox RAG, Data Prep and Model Builder:** *New model connection* offers it there too, with the
  progress of the download. Two programs never install at the same time.
- **Fixed: Gemma 4 and Inkling 2 files were refused** for PolyStrata ("its experts are not quantized") when they were not
  from its own list.
- **Fixed: nothing could be typed into the search field of *Extensions › Connectors*,** nor into the *Your own answer*
  field when the agent asks a question.
- **Pictures from MCP servers reach the model,** for example a screenshot of the design from a CAD program. Models that
  read images see the newest three; a text model is told that it cannot see them. The chat shows them in the tool's card,
  also in VS Code.
- **A program connected over MCP can be closed and opened again,** or started after Flintbox: the next request connects it.
  A call during which the connection broke is reported to the agent, not repeated.
- **Logos** of plugins, skills and connectors in *Extensions*.
- Skill descriptions that span several lines are read completely, not as `>` or `|-`.
- Pictures in a conversation no longer count as text when Flintbox decides whether to summarize it.

## 0.18.0 – 2026-12-23

- **Knowledge bases find the right passage more often** (measured with `scripts/rag_eval`: the answer is the first result
  for 67 % instead of 48 % of the questions, with the ranking model):
  - Optional **ranking model** that reads the first results again. It runs on the processor, about 3 seconds per question.
  - **Scanned PDFs** are read with the text recognition built into Windows, offline.
  - Chunks follow the headings and say which page and section they are from. Tables keep their column names; Word and
    PowerPoint tables, sheet names, Excel dates, speaker notes and footnotes are kept.
  - Part numbers and error codes such as `E12` or `KX-40` are searched exactly.
  - Vectors stay in memory: about 1.3 s less per search with 150,000 chunks.
  - Existing knowledge bases keep working; rebuild them once to use the new reading of documents.
- **Fixed: the PolyStrata panel in *New model connection* kept showing "installing…", "Downloading…" or "Setting up…"
  after the work was done.** Only the one on the Models page was updated.
- **Fixed: changing the permission mode while the agent waits for an answer.** Approval cards that the new mode allows
  now close and the agent goes on; before, they still had to be answered. *Always, in this conversation* does the same
  for subagents that wait with the same question. The prompt-injection guard still asks in every mode (level *strict*),
  and its card now says so.
- **The prompt-injection guard can be set in *Settings › Advanced*:** *Strict* (default), *Standard* (does not interrupt
  *Fully automatic*) or *Off*. A change applies at once, also to a question that is already open.
- Approval cards that were answered no longer come back with buttons when a running conversation is opened again.
- A model of your own PolyStrata that is also set up in Flintbox's says so, instead of offering to set it up again.
- A Hugging Face search in the PolyStrata panel keeps its results, and a text field its cursor, when an installation
  ends meanwhile.

## 0.17.3 – 2026-12-23

- **Fixed: PolyStrata could not be installed on many Windows computers** (`[Errno 2] No such file or directory: …json.gz`).
  Its package has documentation files whose paths exceed the 260 characters Windows allows by default. Flintbox leaves
  these out and unpacks into a shorter path. A folder whose own path is too long is refused with an explanation.
- **Many more models for PolyStrata:**
  - The size lists now also have the quantizations PolyStrata's setup does not offer, such as Q4_K_M and Q5_K_M of Qwen4.
  - *More models from Hugging Face* finds fine-tunes and other quantizations (for example `qwen4 abliterated q4_k_m`),
    and tells from the file itself, before the download, whether PolyStrata can run it, with an estimated speed.
  - *A GGUF file on this computer* can be used without downloading it again.
- Models that were set up in Flintbox's PolyStrata outside its list can be removed from the panel.

## 0.17.2 – 2026-12-23

- **PolyStrata built in** (Models page and *New model connection*): [PolyStrata](https://github.com/simplexai-labs/PolyStrata)
  is a separate open-source engine that runs large mixture-of-experts models much faster than llama.cpp, also when they are
  bigger than the graphics card. One button installs it; another one downloads a model, which then starts, stops when
  idle and can be shared on the network like any Flintbox engine model.
  - Always the newest stable PolyStrata release. An update keeps the installed models without downloading them again.
  - The list starts with the strongest models that still write comfortably fast on this computer (or, if you choose, the
    fastest), with an estimated speed from the graphics card, the RAM and its speed. Every size can be chosen, also
    those that exceed the graphics memory; what may not run well is marked.
  - A PolyStrata you installed yourself is found, and its models can be used where they are, also with the newest engine.
    Nothing in it is changed.
  - PolyStrata 0.2.20-poly.16 can limit its own graphics memory by mistake on 6 to 12 GB cards. Flintbox notices and
    starts it again with settings that avoid it.
  - PolyStrata's setup is not allowed to install compilers or the CUDA Toolkit on the computer.
  - It needs an NVIDIA RTX 20 card or newer with driver 580+. Not included in Flintbox: it is fetched
    from the project's GitHub page when you ask for it.
- **Small windows and layout fixes in all four programs.** Long dialogs such as *Set up the connection* scroll to the
  end; the close button no longer covers other buttons and stays in place while you scroll; Esc closes a dialog.
- In a narrow window the side panel opens below the top bar, so its button stays reachable, and a click into the chat
  puts it away. A long side panel or conversation list no longer pushes *Settings* off the screen.
- VS Code: *Send* stays visible in a narrow side bar.
- Aligned columns, icons and field heights; labels stay next to their fields when a row wraps; the model list uses the
  full width until a model is opened.

## 0.17.1 – 2026-12-23

- **Network sharing** (*Settings › Network sharing*): other computers on the local network can use the models that run
  here, whichever program runs them (Flintbox engine, Ollama, LM Studio, vLLM …), at one address:
  `http://<this computer>:<port>/v1`. Off by default; you choose the port and the connections, and it asks for an API
  key. Flintbox's own server stays on this computer. In the *New model connection* window, *Flintbox on another
  computer* takes the address and the key. Administrators can forbid it (`"model_sharing": false`).
- Addresses in 172.16–172.31 and plain computer names (`office-pc:7850`) are taken as `http://` when typed without it.
- **Quick download** on the Models page: one button fetches a model from Hugging Face, in the quantization that suits
  the graphics card and memory, and puts it into the model picker, run by the Flintbox engine. For a model that is not
  published as GGUF, Flintbox looks for its GGUF version and names the repository it comes from. The other quantizations,
  Ollama and saving only the file are still there.
- **Flintbox engine in the *New model connection* window:** the models on this computer, a file from any folder, and the
  way to the downloads.
- **Engine models start when you choose them** in the model picker, not with the first message. New ones get a context
  of 16,384 tokens (8,192 before), or less when the model was trained for less.
- **The speed under every answer** (tokens per second and the number of tokens), in the chat and in VS Code.
- **Better memory plans for models that do not fit on the card.** The output layer, which llama.cpp puts on the card
  first, is now planned for; linear-attention layers (Qwen3.5 and similar) no longer count as if they had a KV cache;
  and the KV cache is quantized when that brings more layers onto the card. A 9B model on a 6 GB card: 27 instead of 19
  tokens per second.
- Quick download recognises files with an uncompressed output layer, which are slow on small cards: it takes the usual
  file when there is one, and warns otherwise. The memory plan names the reason too.
- A download that ends while you chat shows up in the picker by itself. An older open page can no longer remove a model
  that was added meanwhile when it saves its settings.
- LoRA adapters are labelled as adapters in the model list, no longer as GGUF models with the base model's size.
- Downloads check the free disk space first, and a second click no longer starts the same download twice.
- **Fixed: setting up the WSL training environment failed with `WSL_E_DISTRO_NOT_FOUND`** when Flintbox's own
  distribution was already there: the page sent the label of the list (“FlintboxTrain (Flintbox's own)”) instead of the
  name. A label saved this way is corrected by itself.

## 0.17.0 – 2026-12-23

**Update the Flintbox app and the VS Code extension together:** the app's server now needs an access token, which
extension 0.16 and older does not send.

### Engine: memory planner
- **Automatic memory** (the default for engine models): before each start Flintbox reads the model's GGUF header and
  the card's real free VRAM from the NVIDIA driver, and decides what goes on the GPU and what stays in RAM. Parts
  needed for every token (attention, routers, shared experts, head, KV cache) stay on the GPU; MoE experts move to RAM
  first (`--n-cpu-moe`), and left-over VRAM caches them (`--moe-cache-mib`, when llama-server has it); dense models
  offload whole layers. The KV cache goes to q8_0 only when that is what makes the model fit; the context is lowered
  only when even RAM cannot hold it. Ideas from PolyStrata's engine.
- **Faster MoE models on small NVIDIA cards.** With a CUDA llama-server (Ollama's build), all experts stay in RAM, the
  free VRAM caches the most-used ones of every layer, and the CPU computes most of the others in place
  (`--moe-cache-cpu-share`) instead of copying them to the card. Models with a multi-token-prediction layer also draft
  with it (`--spec-type draft-mtp`). Measured on an RTX 3060 Laptop (6 GB) with Qwen4-35B-A3B at about 3 bits: 25-26
  tokens per second before, 37-42 now with 16k of context, 29-32 with 65k. The other backends keep the plain split:
  on the Vulkan build the cache was slower (8 instead of 11 tokens per second). Both can be switched off in *Settings ›
  Engine* (`engine.moe_cache`, `engine.mtp`); a server that does not start with drafting is started without it.
- A llama-server that has the cache but cannot leave misses to the CPU gets it only when it holds at least 1.4 times
  the experts one token needs: a smaller one made the same model 10-27 % slower than none. The key cache of
  sparse-attention indexers is counted.
- CUDA's free-memory figure on Windows can be far off (4.6 GB "free" on a 6 GB laptop card where another server held
  5.1 GB): the planner uses the driver's figure and keeps a reserve (512 MiB with a display, 256 without), so a start
  no longer spills into slow system memory.
- **Checked after the start:** too little VRAM left, or an out-of-memory failure, restarts the model with more room;
  the last try is llama.cpp's own `--fit`.
- **The prompt cache** (`--cache-ram`) is sized from the free RAM after the model and 4 GB for your programs, instead
  of llama-server's fixed 8 GiB.
- **Memory goes back:** engine models stop after 20 idle minutes (configurable, per model too), and idle Flintbox
  models are stopped when a new one needs their VRAM.
- *Settings › Engine* shows the card, the free RAM, the plan of each model and the new memory settings.

### Security
- **Prompt-injection guard.** What the agent reads (web pages, search results, MCP results, files, knowledge-base
  excerpts, project instruction files, MCP tool descriptions) is cleaned (chat-template control tokens broken up,
  hidden Unicode removed and revealed), marked as untrusted data for the model, and searched for injection signals,
  which are shown on the tool card. After a conversation has read outside content, commands, writes to files that run
  code (scripts, git hooks, CI workflows, editor tasks…), MCP tools that change things, saving memory or skills, and
  fetching web addresses the conversation has not seen ask first, in every permission mode. Levels: strict (default),
  standard (not in YOLO), off.
- **Secrets stay in:** web and MCP calls carrying a known key or something shaped like one are refused; reading
  credential files (`.env`, SSH keys, cloud credentials, browser profiles, Flintbox's own settings) always asks;
  writing into Flintbox's data folder asks.
- **Access token for the local API:** other programs and users on the computer can no longer drive Flintbox. The
  desktop window logs in with an HttpOnly cookie; the VS Code extension passes a fresh token to the server it starts.
  Engine model ports get their own API keys.
- **Browser protections:** strict Content-Security-Policy, no framing, no referrer; state-changing requests from
  another local port are refused.
- **Keys at rest:** API keys and tokens in `config.json` are encrypted with Windows DPAPI.
- **Audit log** (`logs/audit`, on by default): tool calls, approvals, injection signals, blocked leaks, settings
  changes, MCP starts, installs and downloads, in a SHA-256 chain; `python -m flintbox --verify-audit FILE` checks it.
- **Organization policy** (`%ProgramData%\Flintbox\policy.json`): allowed permission modes, working-folder-only
  writes, web access, lowest guard level, mandatory token and audit (also to a shared folder), allowed model endpoints
  and MCP servers, no plugin installs, no model downloads.
- New guide: [docs/security.md](docs/security.md), with a checklist for company use.

### Fixed
- **VS Code:** the chat panel stayed blank after *Restart the Flintbox server*, *Try again* or choosing the install
  folder. It loads again now, with the chat.
- **Data Prep:** a preparation without the language model that was stopped early could not be started again in the same
  folder (*not empty and is not a Data Prep folder*). The folder is now marked as a Data Prep folder from the start,
  as unfinished until it completes.
- **Data Prep:** a clean-text folder in which every document was removed was reported as finished with no text; it
  now stops with *No text was left after cleaning*.
- **Model Builder:** with *Official releases only*, a search such as `qwen3` dropped the generation and listed every
  Qwen model (Qwen2.5 too). Only the bare family name is removed from the query now.

### Documentation
- New, detailed user manuals: **Flintbox Data Prep** and **Flintbox Model Builder** (they replace the Flintbox LoRA
  and Flintbox LLM Builder manuals); every option is explained with its default and its effect. The Flintbox and
  Flintbox RAG manuals are updated for the four-program suite; all screenshots are new.
- Reference guides renamed to match the program: `docs/model-builder-results.md` (was `lora.md`) and
  `docs/new-model.md` (was `llm-builder.md`); outdated program names fixed in the guides, CONTRIBUTING, the issue
  templates and an error message.
- The screenshot pipeline (`scripts/manuals`) covers Data Prep and Model Builder: a prepared demo folder, scripted
  assistant answers, and a fixed training environment in place of the local one.
- The Flintbox manual has new chapters on the engine (which models run, automatic memory, the expert cache and
  drafting, measured speeds) and on security (the guard with an example, the access token, keys, the audit log, the
  company policy), and on the VS Code extension. The engine guide lists the supported models and compares the engine
  with PolyStrata.
- The four manuals are much longer and more detailed (Flintbox 49, RAG 30, Data Prep 42, Model Builder 61 pages): how
  a preparation, a search and a training work inside, worked examples from start to finish, the VRAM estimate and the
  LoRA parameter count calculated step by step, method and settings guides, every tool, score and file, and FAQs.
- Screenshots never show the models of the machine that takes them: Ollama models that are not part of the demo get
  neutral demo names automatically. A real Data Prep run with the scripted model is captured too.

## 0.16.0 — 2026-12-22

### Flintbox Model Builder (replaces Flintbox LoRA and Flintbox LLM Builder)
- **One program to make a model your own.** A start page with two ways: *Adapt an existing model* and *Build a new
  model* (inherit layers, distill, from scratch – the former LLM Builder). My models, the test bench, insight and the
  model inspector are part of it. The installer removes Flintbox LoRA and Flintbox LLM Builder and their shortcuts;
  `--app lora` and `--app builder` open Model Builder (port 7880).
- **Methods.** QLoRA as a choice of its own (the usual one), LoRA, **DoRA**, **full fine-tuning**, **continued
  pretraining** (LoRA on clean text), **DPO** (the base model with the adapter off is the reference – no second copy in
  memory) and **ORPO** (no reference). **rsLoRA** for every adapter method; 4-bit loading for every adapter method.
  The evaluation part of the data is measured before and after training; DPO and ORPO report the preference accuracy.
  A base model without a chat template is taught ChatML.
  The VRAM estimate is calibrated on measured runs; DPO and ORPO compute their scores only for the answer tokens, in
  chunks (half the time and 0.6 GB less memory than a plain implementation).
- **Base model search with filters**: size (min / max billions), release date (last 3 / 6 / 12 / 24 months), family,
  licence, sort, chat models only, and *fits my GPU with this method*; every result shows the training VRAM estimate
  for the chosen method. Quantized and exported copies (GGUF, AWQ, GPTQ, MLX, MLC, ExecuTorch, LiteRT…) are left out.
- **Training data only from Flintbox Data Prep** – the folders that can train the chosen method are listed. Dataset
  generation is gone from the training program; datasets kept from Flintbox LoRA still train the chat methods.
- **Training in WSL (Linux).** The training environment can be set up inside a WSL 2 distribution (uv, Python 3.12,
  PyTorch CUDA, Liger kernels, flash-linear-attention, bitsandbytes – no `sudo`, nothing changes in Windows) and chosen
  for training, building and the GGUF export. Near the VRAM limit it is many times faster: Windows silently spills
  into shared system memory (measured with Qwen3-4B QLoRA on a 6 GB RTX 3060: 35.8 s per step on Windows, 1.03 s in
  WSL), and *Adapt a model* warns about it. Optional Liger kernels save 16–19 % VRAM (slower; off by default).
  Paths and variables are translated; *Stop* ends the Linux process.
  The WSL environment lives in **Flintbox's own Ubuntu 24.04 distribution (`FlintboxTrain`)**, stored in a folder you
  choose (by default on the roomiest non-system drive); your other distributions are not touched.
- **Installer:** *Training environment – Windows* and *Training environment – WSL* are separate components, with a
  page for the WSL distribution's folder. With both installed, Model Builder lets you choose which one trains; with
  only WSL, it trains there.
- **Training assistant** with fixed instructions (your Flintbox model) – see *Assistants* below.

### Assistants with web access, images and the page's settings
- **Data Prep has a data assistant**: it searches the web for sources, checks them (reachable, robots.txt, language,
  amount of real content, pages below the address), adds the good ones, reviews what you added and the prepared result,
  sets the options, and looks at images you attach or paste. The preparation still starts only with your button.
- **Model Builder's assistants** (*Adapt a model*, *New model*) read and change the settings themselves: method, base
  model (searched with the filters – official releases that fit the GPU by default), data folder, training settings;
  the design, its size and a time budget (“what fits in one night?”) worked out by the program.
- All three use your Flintbox model with fixed instructions and tools, show each step while they work, list every
  change with **Undo**, read only public web addresses (never this PC or the LAN), and treat web pages as data.
- The base model search has an **Official releases only** filter, and leaves out vision-language, audio, embedding,
  reranker and encoder-decoder models.

### Model inspector
- **Prediction flow** (logit lens): what the model would answer after every layer, as a tokens × layers grid coloured by
  the probability of the final answer, with a curve per token and the layer where the model settles; *Play from the
  bottom* reveals it layer by layer.
- The layer strip shows every layer as a bar sized by its parameters; *Step through the layers* walks the live view or
  the attention view through the model; a clicked token stays highlighted across the views.

### Flintbox Data Prep
- **Flintbox conversations** as a source: chosen chats become chat examples as they are (with the tool calls, if you
  like) – the feature of Flintbox LoRA's dataset builder, now where the data is prepared.
- *Train with it in Flintbox Model Builder* replaces *Add to Flintbox LoRA datasets*.

### Also
- Upgrading: the installer replaces Flintbox LoRA and Flintbox LLM Builder with Flintbox Model Builder. Trained models,
  datasets and data folders stay; the design and form last used in those two windows are not carried over.
- The PDF manuals of Flintbox LoRA and Flintbox LLM Builder describe the programs up to 0.15; Flintbox Data Prep and
  Flintbox Model Builder are described in [docs/data-prep.md](docs/data-prep.md) and
  [docs/model-builder.md](docs/model-builder.md).

## 0.15.0 — 2026-12-22

### Flintbox Data Prep (new program)
- **A fifth program for training data.** Choose web sites (crawled completely), files and folders, Flintbox RAG
  knowledge bases and Hugging Face datasets, the **training type** (QLoRA, LoRA, DoRA, full fine-tuning, continued
  pretraining, a new model, preference tuning with DPO / ORPO) and a folder. Your local model cleans the text and writes
  the data in the format of that type: clean running text, chat examples, or preference pairs.
- **Fixed instructions for the local model** (shown in the program): cleaning word for word, writing self-contained,
  grounded question-answer pairs, and an answer without the source as the rejected side of a preference pair. Thinking
  is off, the temperature low, and every answer is checked – valid JSON, grounded in the source text, no “according to
  the text”, no duplicate questions – with the removed counts in the result.
- **Preference pairs are judged.** The rejected side is the model's answer without the source text, and a pair is kept
  only when the model, comparing it with the source, finds it clearly worse; questions that general knowledge answers
  just as well do not become pairs.
- The web crawler counts the pages it could not download (HTTP status, robots.txt), and Data Prep says when a site
  refuses automated downloads (Wikipedia, for example) instead of finishing with no pages.
- **Documented folder format** `flintbox-data` v2 (`flintbox-data.json`, `text/`, `chat/`, `preference/`), see
  [docs/data-prep.md](docs/data-prep.md). Answers are cached, so a stopped run continues where it was. Saved setups,
  a look at the first examples, and *Add to Flintbox LoRA datasets*.
- Own entry in the installer (component *Flintbox Data Prep*), Start menu shortcut, port 7900, `--app dataprep`.
- A clear message when the page loses its program (closed or restarted) instead of “Failed to fetch”.

### Flintbox LLM Builder
- **Training data comes from a Data Prep folder.** The sources, the cleaning settings and *Prepare data* moved to
  Flintbox Data Prep; step 4 chooses a finished folder. Designs saved earlier lose their sources when opened.

### Documentation and quality
- **User manuals.** Illustrated PDF manuals for Flintbox, Flintbox RAG, Flintbox LoRA and Flintbox LLM Builder in
  `docs/manuals`, generated from Markdown and screenshots of the programs running on synthetic demo data
  (`scripts/manuals`). Flintbox Data Prep has no PDF manual yet (see [docs/data-prep.md](docs/data-prep.md)), and the
  LLM Builder manual still shows the earlier training-data step.
- **Tests.** A pytest suite for the server, the agent tools, RAG, the folder watcher, training, evaluation and the
  Builder helpers, node:test tests for the Markdown renderer and the VS Code extension, and a *Tests* workflow that
  runs them with ruff on every push. Flintbox Data Prep has its own unit, API and page tests (`tests/test_dataprep*.py`,
  `tests/js/dataprep.test.js`).
- Contributing guide, issue and pull request templates, Dependabot for the workflows, `.gitattributes`.
- Removed the code that took over data and settings from versions before 0.14.0. To upgrade from one of those,
  install 0.14.0 first.
- The last Hungarian labels in the UI are English (test runs, the base model, the *original* badge in Models).

## 0.14.0 — 2026-12-18

### New name, new icons
- The project, the four programs (*Flintbox*, *Flintbox RAG*, *Flintbox LoRA*, *Flintbox LLM Builder*), the installer
  (`Flintbox-Setup-<version>.exe`), the VS Code extension (`flintbox.flintbox`, settings `flintbox.*`) and the
  repository (`HuszarosMark/flintbox`) carry the name Flintbox. The data folder is `~/.flintbox` (`FLINTBOX_HOME`).
- Project instruction files: `FLINTBOX.md` / `.flintbox.md`.

### VS Code extension on the marketplaces
- **Flintbox in the Extensions view.** The VS Code extension is published as *Flintbox* (`flintbox.flintbox`) to the
  Visual Studio Marketplace and Open VSX, so it can be found and installed (and updated) from VS Code, VSCodium or
  Cursor. A release publishes it automatically (`.github/workflows/marketplace.yml`, Trusted Publishing – no stored
  token). See [docs/vscode.md](docs/vscode.md#publishing).
- **Without the Flintbox app,** the panel now explains what is missing, with *Download Flintbox*, *Try again* and *Flintbox is
  installed elsewhere…* (picks the folder and saves `flintbox.installPath`). New command *Flintbox: Download the Flintbox app*.
- Marketplace listing: description, links, gallery banner; the extension's README starts with the requirements.
- `SHA256SUMS.txt` in releases has LF line endings, so `sha256sum -c` works on Linux and in Git Bash.

## 0.13.0 — 2026-12-18

### Flintbox for VS Code
- A new VS Code extension, `flintbox-0.13.0.vsix`, released alongside the installer. It adds a Flintbox chat panel to the
  activity bar, where the agent works in the open folder with the models, tools, MCP servers and skills set up in
  Flintbox. See [docs/vscode.md](docs/vscode.md) and [vscode/README.md](vscode/README.md).
  - The open file, the cursor line and the selection are sent with each message (*Editor context*), and
    `Ctrl+Alt+K` asks about the selection. The *Problems* button adds the file's errors and warnings.
  - A file change opens as a VS Code diff before you approve it. Changed files are listed after each turn, with
    *Undo these changes*.
  - Paste, drop or attach images (vision models).
  - The model, permission mode, file access and web access can be switched in the panel. Each folder has its own
    chat history.
- **File access setting.** A chat can be limited to its working folder. The server refuses writes outside the
  folder, and commands always ask, even in YOLO, because a command can write anywhere. *Whole computer* keeps the
  previous behaviour.
- **Web access setting.** With web access off, the web tools are not offered to the model at all.

### Server
- **Headless mode:** `Flintbox.exe --headless [--port N] [--parent-pid P]` runs the agent server without a window, next
  to an open Flintbox app. It exits when process `P` ends, and logs to `~/.flintbox/logs/flintbox-headless.log`.
- New session settings: `file_scope` (`workspace` / `machine`), `web`, `client`, plus `model` when a session is
  created. A message can carry a separate `display` text, which is what the chat history shows.
- **Browser access hardening.** CORS is allowed only for VS Code webviews. A WebSocket opened by a page from any
  other origin (other than `127.0.0.1` / `localhost`) is refused, so a web page in your browser cannot drive a
  local Flintbox.

### Build
- `packaging/vsix.py` packs the extension without Node.js. `build.ps1` runs it after the installer.

### 0.13.7 (patch) – watched knowledge bases, release workflow
- **Knowledge bases can watch their folders.** *Watch for changes and update automatically* re-indexes only the
  files that changed, as soon as they change: new and edited files are added, deleted and moved ones removed. It uses
  Windows change notifications, so a watched drive is not walked again; shares without notifications are polled.
  See [docs/rag.md](docs/rag.md#watching-folders).
- **Fix:** a refresh while a source folder or drive was not available deleted that source's whole index. Its
  documents now stay, and the run reports the source as not found.
- **Release workflow on GitHub Actions** (`.github/workflows/release.yml`): builds the four programs, the installer
  and the VS Code extension and attaches `SHA256SUMS.txt`. Code signing through SignPath Foundation is prepared in it
  but not active yet, so the installer is still unsigned. See [docs/signing.md](docs/signing.md).
- `build.ps1 -Stage exes|package` builds the programs and the installer separately, so the programs can be signed in
  between.
- All four programs carry the product name *Flintbox* (their own names are in the file description), and the installer
  has version information.
- README: a *Privacy* section (Flintbox sends no telemetry) and a note that the installer is not code-signed yet.
- The repository is public.

### 0.13.6 (patch) – security review, MIT licence
**Security fixes**
- **VS Code: a folder could run a program.** The extension read `flintbox.serverCommand`, `flintbox.installPath` and
  `flintbox.serverUrl` from any settings level, so a repository's `.vscode/settings.json` could make the Flintbox panel run a
  command, start another `Flintbox.exe` or talk to another server; it could also switch the panel to YOLO and whole-machine
  access. These settings are now machine/application-scoped and read from the user's settings only. The panel can
  change only its four own settings. The extension no longer runs in untrusted (Restricted Mode) workspaces.
- **Web pages could drive the local server.** Requests to a host name other than `127.0.0.1` / `localhost` /
  `[::1]` are refused (DNS rebinding), and so are state-changing requests and WebSockets from a foreign `Origin`
  (before, a page could send body-less POSTs such as stopping jobs or GPU processes; `Origin: null` was accepted for
  WebSockets).
- **Path traversal in API ids.** Request paths with `..`, `.` or backslash segments are refused. Before, an id such as
  `..\..` in `DELETE /api/evals/runs/{id}` reached `rmtree`.
- **Plugin marketplaces.** A marketplace file's plugin names and paths could point outside Flintbox's folders (an existing
  folder there was deleted before install), and a git address starting with `-` was read as a git option. Names must
  now be plain names, paths must stay inside the source, addresses must be `https://`, `ssh://` or `git@`, and git
  gets them after `--`.
- **Markdown images.** Images in a model's answer were loaded automatically, which lets a model steered by a web
  page or file send data away in the image address. They are now shown as links.
- Hugging Face downloads keep file names inside the model folder; `skill_manage` refuses an empty name (which pointed
  at the whole skills folder).

**Fixes**
- Saving settings from several Flintbox programs at once could fail on Windows (shared temporary file, replace refused
  while another program read the file). Each process now uses its own temporary file and retries.

**Licence and notices**
- Flintbox is released under the MIT License (`LICENSE`; the VS Code extension too).
- The installer contains `LICENSE.txt` and `THIRD-PARTY-NOTICES.txt` with the licences of the Python runtime and the
  48 frozen libraries and of uv, MinGit, Node.js, ripgrep and llama.cpp (generated by `packaging/notices.py`). uv's
  and llama.cpp's own licence files are now shipped next to them.
- New `SECURITY.md`: what Flintbox protects against, what it does not, and how to report a vulnerability.

### 0.13.5 (patch)
- **VS Code uses the Flintbox app's model.** The panel's model list starts with *Same as Flintbox app*, the default: the chat
  uses the model chosen in the Flintbox app, read on every turn, so switching there (for example to a model served by
  another PC on the network) switches VS Code too. Before, each new VS Code chat recorded the model shown at that
  moment and kept looking for it. A model chosen in the list still stays with its chat (session meta
  `model_pinned`). Chats from 0.13.0–0.13.4 follow the Flintbox app when they are opened. The list is refreshed when the
  panel comes back into view.

### 0.13.4 (patch)
- **LLM Builder: no false alarm about `causal_conv1d`.** With a Qwen 3.5 / 3.6 design, transformers warned that
  `causal_conv1d` "is falling back to its reference PyTorch implementation … much slower". That package has no
  Windows build, and the 4-wide convolution it covers is a small part of the work; the Gated DeltaNet layers, which
  matter for speed, run on flash-linear-attention. The warning is dropped, and the log now says which kernels run –
  with a clear warning if flash-linear-attention is missing.
- **LLM Builder: the training environment is not reported missing while it is busy.** When the check of an
  installed environment fails or times out (for example during a build), the badge says *not confirmed* with the
  reason instead of *missing* with an install button, and the failed result is not cached.

### 0.13.3 (patch)
- **Auto-edit runs commands that stay in the working folder.** Before, every command asked. Now a command runs without asking if it stays in the folder: it names no path outside it (absolute, `..`, `~`, `$env:`/`%VAR%`) and is not risky (recursive delete, package install or removal, download, `git push`/`reset --hard`/`clean`, stopping processes, registry, system or environment settings, administrator rights). Other commands ask, and the card says why.
  The same check applies in YOLO with *This folder only*. *Ask* mode still asks before every command. The check
  reads the command text only (new `flintbox/cmdcheck.py`); it is a guard against mistakes, not a sandbox.
- **VS Code:** the command approval card shows the reason it asks.

### 0.13.2 (patch)
- **Shorter, proportionate answers.** The agent's instructions now separate questions from tasks:
  - a question is answered directly, using tools only to look up what the answer needs;
  - files are never changed and commands never run unless the user asked for it;
  - answers lead with the answer, and their length matches the question.

  Before, a question like "what is in the image?" could turn into dozens of tool calls and unrequested edits.
- **Plan mode.** The model is told that commands and file changes are switched off. When asked to run something,
  it says so in one sentence instead of searching for tools or delegating to subagents.
- **VS Code:** the editor context sent with each message is marked as background, not as part of the request.
- **VS Code: Flintbox's changes are visible.**
  - Before each message, the folder's unsaved files are saved (`flintbox.saveBeforeSend`, on by default). Before, an
    editor with unsaved changes kept showing its own text after Flintbox changed the file on disk, and saving it then
    overwrote Flintbox's change.
  - If a file changes on disk while its editor has unsaved changes, VS Code warns and offers *Compare* or *Load
    Flintbox's version*.
  - The *Changed files* card has a *show changes* link per file. It opens a diff of the file before the turn
    against the file now (new endpoint `GET /api/sessions/{id}/before?turn=&path=`).
- **VS Code:** the command approval explains why it asks (*This folder only*, or *Auto-edit*) and that *Always in
  this chat* stops it.
- A step's duration no longer includes the time spent waiting for approval.
- **VS Code look:**
  - the panel uses solid colours instead of gradients;
  - your messages, the Flintbox mark and the reasoning line are green-based;
  - the purple accent is gone.

### 0.13.1 (patch)
- The VS Code chat panel has a new look, still in the VS Code theme's own colours:
  - your messages are tinted bubbles on the right, and Flintbox's answers carry a small *Flintbox* name line;
  - approvals, questions, changed files and errors are soft coloured panels instead of framed boxes;
  - tool steps are single lines with a coloured dot (read, write, command, web), and details open on click;
  - settings are rounded pills with a Web switch;
  - the input box grows with the text, with round Send and Stop buttons;
  - a new chat opens on a welcome screen that shows the folder and the active settings;
  - code blocks show their language and a copy button.
- Fix: reopening a chat whose turn was still running showed that turn's steps twice.

## 0.12.0 — 2026-12-18

### Self-contained installer
- The installer ships every tool the programs use, so nothing has to be installed separately:
  - uv / uvx 0.14.0;
  - MinGit 2.56.1;
  - Node.js 26.15.1;
  - ripgrep 16.0.0;
  - llama.cpp b13435 (`llama-server`, `llama-quantize`, Vulkan + CPU);
  - the matching GGUF converters.

  They live in `<install folder>\tools`. Each download is pinned to a version and verified against its published
  SHA-256 at build time.
- **Training environment, an optional component (+ ~6 GB download).** When it is selected, setup downloads the
  training environment once, after copying the files, with progress in a console window. It contains PyTorch with
  CUDA, the training libraries and Python 3.12.
  - A new setup type, *Flintbox and Flintbox RAG only*, downloads nothing.
  - Setup warns when the selection does not match: the environment without the training programs, or the training
    programs without the environment.
  - The *Ready to install* page lists what will be downloaded.
  - An existing environment is detected and not downloaded again.
  - Without an NVIDIA GPU, the CPU build is installed.
- The Flintbox engine works without Ollama, using the bundled Vulkan build of llama.cpp (NVIDIA, AMD, Intel). Ollama's
  CUDA build is still preferred when Ollama is installed.
- GGUF export no longer needs git: the converters ship with Flintbox. A checkout of your own in `~/.flintbox/tools/llama.cpp`
  still takes precedence.
- The install buttons in Flintbox LoRA and the LLM Builder say that the ~6 GB is a download and disk space, not GPU memory.

## 0.11.0 — 2026-12-18

### Documentation
- New documentation set:
  - [architecture](docs/architecture.md)
  - [Flintbox](docs/flintbox.md)
  - [Flintbox RAG](docs/rag.md)
  - Flintbox LoRA (`docs/lora.md`, now part of [Model Builder](docs/model-builder.md))
  - [Flintbox engine](docs/engine.md)
  - [configuration](docs/configuration.md)
  - [troubleshooting](docs/troubleshooting.md)
- The README is rewritten as an overview of the suite.

### Fixed
- **Flintbox RAG:** after changing a knowledge base's embedding model, an ordinary index run re-embedded the files but
  skipped web pages whose content had not changed. Those pages stayed without vectors. Changing the model now
  re-embeds every file and page.
- **LLM Builder** (0.10.1): web sites and Hugging Face datasets proposed by the design assistant showed as empty rows
  and were not crawled.
  - Entries are now accepted as plain addresses or under any key, completed with `https://` and de-duplicated. This
    happens in the UI, on save and during data preparation.
  - The assistant is told the exact format.

## 0.10.0 — 2026-12-18

### LLM Builder: training data
- **Web sites as sources.** Any address is crawled completely, like Flintbox RAG does it, with depth and a page limit per
  site.
- **Several Hugging Face datasets**, streamed and mixed by weight (3 : 1 gives 75 % / 25 %).
- **Rule-based cleaning:**
  - site-wide boilerplate (lines repeated on ≥ 30 % of a site's pages);
  - page furniture (menus, cookie notices, sharing links);
  - hard-wrapped lines;
  - short, garbled, menu-like or mostly repeated pages;
  - exact and near-exact duplicates, and repeated paragraphs.
- **Model-based cleaning** (optional, for web pages or all text). The active Flintbox model rewrites each page into clean
  running text, keeping the content word for word, or drops it. Results are cached, so a stopped run resumes.
- **Prepare data** writes all training text into a folder you choose:
  - `data/*.jsonl` for the training text;
  - raw pages;
  - the cleaning cache;
  - `manifest.json`, with counts, token estimates and drop reasons.

  The build reuses the folder while its signature matches the sources and quality settings.

### LLM Builder: speed optimizer
- Before training, the optimizer measures every micro-batch size that divides the effective batch, with and without
  activation checkpointing. While it measures, it reserves the optimizer state, so the winner also fits during
  training. The effective batch does not change, so neither does the learning result.
- Adaptive loss-chunk size, dense loss slices, fused AdamW for small models, TF32, pinned memory, and one GPU sync
  per report.
- Measured on an RTX 3060 Laptop (6 GB):

  | Model | Before | After |
  |---|---|---|
  | 8M | 23.1k tok/s | 69.7k tok/s |
  | 61M | 7.4k tok/s | 10.4k tok/s |
  | Qwen 3.5 inherit, 503M | 1.48k tok/s | 1.58k tok/s |

- Out-of-memory ladder, in order:
  1. checkpointing;
  2. a smaller loss chunk;
  3. a smaller micro-batch;
  4. as a last resort, shared memory.
- The size advisor's time estimate is calibrated to these measurements.

## 0.9.0 – 0.9.2 — 2026-12-17

### Flintbox LLM Builder (0.9.0), the fourth program
- Start modes:
  - **inherit:** keep the most influential layers of a Qwen 3.5 teacher by block influence, then heal by
    distillation;
  - **distill:** a new model of any shape trained on the teacher's soft targets;
  - **from scratch:** own SentencePiece tokenizer, Llama layout.
- Architectures: Qwen 3.5 / 3.6 hybrid (Gated DeltaNet + gated attention, 3 : 1), Qwen 3 dense, Llama mini.
- Size advisor for any GPU, with parameter, memory, token and time estimates.
- GPU check: unloads Flintbox's engines and Ollama models, lists other GPU users.
- LISA-style layer-wise training and 8-bit optimizer for larger models in the same VRAM.
- Teacher-written training text and answers.
- Chat fine-tuning on Flintbox LoRA datasets.
- Design assistant: the active Flintbox model proposes changes that can be applied in one click.
- Output: one GGUF (Q8_0 by default) for Ollama and llama.cpp; listed in *My models*.

### Model inspector (0.9.1)
- **Live view:** FFN neuron activations per token and layer, and each neuron's reaction to every token.
- **Attention:** token × token maps per head, with a guess of each head's role.
- **Weights:** block heat maps, statistics and histograms of every matrix, also for GGUF files of any size and
  quantization (split and MoE files included).
- Runs on the CPU in the training environment.

### Fixed (0.9.2)
- With output type **F16**, the GGUF export deleted its own result: the temporary and the final file were the same.
  Affected the LLM Builder and Flintbox LoRA. Models built before can be exported again from *My models*.

## 0.8.0 — 2026-12-17

### Flintbox LoRA
- **Training folder:** a default output folder and a per-training *Save to*. Base-model GGUFs go to its
  `base-models` subfolder.
- **Every training ends with GGUF files:**
  - the adapter (safetensors and GGUF);
  - a standalone merged GGUF (Q4_K_M by default, up to F16).

  The export can be retried without training again.
- **My models:** every training is a model of its own, with an engine chosen per model:
  - llama.cpp standalone;
  - llama.cpp base + adapter;
  - Ollama.

  Nothing is added to the model picker by itself.
- Each training keeps a copy of its dataset.

### Fixed
- 4-bit GPU training on Windows failed with `No module named 'triton'`. transformers' hub kernels are now disabled for
  training and evaluation.

## 0.7.0 — 2026-12-17

- **Flintbox RAG research chat:**
  - reasons first;
  - searches the selected knowledge bases, then the web if allowed;
  - cites `[n]` and URLs;
  - knowledge bases and web access are set per conversation.
- Conversations are kept per program.
- The program is renamed *Flintbox LoRa* → **Flintbox LoRA**. The installer removes the old files.
- The interface, messages, prompts, installer and documentation are in English.

### Fixed
- A message sent right after creating a conversation could be dropped.

## 0.6.0 – 0.6.1 — 2026-12-17

### Flintbox engine (0.6.0)
- Built-in llama.cpp runner. It finds `llama-server` (own folder, `PATH`, or the copy bundled with Ollama) and picks
  CUDA > ROCm > Vulkan.
- LoRA results run as a shared quantized base GGUF + an adapter GGUF.
- Per model:
  - context;
  - KV-cache quantization;
  - `--n-cpu-moe`;
  - LoRA strength;
  - draft model;
  - extra flags.
- Downloaded GGUFs run in one click.

### Flintbox RAG: whole-website indexing (0.6.1)
- Crawls every page below an address. Uses links and sitemaps, follows PDF and Office attachments, and respects
  `robots.txt`, `noindex` and `nofollow`.
- Depth and page limit per source (default: whole site, 3000 pages).
- Incremental refresh by content hash. Pages of unreachable sites are kept.

### Fixed
- The GGUF converter supports llama.cpp's new `conversion` package; this also fixes the Ollama export.
- The quick LoRA wizard lists many more trainable models, with search and a *New* filter.

## 0.5.0 — 2026-12-16

- **Three programs (0.4):** Flintbox, Flintbox RAG and Flintbox LoRA. They share one data folder and runtime, and the installer
  has selectable components.
- **Test bench:**
  - held-out test sets;
  - base model vs. several trainings vs. any connected model;
  - token F1, ROUGE-L, keywords, reference perplexity, change from the base, optional LLM judge.
- **Insight:**
  - architecture from file headers without downloading weights;
  - quantization and memory calculator with MoE offload advice;
  - LoRA ΔW heat maps and spectra;
  - a knowledge base's vector space in 2-D.

## 0.3.0 — 2026-12-16

- Model connection wizard:
  - local server discovery;
  - cloud presets;
  - context detection;
  - test message;
  - custom headers.
- Knowledge bases: PDF, Office, Markdown, code and web sources. Keyword search, plus hybrid search with an embedding
  model, and answers with citations.
- Hugging Face models page:
  - trending and newest models;
  - filters for size, format, quantization and *fits this machine*;
  - download into Ollama or as GGUF.
- Quick LoRA wizard for small models, with training data generated from a knowledge base.

## 0.2.0 — 2026-12-14

- First desktop release: native WebView2 window with the server in the same process, and the child processes end with
  the window.
- Extensions: Claude plugins, Anthropic skills and the MCP registry, with one-click install. Plugin commands and
  skills appear in the `/` menu, and plugin agents become subagent roles.
- LoRA / QLoRA training: datasets from conversations or JSONL, live loss curve, merge, GGUF export.
