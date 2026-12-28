# Architecture at a glance

<p class="lead">What happens to a request on its way to the model and back. Several people share one graphics card, so the order, the limits and the keys matter as much as the model.</p>

[[arch:serve]]

Follow the arrows. The shape and the colour of a box say what it is; a dashed arrow is a way that is only taken sometimes.

## The techniques, and where to read more

| Technique | What it does for you | Chapter |
|---|---|---|
| **OpenAI-compatible API** | Every program that speaks this protocol can use your server | *Connecting the other computers* |
| **Certificate pinning** | Flintbox on the other computers accepts exactly the certificate you confirmed | *Network and security* |
| **Hashed keys with limits** | The server stores only a fingerprint of a key; each key has its own models, limits and end date | *Access keys* |
| **Fair queue** | Priority first, then whoever has the fewest requests running, so one user cannot block the rest | *The waiting line* |
| **Parallel slots with a shared KV cache** | The engine answers several requests at once within the same memory | *Models offered* |
| **Fallback models** | A name of your own can stand for two models; the second takes over when the first fails | *Models offered* |
| **Prometheus metrics** | Figures for your own monitoring, never the texts | *Usage and monitoring* |

# About this manual

<p class="lead">Flintbox Serve turns a computer into a model server: one strong machine runs the language models, and the
other computers on your network use them. You decide who may use which model and how much, and you see what is going
on.</p>

This manual is for the person who sets up and looks after the server. The people who use the models need only two things
from you, an address and a key; the chapter *Connecting the other computers* is all they have to read.

Flintbox Serve is one of the five Flintbox programs. On a computer that only serves, it is the only one you need. The
others are described in their own manuals: *Flintbox*, *Flintbox RAG*, *Flintbox Data Prep* and *Flintbox Model Builder*.

!!! note "About the examples"
    The screenshots show an example server called **MODEL-SERVER** in a small company, with made-up keys, addresses and
    figures. Your models, speeds and numbers will differ.

**Conventions.** Buttons and fields are written in **bold** or *italics* as they appear on screen. Text you type is
shown `like this`.

# Getting started

## What you need

- A Windows 10 or 11 computer with the models' memory: a graphics card is strongly recommended. The *Models* page suggests what
  fits.
- Flintbox Serve. In the installer, choose the setup type **Model server only**, or *Everything*.
- A network connection between the server and the other computers. A cable is better than Wi-Fi, but the texts are small.
- For the best result a **fixed address**: reserve one for the server in your router, or ask your network administrator.

## The server in five steps

1. **Get a model.** Open **Models** and use quick download, which picks a size that fits this computer. If Ollama, LM Studio or
   another model program runs here already, connect it under *Settings › Models* instead.
2. **Start.** On the **Server** page press **Start serving**. If Windows asks, allow Flintbox on *private* networks. The page now
   shows the address.
3. **Make a key** for each person, computer or department under **Access keys**.
4. **Protect it.** Under **Network and security**, enter the networks that may connect, and switch on encryption.
5. **Let it start by itself.** On the same page, switch on *Start the server when I sign in to Windows*.

## The window and the server

The server runs in the background, apart from the window. **Closing the window does not stop it.** Open Flintbox Serve again
to look at it, and use **Quit the server** at the bottom of the *Server* page to end it.

[[fig:sv-server|The *Server* page: the address for the other computers, today's figures, the requests of this moment, and the
models on this computer.]]

| Page | What you do there |
|---|---|
| **Server** | Start, pause and stop; see who is being answered now |
| **Models offered** | Choose what the others see, give models names of your own, keep models loaded |
| **Access keys** | Make, limit and take away keys |
| **Usage** | Requests, tokens and speed per key and model |
| **Network and security** | Port, allowed networks, encryption, waiting line, start with Windows, monitoring |
| **Models** | Find and download models |

**Models on this computer** lists the models Flintbox runs itself, with PolyStrata or llama.cpp, and the other model programs that
are connected, such as Ollama or a PolyStrata you start yourself.

| State | Meaning |
|---|---|
| *loads on the first request* | Offered. It starts when somebody asks it |
| *loaded*, *running* | It is ready to answer |
| *not offered* | The others do not see it. Tick its connection under *Models offered* |
| *not running* | Another program that has to be started first. Flintbox cannot start it |

**Start serving** and **Stop serving** switch the service for the others on and off. **Pause** is for maintenance: new requests are
refused with a clear message, and the running ones are finished.

