# Troubleshooting

Every program writes its log to `~/.flintbox/logs/`. Every job keeps its full log in `~/.flintbox/train/jobs/<id>/log.txt`,
which is also shown in the job view. Start there.

## Installation and start-up

| Symptom | Cause | Fix |
|---|---|---|
| The installer says a Flintbox program is running | Files in use cannot be replaced | Close all Flintbox programs, then run the installer again |
| The window stays blank | WebView2 Runtime missing or broken | Install the *Microsoft Edge WebView2 Runtime* (Evergreen) |
| A second window does not open | Each program allows one instance | The running window is restored and brought to the front instead |
| Port already in use | Another program holds 7860, 7870, 7880, 7890 or 7900 | Flintbox picks a free port automatically; set `FLINTBOX_PORT` to choose one |

## Data and backups

| Symptom | Cause | Fix |
|---|---|---|
| "… was damaged and has been replaced by the backup of …" | The file failed its check at the start, for example after a power cut | Nothing to do. The damaged file is kept in `~/.flintbox/backups`; what changed after the backup is missing |
| "… was made by a newer version of Flintbox" | An older Flintbox was installed over a newer one | Install the newer version again, or restore the backup marked *before an update* in *Settings › Data and backups* |
| "Settings: in config.json … Flintbox goes on without that" | A value of the wrong kind, or an entry without its `id`, after editing the file by hand | Set that part again, or correct the copy the message names and put it in the place of `config.json` while all Flintbox programs are closed |
| Settings or conversations should be as they were yesterday | | *Settings › Data and backups › Restore*; the present state is backed up first |

## Models and connections

| Symptom | Cause | Fix |
|---|---|---|
| The model writes tool calls as text instead of running them | The server's chat template has no tool support | Start llama.cpp with `--jinja`; use a model with native tool calling. Hermes/Qwen text formats are parsed as a fallback |
| "Not enough graphics memory for this conversation" | Other programs, such as CAD or games, hold the graphics memory | Save your work, close or restart the programs it names, then send the message again; or start a new conversation or choose a smaller model |
| "The model's program ended while it was working on the answer" | It crashed or was closed, for example because the memory ran out | Send the message again: Flintbox starts it anew. If it happens again, look at its log in *Settings › Models* |
| "The model got stuck repeating the same text" | A model sometimes writes the same piece again and again until it is stopped; more tokens do not help | Ask again, with the rewind button next to your request. If it happens often, try a more exact size of the model; with PolyStrata also `--tail-skip 0 --defer-rank 0` in *Settings › Models*, which leaves no experts out |
| "Context length exceeded" | The server's context is smaller than the value set in Flintbox | Set the connection's context length to the server's real value (`-c` in llama.cpp, `num_ctx` in Ollama) |
| Long pauses with many MCP servers | All tool schemas in the prompt | Keep lazy tool loading on (`deferred_tools_threshold`); disable MCP servers you do not need |
| Another computer cannot reach the shared address | Windows blocks incoming connections: the network is set to *Public*, or the firewall does not allow Flintbox | On the sharing computer set the network to *Private* (Settings › Network & internet › Properties) and allow Flintbox for private networks (Windows Security › Firewall › *Allow an app through firewall*). Both computers must be in the same network, not in a guest Wi-Fi |
| The shared address worked yesterday | The router gave the computer a new address, it sleeps, or Flintbox is closed | Look up the address in *Settings › Network sharing*; reserve it in the router |
| "Port … is used by another program" when sharing | Another program has the port, or Windows reserved it | Choose another port |
| Subagents queue up and run one by one | The server has a single slot | Expected with `-np 1`; set parallel subagents to 1, or start llama.cpp with more slots |

## Flintbox engine

