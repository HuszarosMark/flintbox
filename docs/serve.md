# Flintbox Serve

Flintbox Serve turns a computer into a model server for others. It is the *Network sharing* of Flintbox as a program of
its own, with what a server for many people needs. A dedicated server needs only this program: choose the setup type
*Model server only*.

- [Setting up a server](#setting-up-a-server)
- [Connecting the other computers](#connecting-the-other-computers)
- [Access keys](#access-keys)
- [Models offered](#models-offered)
- [The waiting line](#the-waiting-line)
- [Encryption (HTTPS)](#encryption-https)
- [Running without anybody at the computer](#running-without-anybody-at-the-computer)
- [Usage and monitoring](#usage-and-monitoring)
- [API](#api)
- [Limits](#limits)

## Setting up a server

1. **Models:** download one (*Models*), or connect a program that runs here already, such as Ollama (*Settings*).
2. **Server › Start serving.** The page shows the address, for example `http://192.168.1.40:7850/v1`.
3. **Access keys › New key** for each person, computer or department.
4. **Network and security:** switch on *Start the server when I sign in to Windows*, limit the allowed networks, and
   switch on encryption.

The server is a process of its own in the background. It keeps running when the window is closed; *Quit the server* on
the *Server* page ends it. The window shows what is being answered at the moment, and by whom,
and every model on this computer: what runs it (PolyStrata, llama.cpp or another program) and whether it is offered.

**Coming from Network sharing.** Port, shared key and shared connections are the same settings, so computers that are
connected already keep working. While Flintbox Serve runs, the Flintbox window on the same computer hands the sharing
over to it, and takes it back afterwards.

## Connecting the other computers

In Flintbox, Flintbox RAG or Data Prep: *New model connection › Flintbox on another computer*, then the address and the key.
Every other program that can use an OpenAI-compatible server works too, with the same two values.

If a computer cannot connect, Windows Firewall on the server is the usual reason. *Network and security › Open the port in
Windows Firewall* has the command for an administrator.

## Access keys

| Setting | Effect |
|---|---|
| Valid until | The key stops working at the end of that day |
| Models | Every model, or only the chosen ones; the others are not listed for this key either |
| Requests per minute, tokens per day | Above the limit the server answers 429 and says when to try again. Tokens read and written both count; the day starts at midnight |
| Priority | Who goes first when requests wait |
| Figures | The key may read `/metrics` |

A key is shown once. The server stores only its SHA-256 hash and its last four characters. *Replace the key* gives the same
person a new one, with the same limits. The **shared key** of Network sharing works until you switch it off.

A request that is running when the daily limit is reached is finished, so a key can go over its limit by that one answer.
Requests that still wait get 429. When a client leaves a streamed answer early, the part it got is counted.

## Models offered

- **Names of your own.** `company-chat` stands for a model that you choose. When you change the model, nobody has to change
  anything on their computer. The second model **takes over** when the first is not running, cannot be started or answers
  with an error (HTTP 5xx) before the answer has begun. *Offer only these names* hides all others.
- **Stays loaded.** The model is loaded when the server starts, is not stopped when idle or to make room for another, and is
  started again when it ends. The others load on the first request.
- **Requests at once.** How many requests an engine model answers at the same time (`-np`, with `--kv-unified`). They share
  the context: with 16,384 tokens of context, four conversations have 16,384 together. More at once is slower for each and
  faster for all together. PolyStrata answers one at a time.

## The waiting line

When a model is busy, further requests wait. Next is the highest priority, then whoever has the fewest requests running,
then whose last turn is the longest ago, then who came first. So one person with many requests cannot block the others, also
where a model answers one at a time. Users of the shared key are told apart by their address. A client that gives up leaves the line, and the model stops working on its answer.

At most 50 requests wait per model (then 429), for 300 seconds (then 503). Both can be changed, and also how many requests at once
go to models of other programs (4).

## Encryption (HTTPS)

Off at first, as in Network sharing: keys and conversations then cross the network as readable text.

- **A certificate made on this computer.** Flintbox on the other computer shows its fingerprint and asks whether to trust
  it. Compare it with the one on the server. The connection then accepts exactly this certificate. For other programs, download
  the certificate and install it as a trusted root there.
- **Your company's certificate:** a PEM file with the chain, and its private key without a password. The clients accept it
  when Windows trusts the authority that issued it. A renewed file is taken after *Save*, or when the server is started again.

When the certificate cannot be used, the server stays off. It never falls back to an unencrypted connection.

## Running without anybody at the computer

*Start the server when I sign in* covers a computer that signs in by itself or where somebody works. For a server in a
cabinet, *Network and security › Start with the computer* has a command for PowerShell as administrator. It makes a scheduled
task that runs `Flintbox Serve.exe --server` under your Windows account at the start of the computer, without a time
limit. The account matters: keys in the configuration are encrypted for it.

| Command | Effect |
|---|---|
| `Flintbox Serve.exe` | The window; starts the server when it does not run |
| `Flintbox Serve.exe --server` | The server only. A second one ends at once |
| `Flintbox Serve.exe --stop` | Stops the server. Exit code 10: stopped, 0: it did not run, 1: failed |

The installer stops the server for an update and starts it again.

*Pause* on the *Server* page refuses new requests (503) and lets the running ones finish.

## Usage and monitoring

*Usage* shows requests, failed ones, cancelled ones (the other computer closed the connection before the answer was complete), tokens, waiting time, time to the first token and speed per key and model. The server stores
numbers only (`~/.flintbox/serve/usage.db`), never questions or answers. Each row has the time, key, address, model, status
and token counts, which can be personal data in a company: *Keep the figures for* deletes older ones (90 days). *Export
CSV* gives the rows for a spreadsheet.

- `GET /health`: 200 while the server takes requests, else 503. No key needed.
- `GET /metrics`: Prometheus format, needs a key that may read the figures. Requests, errors and tokens per model and key,
  requests running and waiting, graphics memory, RAM and processor load.

## API

`GET /v1/models`, `POST /v1/chat/completions`, `/v1/completions` and `/v1/embeddings`, streaming included. The key goes into
`Authorization: Bearer …` or `X-Api-Key`.

| Status | Meaning |
|---|---|
| 401 | Wrong, expired or switched-off key |
| 403 | The network, or the model for this key, is not allowed |
| 404 | No such model, or its program is not running |
| 429 | A limit of the key, or the waiting line is full (`Retry-After` says when to try again) |
| 502, 503 | The model does not answer, cannot be started, was busy too long, or the server is paused |

## Limits

- Access is by keys. There is no sign-in with Windows, Entra ID or LDAP accounts.
- One computer. The models of several servers can be combined by connecting them in one Flintbox Serve and ticking those
  connections under *Models offered*.
- Every address reachable from the internet needs more than this program: put a VPN or your company's gateway in front.

What protects the server is described in [Security](security.md#network-sharing).
