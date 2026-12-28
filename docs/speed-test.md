# Speed test: models and engines on an RTX 3060 laptop

What do models feel like in daily use that are far bigger than the graphics card? On 27 December 2026 five files, and two engines, went
through the same work in **Flintbox** and **Flintbox RAG**, in the real programs: chats, a long document, a small programming job, and questions
to a knowledge base.

![Writing speed, reading speed and time to a finished answer from documents](images/speed-test.svg)

**The computer:** a laptop with an RTX 3060 (6 GB, about 5 GB free), an i7-11800H, 64 GB of RAM and Windows 11. The Flintbox engine used llama.cpp
b13726 (CUDA build), [PolyStrata](https://github.com/simplexai-labs/PolyStrata) was version 0.2.20-poly.18. None of the files fits on this card: the experts stay in
RAM and the most used ones on the card ([how](engine.md#memory)). A card with more memory is faster; a file that fits on it entirely, much faster.

## Results

| Model | File | Engine | Writes | Reads | Answers from documents: right | Median time | RAM in use, whole computer |
|---|---|---|---|---|---|---|---|
| **Qwen4-35B-A3B, UD-Q3_K_XL** | 30.9 GB | **PolyStrata** | **61** tokens/s | **1,020** tokens/s | **20 of 20** | **19 s** | 35 GB |
| Qwen4-35B-A3B, UD-Q3_K_XL | 30.9 GB | Flintbox | 31 tokens/s | 401 tokens/s ¹ | **20 of 20** | 33 s | 38 GB |
| Nemotron Cascade 3 30B, LayerFit-Q2_0 | 9.7 GB | Flintbox | 61 tokens/s | 501 tokens/s | 13 of 20 | 17 s | 30 GB |
| Nemotron Cascade 3 30B, LayerFit-Q2_0_M | 13.8 GB | Flintbox | 48 tokens/s | 335 tokens/s | 18 of 20 | 34 s | 34 GB |
| Neutrino-2, Q5_0 | 18.6 GB | Flintbox | 17 tokens/s | 128 tokens/s | **20 of 20** | 32 s | 37 GB |
| Nemotron Cascade 3 30B, Q4_K_M | 24.5 GB | Flintbox | 27 tokens/s | 181 tokens/s | 17 of 20 | 72 s | 50 GB |

¹ This one varied: 225 tokens/s in five more runs later that night. We did not find out why; PolyStrata stayed the same.

*Writes* is the median over all answers. *Reads* is how fast a prompt of more than 1,000 tokens goes in: it decides how long you wait for the first
word. The graphics card was busy 66 to 84 % of the time and the processor 35 to 65 %: with the experts in RAM both work.

Qwen 4 was an *abliterated* version of the model (its refusals are removed), with 32k of context everywhere.

### Flintbox

Seconds until the answer was finished, two runs each. In brackets: until the first word, which is usually a thought.

| Task | Qwen 4, PolyStrata | Qwen 4, Flintbox engine | LayerFit-Q2_0 | LayerFit-Q2_0_M | Neutrino-2 | Q4_K_M |
|---|---|---|---|---|---|---|
| First question of a conversation (about 4,000 tokens of instructions and tools) | 5, 6 (5) | 8, 11 (9) | 9, 8 (7) | 12, 14 (12) | 31, 34 (31) | 25, 25 (22) |
| Write a Python function | 3, 2 (1) | 5, 6 (1) | 5, 15 (1) | 8, 6 (2) | 15, 38 (5) | 17, 30 (4) |
| Summarize a document of 18,000 characters | 13, 12 (4) | 26, 34 (10) | 18, 15 (8) | 29, 28 (12) | 62, 70 (31) | 90, 60 (22) |
| Another question about it, a minute later | 3, 2 (1) | 3, 3 (1) | 2, 3 (1) | 6, 4 (1) | 5, 4 (1) | 12, 12 (1) |
| Find and fix two mistakes in a program, with its tests | 20, 14 (2) | 24, 22 (2) | 35, 38 (8) | 51, 70 (12) | 42, 49 (7) | 119, 84 (23) |
| **Right, of 10** | 10 | 10 | 9 | 10 | 10 | 10 |
| Explain something in Hungarian | **good**, 6 and 22 s | **good**, 7 and 9 s | not usable | not usable | **good**, 33 and 35 s | not usable |

### Flintbox RAG

Ten questions to a knowledge base of 16 invented documents, most of them Hungarian; two of the answers are not in the documents. Search with bge-m3 (Ollama)
and reranking. One run with 16k and one with 32k of context; Qwen 4 two runs with 32k.

| | Qwen 4, PolyStrata | Qwen 4, Flintbox engine | LayerFit-Q2_0 | LayerFit-Q2_0_M | Neutrino-2 | Q4_K_M |
|---|---|---|---|---|---|---|
| Right, of 20 | **20** | **20** | 13 | 18 | **20** | 17 |
| Took longer than a minute | **0** | 6 | 3 | 6 | 4 | 11 |
| Longest | **47 s** | 94 s | 237 s | 360 s | 192 s | stopped at 900 s, three times |

The long ones are questions where the model kept searching with new words, mostly because the documents do not have the answer.

## A model on another computer

28 December 2026, a different measurement from the table above, so the figures are not directly comparable: single requests from a laptop to
[Flintbox Serve](serve.md) on a second computer in the home network, each three times with a new text, nothing taken from the cache. The
second computer has an RTX 3500 Ada laptop graphics card (12 GB) and 64 GB of RAM, and ran Qwen4-35B-A3B, UD-Q4_K_M, with PolyStrata (context
131,072).

| Request | Writes | Reads | First word after |
|---|---|---|---|
| A story, 800 tokens | 76 to 80 tokens/s | – | 0.6 to 0.7 s |
| Python code, 800 tokens | 87 to 99 tokens/s | – | 0.7 to 0.8 s |
| Summary of a text of 7,900 tokens | – | 2,020 to 2,080 tokens/s | 4.1 to 4.2 s |
| Summary of a text of 9,200 tokens | – | 2,050 to 2,100 tokens/s | 4.7 to 4.8 s |

The speeds are the model server's own figures; the time to the first word was measured at the laptop. The laptop received the long answers at
the speed at which they were written, so the network did not slow them down. The processor and the version of PolyStrata on the second
computer were not recorded. What worked in this setup is in the [stability test](stability-test.md#with-the-model-on-another-computer).

## What to choose

- **On a computer with 64 GB of RAM: Qwen 4 with PolyStrata.** No wrong answer, good Hungarian, and as fast as a file a third of its size. It needs an NVIDIA
  card and its own [setup](engine.md#using-polystrata-from-flintbox) in Flintbox. Its fast settings leave out the least important experts, a small approximation; we saw no
  worse answers.
- **Without PolyStrata, Qwen 4 in Flintbox's own engine** gives the same answers at half the speed.
- **With less RAM, LayerFit-Q2_0_M** for English and code. On a card with 12 GB, LayerFit-Q2_0 fits entirely and is the fastest choice. The Nemotron files
  are not usable for writing Hungarian.
- **Neutrino-2** made no mistakes either and writes good Hungarian, but slowly. Read its license before using it at work.
- **Q4_K_M is not worth its size here.** It was slower than the smaller Nemotron files and not better in these tasks.

## What the test found in Flintbox

The first runs were much slower than they should have been. Four causes, all fixed in Flintbox 0.24.5:

| Cause | Before | After |
|---|---|---|
| The instructions to the model held the time to the minute, so with every new minute it read the whole conversation again | 17.8 s until the first word of a follow-up question | 0.6 s |
| With a small context, a long search was summarized at every step, and a thinking model's summary could be empty: the question got lost | 12 of 20 right, 97 s on average, up to 603 s | 16 of 20 right, 40 s on average, up to 203 s |
| Neutrino-2 runs some of its layers three times, and the memory plan counted them once | 14 tokens/s reading | 54 tokens/s |
| The work memory of llama.cpp was estimated too low for big files (0.3 instead of 1.1 GB for Q4_K_M). Flintbox now asks llama.cpp itself | 54 tokens/s reading (Neutrino-2) | 124 tokens/s |

The first two rows were measured with LayerFit-Q2_0 (the second in Flintbox RAG, before and after both fixes), the last two in Flintbox with Neutrino-2. The first two slowed down every
local model.

## How far to trust it

- One computer and few runs. A thinking model thinks for a different length every time, so single times vary by a factor of two; the speeds in
  tokens per second vary by about 10 %.
- A program checked the answers for a fact or ran the code, which says "useful", not "well written". The Hungarian texts were read by hand, because the check
  accepted one that made no sense.
- The LayerFit-Q2_0 runs were made before the last two fixes. They do not change its memory plan.
- An older measurement of Qwen 4 in [Flintbox engine](engine.md#measured-speeds) shows 37 to 42 tokens/s: more of the card was free then, and the model's drafting layer still fitted.

## Run it yourself

```bash
python scripts/speedtest/run.py --llama <folder of llama-server> --out <folder> model.gguf
```

It uses its own data folder, not your conversations. Add `--embed http://127.0.0.1:11434/v1` for search by meaning, `--rerank <file>` for reranking and `--ctx
32768` for another context, `--polystrata <strata-….json>` for a model set up with PolyStrata; `--report <folder>` prints saved results again. It lets the model run Python in its test folder, so use models you trust.