| Symptom | Cause | Fix |
|---|---|---|
| A MoE model is slower than expected on an NVIDIA card | The bundled Vulkan build runs it, without the expert cache | *Settings › Models* shows the runtime. Press **Get llama.cpp** under *Memory and llama.cpp* for the CUDA build |
| A model is much slower than others of its size | The file keeps its output layer uncompressed (*MAX* files): it fills the card instead of other layers | *Show the memory plan* says so. Download a usual quantization of the same model |
| A model runs *on the CPU: the graphics card was full* | Another program holds the graphics memory, often a model started in another Flintbox program | The memory plan names the programs. Close them; the model moves to the card at one of its next requests, or press **Stop** and **Start** |
| The CPU is busy although the model uses the card | The file is bigger than the graphics memory: the rest of a MoE model's experts are computed by the CPU | Normal. A file that fits on the card entirely is several times faster |
| The first answers are slower than later ones | The expert cache fills while the model works | Normal; measure from the second answer on |
| The model gets slower with a longer context | A larger KV cache leaves less VRAM for layers or experts | Lower the model's context to what you need; *Show the memory plan* shows the difference |
| A model thinks for a long time before it answers, or should think and does not | The model's own template decides: most models that can think do so at first | Choose **Thinking: off** or **on** next to the model below the message box; the default is in *Settings › Advanced*. For other programs that use the model, or to limit the thoughts: *Settings › Models*, the model's settings, *Extra flags*. llama.cpp: `--reasoning off`, or `--reasoning-budget 1024`. PolyStrata: `--reasoning-effort none`, `low`, `medium` or `high`. Then stop and start the model. A model that cannot think does not learn it from this |
| Speed drops sharply when another program starts | The card is overfull and Windows uses shared memory | Close the program, or raise *VRAM to keep free* and restart the model |
| `unknown model architecture` in the log | This llama.cpp build is older than the model | *Settings › Models › Memory and llama.cpp*: **Get llama.cpp** |
| “… arrived damaged and was deleted” | The file differs from the checksum that Hugging Face publishes | Start the download again. Look at the disk and the connection if it happens again |

## VS Code extension

| Symptom | Cause | Fix |
|---|---|---|
| The panel cannot connect after an update of Flintbox | An extension older than 0.17 sends no access token | Update the extension to the version of the app |
| The panel stays blank after a restart of the server | Defect of extension 0.16 and older | Update the extension |

## Flintbox RAG

| Symptom | Cause | Fix |
|---|---|---|
| Badge says *keyword* | No embedding model on the knowledge base | Choose one (e.g. `bge-m3`) in the knowledge base's settings and index |
| Semantic search finds nothing after changing the model | Old index run | Run *Full re-index*. Vectors of different models are not comparable |
| *does not accept the sign-in* or *may not read* for a folder on a NAS | Windows has no password for that computer, or an old one | Open the folder in the Windows Explorer, sign in and tick *Remember my credentials*. For an old password: Windows' *Credential Manager* › *Windows Credentials*, remove the entry of the NAS first |
| *does not answer* for a NAS | It is asleep or switched off, or its name is not known in this network | Try once more after some seconds; use its IP address: `\\192.168.0.20\documents` |
| A website gives few pages | `robots.txt`, `noindex`, pages outside the start path, or content rendered by JavaScript | Start from a higher path; check the site's sitemap; JavaScript-only sites are not supported |
| Text from a web page or a wide table is not found | Knowledge bases made before version 0.24.19 may lack a part of long table rows | **Rebuild this knowledge base** once |
| A PDF or a picture gives no text | Windows has no text recognition for the language, or the scan is poor | Add the language with its text recognition in the Windows settings, then *Full re-index* |
| "… pictures not read: the model … cannot see pictures" | The GGUF model runs without its `mmproj` file, or it is a model for text only | Flintbox engine: open the model's settings in *Settings › Models*. When its `mmproj` file is in the same folder, press *Fill in* at *File for seeing pictures*, then *Save*. Otherwise download it again with *It should also see pictures* on; only the missing file is fetched. Other servers: load it with its `mmproj` file. Or choose another model |
| `Embedding: HTTP 404` | The embedding model is not available on the server | `ollama pull bge-m3`, or pick a model the server lists |