# Connecting the other computers

Give each person the **address** (from the *Server* page) and **their key**. On their computer:

1. In Flintbox, open the model picker or *Settings › Models*, then **New connection** › **Flintbox on another computer**.
2. Enter the address and the key, and press **Connect and fetch models**.
3. If a window asks **Trust this server?**, compare the fingerprint with the one on the server (see *Encryption* below) and confirm.
4. Choose the default model and press **Save connection**.

Chats, files and tools stay on their computer. Only the model's work is done on the server. Knowledge bases of Flintbox RAG can use
an embedding model of the server in the same way.

**Other programs.** Everything that can use an OpenAI-compatible server works too: enter the address as *base URL* or *API URL* and the
key as *API key*.

!!! tip "If a computer cannot connect"
    1. Does the *Server* page say *Serving*?
    2. Is the computer in one of the allowed networks?
    3. Does Windows Firewall let it through? *Network and security › Open the port in Windows Firewall* has a command that an
       administrator runs once on the server.
    4. Does the address start with `https` when encryption is on?

# Access keys

A key says who is asking. With one key for everybody you could not tell people apart, and taking it away from one would
take it away from all.

[[fig:sv-keys|*Access keys*: what each key may use, how much it used today, and until when it is valid.]]

## Making a key

Press **New key**, enter a name, and set limits if you want. The key is shown **once**. Copy it, or copy the address and the key together
for a message to the person.

[[fig:sv-key-new|The new key. It is not stored: the server keeps only a fingerprint of it, with which it recognises the key.|75%]]

If a key gets lost, open it with **Edit** and choose **Replace the key**: the person gets a new one with the same limits, and the
old one stops working at once.

## Limits

[[fig:sv-key-edit|A key with limits: one model, 30 requests per minute and 500,000 tokens per day.|75%]]

| Setting | When to use it |
|---|---|
| **Valid until** | For trainees, guests and projects. The key works until the end of that day. |
| **Priority when requests wait** | *high* for people who wait for an answer, *low* for automatic jobs |
| **Requests per minute** | Against programs that ask in an endless loop |
| **Tokens per day** | To share a server fairly. Tokens read and written both count. An agent reads its whole conversation with every step, so a working day with an agent can take several million tokens. |
| **May use every model** | Switch it off to choose the models. The person does not see the others. |
| **May read the server's figures** | Only for a monitoring program |

When a limit is reached, the person sees a message that says so and when they can go on. An answer that is being written is
always finished.

**Switch off** pauses a key without deleting it. After **Delete**, its past usage stays in the statistics.

## The shared key

The key from *Network sharing* in Flintbox is accepted at first, so computers that were connected before keep working. When
everybody has a key of their own, switch **Accept the shared key** off.

### Example: a small company

- *Design department*: all models, high priority.
- *Maintenance laptop*: only `company-chat`, 500,000 tokens per day, because it is shared by many people.
- *Build server*: all models, low priority. It works at night and lets people go first during the day.
- *Trainee 2026*: valid until the end of the traineeship. Nobody has to remember to remove it.

# Models offered

[[fig:sv-offered|*Models offered*: the list the others see, and the names of your own.]]

## Names of your own

People save the name of a model in their settings. If you replace the model, everybody would have to change that. Give
it a name that says what it is for instead, for example `company-chat`, and choose the model behind it. Later you
only change the model here.

The second model **takes over** when the first is not started, cannot be loaded or answers with an error. It should be a small one that
always fits. A conversation then goes on with the smaller model instead of an error.

With **Offer only these names**, the others see just your names and not the technical ones.

## Connections

The models come from the Flintbox engine and from the other model programs on this computer. Cloud services are off at first:
if you tick one, the others use it with *your* API key, at your cost. A model server on another computer can be connected and
ticked too, so that several servers appear as one.

## Models that stay loaded

