# Stability test: the finished program under load

The automatic tests run without a graphics card. This one takes the built `Flintbox.exe`, a real model and a real card, and treats
them badly. Run it before a release:

```
python scripts/stability/run.py --program build/dist/Flintbox --gguf MODEL.gguf --out DIR [--llama DIR] [--polystrata SETUP.json --extra "…"] [--minutes 8] [--train-env DIR]
```

Everything happens in data folders of its own below `--out`; an installed Flintbox and its data are not touched. `--only load,stop`
runs single checks. The exit code is 0 when all of them pass.

| Check | What must hold |
|---|---|
| `windows` | Four programs start with their windows, close when asked to, and leave no process behind |
| `load` | The model starts and stops again and again, answers each time, and the card gets its memory back |
| `stop` | Stop in the middle of an answer ends it at once and the card becomes idle |
| `crash` | The model server is killed while it answers: the user is told, and the next message works |
| `power` | The program is killed: nothing of it goes on, the card is free, the conversation is there afterwards |
| `long` | A message and a conversation longer than the context |
| `many` | Six conversations at once |
| `serve` | Flintbox Serve with 24 clients, some of which hang up or have a wrong key |
| `train` | Data Prep, a tiny model built from nothing on the card, its first start, and Stop during a second one |
| `soak` | Minutes of chats, stops, knowledge base updates and page requests at the same time; memory, handles and threads must not keep growing |

Flintbox Serve runs from the source here and is reachable from this computer only; everything else is the built program. The installer
is tried on GitHub for every release (`packaging/try_installer.ps1`): update of a running older version, all five programs, the bundled
tools, removal.

## After 1.0.1, not released yet

29 December 2026, the present state of `main` on the same laptop (RTX 3060, 6 GB; 64 GB of RAM). All checks passed.

| Check | Flintbox's engine, 9B model of 5.6 GB | PolyStrata, Qwen4-35B-A3B of 30.9 GB |
|---|---|---|
| `load` | 6.3 s, the card's memory given back each time | 17.9 s, the same |
| `stop` | Ended at once | Ended at once |
| `many` | Six right answers after 11 s | Six right answers after 17 s |
| `crash`, `power` | Passed | Passed |
| `soak` | 8 minutes: 173 answers, 96 stopped ones, 80 updates, 2,140 page requests, no error; 592 MB in the middle, 593 MB at the end | 3 minutes: 191 answers, 36 stopped ones, 30 updates, 780 page requests, no error; 590 MB, then 593 MB |
| `long`, `serve`, `train`, `windows` | Passed; 24 clients of Flintbox Serve done after 73 s, a tiny model built in 34 s | Not run |

Two Flintbox programs with one model, on the card, run from the source:

| What happens | 1.0.1 | Now |
|---|---|---|
| Both need the model at the same moment | Loaded twice | Loaded once, in three of three tries |
| One needs room while the other's long prompt is read | The model was stopped, the other's answer broke off | It is stopped only after the answer |
| The start of one is killed while the other waits | The other one starts it | The same |
| The context is raised from 8,192 to 12,288 (manual memory) | Not reached in this run | Counts at once |

The first line was found by this test and corrected the same day.

## Flintbox 1.0.1

28 December 2026, on the same laptop, all checks with both engines except where noted.

| Check | Flintbox's engine, 9B model of 5.6 GB | PolyStrata, Qwen4-35B-A3B of 30.9 GB |
|---|---|---|
| `load` | 6 to 8 s, the card's memory given back each time | 18 to 19 s, the same |
| `stop` | Ended at once | Ended at once |
| `many` | Six right answers after 14 s | Six right answers after 16 s |
| `crash`, `power` | Passed, see below | Passed |
| `soak` | 8 minutes: 115 answers, 96 stopped ones, 80 updates, 2,135 page requests, no error; the program used 590 MB in the middle and at the end | 3 minutes: 200 answers, 36 stopped ones, 30 updates, 780 page requests, no error; 590 MB, then 593 MB |
| `long`, `serve`, `train`, `windows` | Passed; 24 clients of Flintbox Serve done after 92 s, a tiny model built in 34 s | Not run |

`crash` found a fault in the first build: when the model filled the card, the message did not say that the model's program had ended. It
was corrected, `load`, `stop`, `crash` and `power` were repeated with the final program, and `crash` now checks the message itself. The
other checks ran before that correction, which changes nothing but this message.

### With the model on another computer

28 December 2026. A smoke test: every important way of working once, to see that it works at all. The installed Flintbox 1.0.1 on the
laptop used a model that Flintbox Serve on a second computer offered over the home network. The laptop's own card had nothing to do.

| | |
|---|---|
| Second computer | RTX 3500 Ada laptop graphics card (12 GB), 64 GB of RAM |
| Model there | Qwen4-35B-A3B, UD-Q4_K_M, run by PolyStrata, context 131,072 |
| First computer | RTX 3060 laptop, Windows 11, Flintbox 1.0.1 updated from 1.0.0 with its settings kept |

| Way of working | Result | Time |
|---|---|---|
| Short question | Right | 0.6 s |
| Question in Hungarian, in the same conversation | Right | 7.4 s |
| Agent: run the tests of a small program, find two mistakes, correct them, run the tests again | Tests pass, 5 tool calls | 10.1 s |
| One detail hidden in a document of 7,400 tokens | Found | 4.1 s |
| Another question about the document | Right | 1.9 s |
| Question to a knowledge base | Right | 4.6 s |
| Stop in the middle of an answer, then a new question | Stopped at once, right | 2.8 s |
| Four conversations at once | All right | 7 s |

No error in the program's log. The speed is under [Speed test](speed-test.md#a-model-on-another-computer).

## Flintbox 1.0.0 with PolyStrata

28 December 2026, on the same laptop: PolyStrata 0.2.20-poly.18 with Qwen4-35B-A3B, UD-Q3_K_XL (30.9 GB, context 32,768), shortly before the
release.

| Check | Result |
|---|---|
| `load` | Loaded in 16 to 22 s; the card went from 1.0 to 4.4 GB and back each time |
| `stop` | The answer ended at once; the next one came after 2 to 3 s |
| `many` | Six conversations, all right after 14 to 17 s |
| `crash` | A readable message, and the conversation went on after about 33 s, which is the engine's new start |
| `power` | No process left, the card free, the conversation still there |
| `soak` | 2 minutes: 129 answers, 24 stopped ones, 20 updates of a knowledge base, no error; the card up to 5.3 GB and 79 °C |

The first run found that an error of PolyStrata reached the user as raw text. That was corrected before the release. `serve`, `long` and
`train` were not run with PolyStrata.

The installer of 1.0.0 updated a running 0.24.19 on a clean Windows at GitHub; the conversation and the settings were still there, and
all five programs started.

## Flintbox 0.24.19

28 December 2026, RTX 3060 Laptop (6 GB), 64 GB of RAM, Windows 11, llama.cpp b13726 (CUDA), a 9B model of 5.6 GB. All checks passed.
A 30B model of 13.8 GB, which does not fit on the card, passed `load`, `stop`, `crash` and `many`.

- Mixed work for 8 minutes: 95 answers, 96 stopped ones, 80 updates of a knowledge base and 2,135 page requests without an error. The
  program used 590 MB in the middle and 591 MB at the end; the slowest page took 0.2 s.
- 24 clients of Flintbox Serve were done after 133 s; everyone who stayed got the right answer.
- The tiny model was built in 34 s with the card at up to 92 %.