## Training (Flintbox Model Builder)

| Symptom | Cause | Fix |
|---|---|---|
| "The training text has too few different words for a vocabulary of …" | A new model from scratch learns its own words from the text, and there are not enough | Lower *Vocabulary* to the number in the message, or add more varied text in Data Prep |
| `uv was not found` | Running from source, or the `tools` folder of the installation is damaged | Reinstall Flintbox (uv ships in `tools\uv`); from source: `winget install astral-sh.uv` |
| *Training environment missing* although setup ran | The download was skipped or failed (no internet) | Press *Install training environment*; the setup log is `~/.flintbox/logs/setup-train-env.log` |
| `No module named 'triton'` while loading a model | transformers' hub kernels | Fixed since 0.8.0 (`USE_HUB_KERNELS=NO`); update Flintbox |
| CUDA out of memory | Model, batch or sequence too large | LoRA: enable 4-bit, lower `max_seq_len`; the longest examples are tried first and the batch is halved by itself ([details](model-builder.md#batch-and-memory)). Builder: keep the speed optimizer on; its out-of-memory ladder turns on checkpointing, shrinks the loss chunk and halves the micro-batch by itself |
| Training is 5–10× slower than estimated | VRAM overflowed into shared system memory (Windows sysmem fallback) | Close other GPU programs; the GPU check lists them. Lower the batch or model size |
| The GPU check lists another program | A local LLM server or game holds VRAM | Stop it before training. Flintbox unloads its own engines and Ollama models, but never stops other programs |
| WSL: *wsl --install failed* | WSL itself is not installed or not enabled | In an administrator PowerShell: `wsl --install --no-distribution`, restart Windows, then *Install Ubuntu and set up* again |
| WSL: *PyTorch … no GPU seen* | The NVIDIA driver of Windows is too old for CUDA in WSL | Update the NVIDIA driver in Windows (not inside Linux); `nvidia-smi` inside WSL must list the GPU |
| WSL: the drive of the distribution fills up | `FlintboxTrain`'s disk (`ext4.vhdx`) grows with the environment and the models | Move it: `wsl --manage FlintboxTrain --move E:\Flintbox\WSL` |
| *The base model has no chat template – using ChatML* in the log | A base (not instruct) model was trained on chat examples | Expected; the template is saved with the result. Prefer an instruct model for chat assistants |
| First Qwen 3.5 build step takes ~2 minutes | Triton compiles the Gated DeltaNet kernels | Once per environment; later runs start immediately |
| *Choose the training data* when starting a build | No Data Prep folder is chosen | Prepare the text in Flintbox Data Prep, then choose its folder in step 4 |
| Data Prep: *the model wrote no usable examples* | The model answers without JSON, or its answers are not in the source | Check the model answers (side panel); look at *Removed* and the log; a larger or instruction-tuned model writes better examples |

## GGUF export

| Symptom | Cause | Fix |
|---|---|---|
| `llama-quantize not found` | The `tools` folder of the installation is damaged | Reinstall Flintbox, or set a llama.cpp folder under Settings › Models |
| Export fails on a new architecture | The shipped converter is older than the model | Put a current converter in `~/.flintbox/tools/llama.cpp` (it takes precedence): `& "$env:LOCALAPPDATA\Programs\Flintbox\tools\git\cmd\git.exe" clone --depth 1 https://github.com/ggml-org/llama.cpp "$env:USERPROFILE\.flintbox\tools\llama.cpp"` |
| *GGUF export failed* after a finished training, with a download error in the log | Up to 1.0.2 the export downloaded the base model again | Update, then *My models* › **Retry GGUF export**: with the merged model at hand nothing is downloaded |
| A model built before 0.9.2 with output F16 has no GGUF | Fixed export defect | *My models* › **Export GGUF** |
| A tiny test model fails to convert | It has no real tokenizer | Expected for synthetic models; use a real base model |