[[fig:sv-offered-engine|The Flintbox engine's models: which one stays loaded, and how many requests each answers at the same time.]]

Usually an engine model is loaded with the first request, which can take a minute, and stopped when nobody has used it for a while.
A model with **Stays loaded** is ready at once, is never stopped to make room, and is started again if it ends. Choose one or two that fit into
the graphics memory together.

## Requests at once

One model can answer several requests at the same time. They share the speed and the context:

| Requests at once | Effect |
|---|---|
| 1 | Each answer is as fast as possible; the others wait |
| 2 to 4 | A good choice for a few people. Each answer is slower, all together are faster |
| more | For many short questions and a strong card |

The context is shared: with 65,536 tokens and two long conversations, each can use about half. Raise the context of the model in
*Settings › Models* if long conversations break off, as far as the memory allows. A loaded model starts again when you change the number.

PolyStrata answers one request at a time.

# The waiting line

When a model is busy, further requests wait for their turn. The order is:

1. the higher **priority**;
2. whoever has the **fewest requests running**;
3. whoever has waited the longest since their last turn;
4. who came first.

So a person who sends twenty requests cannot block somebody who sends one. If a person gives up, their place becomes free, and the
model stops working on an answer nobody reads.

Under *Network and security › Waiting line* you set how many requests may wait for a model and for how long. Above that the
others get a message that the server is busy.

# Network and security

[[fig:sv-network|*Network and security*: port, allowed networks and encryption.]]

## Allowed networks

Without an entry, every computer in a private network can reach the server, and the key decides. Enter the networks of your
company to refuse everybody else before the key is even looked at. `192.168.10.0/24` stands for all addresses from 192.168.10.1 to
192.168.10.254; a single address such as `10.20.0.15` works too.

Never make the server reachable from the internet directly. For people outside the office, use your company's VPN.

## Encryption

Without encryption, somebody who can listen in on the network can read keys and conversations. There are two ways to switch it on:

**A certificate made on this computer.** One click. The first time a computer connects, Flintbox there shows the certificate's
**fingerprint** and asks whether to trust it. Compare it with the fingerprint on this page, for example on the phone. From then on the
connection accepts only this server.

**Your company's certificate.** If your administrator issues certificates, enter the certificate file (PEM, with its chain) and
the private key (PEM, without a password). Computers that trust your company's authority connect without a question.

After switching encryption on or off, the address starts with `https` or `http`, so the others need the new one. If the certificate
cannot be used, the server stays off rather than sending anything unencrypted.

## Running without anybody at the computer

[[fig:sv-network-2|Encryption, the waiting line, and the settings for this computer.]]

- **Start the server when I sign in to Windows** is enough for a computer where somebody works.
- **Start with the computer, before anybody signs in** is for a server without a screen. Copy the command, open PowerShell as
  administrator and paste it. Windows asks for the password of your account and keeps it; Flintbox never sees it. After a power
  cut the server is back without anybody touching it.
- **Keep the computer awake while it serves** stops it from going to sleep. The screen may still turn off.

An update stops the server, installs the new version and starts it again. Tell the others, or use **Pause** before.

# Usage and monitoring

[[fig:sv-usage|*Usage* for the last seven days: tokens per day, and requests, waiting time and speed per key and model.]]

| Column | Meaning |
|---|---|
| **Tokens read / Written** | What the model had to read (the whole conversation, every time) and what it answered |
| **Waited** | The average time in the waiting line. If it grows, allow more requests at once, or think about a second server |
| **First token** | The time until the answer began, waiting included |
| **Tokens/s** | How fast the model wrote each answer |
| **Failed** | Requests that ended with an error |
| **Cancelled** | Requests whose computer closed the connection before the answer was complete, for example because somebody pressed Stop. The server did nothing wrong |

**What is stored:** time, key, address, model and numbers. Questions and answers are never stored. In a company these figures can still count
as personal data: tell people about them, and set at the bottom of the page how long they are kept.

**Export CSV** saves the rows for a spreadsheet, for example to divide costs between departments.

**For a monitoring program:** `/health` says without a key whether the server takes requests. `/metrics` has all figures in the format of
Prometheus; it needs a key with *May read the server's figures*.

# When something does not work

| What you see | What it means | What to do |
|---|---|---|
| *Could not start*, port is used | Another program has the port | Change the port, and tell the others the new address |
| *Could not start*, certificate | The certificate or its key cannot be read | Check the files, or make a new certificate |
| *Wrong or missing API key* | A typing error, or the key was replaced | Send the key again, or replace it |
| *This computer's network may not use this server* | The computer is not in an allowed network | Add its network |
| *The model could not be started* | Not enough memory, or the file is gone | *Settings › Models* shows the log of the model |
| *The server is busy* | The waiting line is full | Allow more requests at once, or a longer line |
| The first answer takes very long | The model is being loaded | Switch on *Stays loaded* |
| Everything is slow | The model does not fit into the graphics memory | Choose a smaller model or size on the *Models* page |

The log of the server is in `%USERPROFILE%\.flintbox\logs\flintbox-serve.log`.
