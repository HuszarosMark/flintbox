# Troubleshooting

Every program writes its log to `~/.flintbox/logs/`. Every job keeps its full log in `~/.flintbox/train/jobs/<id>/log.txt`,
which is also shown in the job view. Start there.

## Installation and start-up

| Symptom | Cause | Fix |
|---|---|---|
| The installer says a Flintbox program is running | Files in use cannot be replaced | Close all Flintbox programs, then run the installer again |
| The window stays blank | WebView2 Runtime missing or broken | Install the *Microsoft Edge WebView2 Runtime* (Evergreen) |
| A second window does not open | Each program allows one instance | The running window is restored and brought to the front instead |
| Port already in use | Another program holds 7860/7870/7880/7900 | Flintbox picks a free port automatically; set `FLINTBOX_PORT` to choose one |

## Models and connections

| Symptom | Cause | Fix |
|---|---|---|
| The model writes tool calls as text instead of running them | The server's chat template has no tool support | Start llama.cpp with `--jinja`; use a model with native tool calling. Hermes/Qwen text formats are parsed as a fallback |
| "Context length exceeded" | The server's context is smaller than the value set in Flintbox | Set the connection's context length to the server's real value (`-c` in llama.cpp, `num_ctx` in Ollama) |
| Long pauses with many MCP servers | All tool schemas in the prompt | Keep lazy tool loading on (`deferred_tools_threshold`); disable MCP servers you do not need |
| Subagents queue up and run one by one | The server has a single slot | Expected with `-np 1`; set parallel subagents to 1, or start llama.cpp with more slots |

## Flintbox RAG

| Symptom | Cause | Fix |
|---|---|---|
| Badge says *keyword* | No embedding model on the knowledge base | Choose one (e.g. `bge-m3`) in the knowledge base's settings and index |
| Semantic search finds nothing after changing the model | Old index run | Run *Full re-index*. Vectors of different models are not comparable |
| A website gives few pages | `robots.txt`, `noindex`, pages outside the start path, or content rendered by JavaScript | Start from a higher path; check the site's sitemap; JavaScript-only sites are not supported |
| A PDF gives no text | Scanned PDF without a text layer | Run OCR first (e.g. OCRmyPDF), then index the result |
| `Embedding: HTTP 404` | The embedding model is not available on the server | `ollama pull bge-m3`, or pick a model the server lists |

## Training (Flintbox Model Builder)

| Symptom | Cause | Fix |
|---|---|---|
| `uv was not found` | Running from source, or the `tools` folder of the installation is damaged | Reinstall Flintbox (uv ships in `tools\uv`); from source: `winget install astral-sh.uv` |
| *Training environment missing* although setup ran | The download was skipped or failed (no internet) | Press *Install training environment*; the setup log is `~/.flintbox/logs/setup-train-env.log` |
| `No module named 'triton'` while loading a model | transformers' hub kernels | Fixed since 0.8.0 (`USE_HUB_KERNELS=NO`); update Flintbox |
| CUDA out of memory | Model, batch or sequence too large | LoRA: enable 4-bit, lower `max_seq_len`. Builder: keep the speed optimizer on; its out-of-memory ladder turns on checkpointing, shrinks the loss chunk and halves the micro-batch by itself |
| Training is 5–10× slower than estimated | VRAM overflowed into shared system memory (Windows sysmem fallback) | Close other GPU programs; the GPU check lists them. Lower the batch or model size |
| The GPU check lists another program | A local LLM server or game holds VRAM | Stop it before training. Flintbox unloads its own engines and Ollama models, but never stops other programs |
| WSL: *no WSL distribution is installed* | WSL 2 has no Linux distribution | In an administrator PowerShell: `wsl --install -d Ubuntu-24.04`, restart Windows, open Ubuntu once to create the user, then *Set up in WSL* |
| WSL: *PyTorch … no GPU seen* | The NVIDIA driver of Windows is too old for CUDA in WSL | Update the NVIDIA driver in Windows (not inside Linux); `nvidia-smi` inside WSL must list the GPU |
| WSL: drive C: fills up | The distribution's disk (`ext4.vhdx`) lives on C: and grows with the environment and the models | Move it: `wsl --export Ubuntu D:\wsl\ubuntu.tar`, `wsl --unregister Ubuntu`, `wsl --import Ubuntu D:\wsl\Ubuntu D:\wsl\ubuntu.tar` |
| *The base model has no chat template – using ChatML* in the log | A base (not instruct) model was trained on chat examples | Expected; the template is saved with the result. Prefer an instruct model for chat assistants |
| First Qwen 3.5 build step takes ~2 minutes | Triton compiles the Gated DeltaNet kernels | Once per environment; later runs start immediately |
| *Choose the training data* when starting a build | No Data Prep folder is chosen | Prepare the text in Flintbox Data Prep, then choose its folder in step 4 |
| Data Prep: *the model wrote no usable examples* | The model answers without JSON, or its answers are not in the source | Check the model answers (side panel); look at *Removed* and the log; a larger or instruction-tuned model writes better examples |

## GGUF export

| Symptom | Cause | Fix |
|---|---|---|
| `llama-quantize not found` | The `tools` folder of the installation is damaged | Reinstall Flintbox, or set a llama.cpp folder under Settings › Engine |
| Export fails on a new architecture | The shipped converter is older than the model | Put a current converter in `~/.flintbox/tools/llama.cpp` (it takes precedence): `& "$env:LOCALAPPDATA\Programs\Flintbox\tools\git\cmd\git.exe" clone --depth 1 https://github.com/ggml-org/llama.cpp "$env:USERPROFILE\.flintbox\tools\llama.cpp"` |
| A model built before 0.9.2 with output F16 has no GGUF | Fixed export defect | *My models* › **Export GGUF** |
| A tiny test model fails to convert | It has no real tokenizer | Expected for synthetic models; use a real base model |
