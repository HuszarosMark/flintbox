# Local API and use without a window

Every Flintbox program is a web server on `127.0.0.1` that its own window talks to. Your scripts can use the same API:
start a conversation, let the agent work, search a knowledge base, follow a training. This page describes the part of the
API that is meant to stay; other routes exist for the windows and may change between versions.

The API is for programs on **this computer**. It never listens on the network; to offer models to other computers use
[Flintbox Serve](serve.md).

## Starting a program without a window

| Command | What runs |
|---|---|
| `python -m flintbox --app core --port 7860 --no-browser` | Flintbox (the agent) from the source folder; `--app rag`, `dataprep`, `modelbuilder` or `serve` for the others |
| `"Flintbox.exe" --headless --port 7895` | The agent from the installed program, as the VS Code extension starts it; `--parent-pid P` ends it when process P ends |

All programs share the data folder `~/.flintbox` (`FLINTBOX_HOME` chooses another; see [Architecture](architecture.md)).
A program started this way uses the same conversations, settings and knowledge bases as the windows.

## The access token

Every request needs the token from `~/.flintbox/.api-token`, a file only your Windows account can read. Send it as
`Authorization: Bearer <token>` (or the header `X-Flintbox-Token`). Requests without it get `401`. A request with an
`Origin` header from a web page is refused (`403`), so websites you visit cannot use the API.

`FLINTBOX_API_TOKEN` in the environment of the program sets the token for that run instead; Flintbox removes it from the
environment at once, so commands the agent runs do not inherit it.

```python
from pathlib import Path
import httpx

token = (Path.home() / ".flintbox" / ".api-token").read_text().strip()
api = httpx.Client(base_url="http://127.0.0.1:7860", headers={"Authorization": f"Bearer {token}"}, trust_env=False)
print(api.get("/api/app").json())          # which program, which version
```

## Conversations

| Request | Body | Answer |
|---|---|---|
| `POST /api/sessions` | `workspace` (folder), `permission_mode` (`plan`, `ask`, `auto_edit`, `yolo`), `incognito` | the new conversation; its `id` |
| `GET /api/sessions` | `limit` (in the address, default 200) | the newest conversations and every pinned one |
| `GET /api/sessions/{id}` | | the conversation with `messages` and `changed_files` |
| `PATCH /api/sessions/{id}` | `title`, `workspace`, `meta` (e.g. `{"permission_mode": "ask"}` or `{"thinking": "off"}`; in Flintbox RAG also `{"guard_level": "strict"}` or `"off"`) | the conversation |
| `POST /api/sessions/{id}/rewind` | `turn`, `conversation` (also remove the messages) | `restored`: the files put back; `not_restored`: files of 20 MB or more, of which no copy is kept; `in_use`: files another program has open |
| `DELETE /api/sessions/{id}` | | `{"ok": true}` |

A turn runs over a WebSocket, `ws://127.0.0.1:<port>/ws/{id}`, with the same `Authorization` header (or `?token=`).

You send:

| Message | Meaning |
|---|---|
| `{"type": "send", "content": "…"}` | Ask; `images` (data: URLs) for models that read pictures |
| `{"type": "approval", "id": "…", "decision": "allow"}` | Answer an approval: `allow`, `always` or `deny`; `text` tells the agent why |
| `{"type": "clarify", "id": "…", "decision": "answer", "text": "…"}` | Answer a question the agent asked (`clarify` event: `question`, `options`) |
| `{"type": "stop"}` | Stop the turn |

You receive, among others: `turn_start`, `assistant_start`, `text` and `thinking` (the answer and the reasoning as they
are written, in `delta`), `assistant_end`, `tool_call`, `tool_result`,
`approval` (the agent waits for you: `tool`, `args`, `reason`, `guard`), `clarify`, `files_changed`, `usage`, `error` and
`turn_end`. `turn` gives the number of the request, with which it can be undone later. On connecting, the server says whether the agent works:
`replay` holds the events of the running turn so far, `idle` means that nothing runs. Approvals follow the conversation's permission mode and the [guard](security.md#prompt-injection-guard),
exactly as in the window: a script gets no more rights than a person at the keyboard.

