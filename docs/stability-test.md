# Stability test: the finished program under load

The automatic tests run without a graphics card. This one takes the built `Flintbox.exe`, a real model and a real card, and treats
them badly. Run it before a release:

```
python scripts/stability/run.py --program build/dist/Flintbox --gguf MODEL.gguf --out DIR [--llama DIR] [--minutes 8] [--train-env DIR]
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

## Flintbox 0.24.19

28 December 2026, RTX 3060 Laptop (6 GB), 64 GB of RAM, Windows 11, llama.cpp b13726 (CUDA), a 9B model of 5.6 GB. All checks passed.
A 30B model of 13.8 GB, which does not fit on the card, passed `load`, `stop`, `crash` and `many`.

- Mixed work for 8 minutes: 95 answers, 96 stopped ones, 80 updates of a knowledge base and 2,135 page requests without an error. The
  program used 590 MB in the middle and 591 MB at the end; the slowest page took 0.2 s.
- 24 clients of Flintbox Serve were done after 133 s, each with the right answer.
- The tiny model was built in 34 s with the card at up to 92 %.