```python
import asyncio, json, websockets

async def ask(sid, text):
    async with websockets.connect(f"ws://127.0.0.1:7860/ws/{sid}",
                                  additional_headers={"Authorization": f"Bearer {token}"}) as ws:
        await ws.send(json.dumps({"type": "send", "content": text}))
        async for raw in ws:
            ev = json.loads(raw)
            if ev["type"] == "approval":          # decide here; this example refuses everything
                await ws.send(json.dumps({"type": "approval", "id": ev["id"], "decision": "deny"}))
            elif ev["type"] == "turn_end":
                return

sid = api.post("/api/sessions", json={"workspace": "C:/work/pump", "permission_mode": "ask"}).json()["id"]
asyncio.run(ask(sid, "Summarise README.md"))
print(api.get(f"/api/sessions/{sid}").json()["messages"][-1]["content"])
```

## Knowledge bases

| Request | Body | Answer |
|---|---|---|
| `GET /api/rag/collections` | | the knowledge bases |
| `POST /api/rag/collections` | `name`, `sources` (folders, files, web addresses), `embed_provider`, `embed_model` | the new knowledge base; indexing starts |
| `POST /api/rag/folder` | `path` as typed, such as `smb://nas/docs` | `path` to use as a source, when the folder can be read; else an error with the reason |
| `PATCH /api/rag/collections/{id}` | `pictures` (`""`, `"text"`, `"describe"`), `vision_provider`, `vision_model`, `vision_lang`, `description`, `embed_provider`, `embed_model`, `watch` | the knowledge base; index it afterwards |
| `GET /api/rag/collections/{id}` | | the knowledge base with its `docs` |
| `POST /api/rag/collections/{id}/index` | `full` | the indexing task |
| `POST /api/rag/search` | `query`, `collections` (ids), `k` | excerpts: `text`, `title`, `path`, `part`, `score` |
| `POST /api/rag/ask` | `query`, `collections`, `k` | `answer` of the active model and the `hits` it used |
| `GET /api/rag/graph/{id}` | | the [knowledge graph](rag.md#knowledge-graph) |

## Trainings and data

| Request | Body | Answer |
|---|---|---|
| `POST /api/adapt/start` | settings as in *Model Builder › Adapt a model* (`method`, `base_model`, `data_dir` or `dataset`, …) | the job's `id`; wrong settings give `400` with the reason |
| `GET /api/train/jobs` | `kind` (optional: `train`, `build`, `dataprep` ..., several with commas) | the newest 50 jobs with `status` (`running`, `done`, `failed`, `stopped`, `interrupted`) |
| `GET /api/train/jobs/{id}` | | a job with its `metrics` and the end of its `log` |
| `POST /api/train/jobs/{id}/stop` | | stops it |
| `POST /api/train/jobs/{id}/resume` | | continues a stopped run |
| `GET /api/machines` | | the [rented machines](rented-machines.md) |
| `POST /api/machines/{id}/{action}` | | `check` connects and says what the machine has; `halt` stops it; `wipe` deletes Flintbox's files there |
| `GET /api/data` | | the data files and their [backups](architecture.md#database-changes-backups-and-recovery) |
| `POST /api/data/backup` | | copies of the data files now |
| `POST /api/data/restore` | `file` (a backup's name) | puts it back; the present state is backed up first |

## Errors

Errors come as `{"detail": "…"}` in plain words with the HTTP status: `400` wrong input, `401` no token, `403` not
allowed (a web page, or the organization's policy), `404` not found, `409` a data file cannot be used (damaged, or made by a
newer Flintbox), `502` the model server did not answer.

`tests/test_api_docs.py` checks that every route on this page exists.
