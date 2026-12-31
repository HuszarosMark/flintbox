# Rented machines

Flintbox Model Builder can train on a rented GPU (an H200, a B300, an RTX 4090 …), and Flintbox Data Prep can run its
language model there. You rent the machine on the provider's page and pay the provider; Flintbox connects to it over SSH,
sets it up, does the work, brings the results home and stops it.

> **State of testing.** The connection, transfers, interruptions, time limits and the watchdog are covered by tests
> against a real SSH server and a simulated machine. On a paid machine, RunPod with an RTX 4090 has been used once from beginning
> to end: Data Prep, then a QLoRA training ([numbers](#one-real-run-in-numbers)). Its automatic stop was switched off for that run,
> so the stop on a paid machine is still untested, and so are Vast.ai and Lambda. Try a short, cheap run first, and look at the
> provider's page afterwards to see that the machine is really stopped.

## Which providers

| Provider | Stops by itself | What to know |
|---|---|---|
| **RunPod** | yes, with the pod's own restricted key | Use **SSH over exposed TCP** from the *Connect* tab: the `ssh.runpod.io` address cannot copy files. Give the pod a volume; only `/workspace` outlives a stop. After a restart the address can be another one. |
| **Vast.ai** | yes, with the instance's own key | Use the direct SSH address. Machines belong to many different owners: choose secure cloud hosts for private data. |
| **Lambda** | **no** | Lambda bills until you terminate the instance on its page, even after a shutdown. Flintbox ends the work at the time limit, but not the bill. |
| **Other** | shutdown, on Linux with systemd and root (or `sudo` without a password) | Whether a shut-down machine is still billed depends on the provider. |

A stopped machine still costs its storage at most providers. Delete it there when you no longer need it. Flintbox never
deletes a machine.

The machine needs Linux, an NVIDIA driver, Python 3.8 or newer (3.10 or newer for current training libraries), SSH with
key login and room for the model. At RunPod, give the pod a container disk of at least 40 GB: with less, the first setup
can take more than an hour instead of a few minutes. Images with PyTorch are set up faster: a PyTorch that works with the GPU is used as it is.

## Add a machine

*Adapt a model › Train on › Rented machines…* or *Data Prep › Model › Rented machines…*; both programs share the list.

1. **Copy Flintbox's public key** and add it at the provider *before* you start the machine. The key pair is made for this
   purpose only, and the private part never leaves your computer.
2. Start the machine and paste its **SSH command**, for example `ssh root@203.0.113.7 -p 22022`.
3. Set the **price per hour** (only for the estimate), the **time limit per run** (8 hours) and the **idle time** (15 minutes).
4. **Save and check**. The first time, Flintbox shows the machine's identity. Compare it with the machine itself in the
   provider's web terminal, then confirm. Flintbox then shows the GPU, the free space and whether the machine can stop itself.

## Train on it

Choose the machine under *Train on*, and switch on *Send the training data to this machine*. The size badges of the base
models then count with its GPU. The first run sets up a Python environment there, which takes some minutes.

- One GPU is used per training. On a machine with several, the others stay idle: rent one strong GPU rather than many.
- Small checkpoints (up to 2 GB: LoRA and its relatives) are also copied to your computer. If the machine disappears, enter the
  address of a new one under the same entry and press **Continue**.
- The GGUF is made on your own computer, so the merged model has to be downloaded: about 2 GB per billion parameters, while the
  machine is still billed. For large models, *Bring only the adapter home* saves that time; there is no standalone GGUF then.
- *New model* cannot use rented machines yet.

## Before you rent: what the first real runs taught

- **Have everything ready first.** The machine costs money from the moment it is created, not from the first piece of work. Choose the
  sources, the training type and the model beforehand, then rent, add the machine and start.
- **Set a stop time at the provider as well** where it offers one (RunPod: `stopAt` of its API). It holds even if nothing of Flintbox ever ran there.
- **A medium card is enough for small models.** A 24 GB card such as the RTX 4090 cleans with a 14B model in 4 bits and trains a 4B model
  with QLoRA. Its price per hour is far below that of an 80 GB card, and small jobs would not use one.
- **Disk:** at least 40 GB for the container and 50 GB for the volume. The environments, the language model and the base model need about 30 GB.
- **One machine for both steps.** Data Prep stops the machine when it is done. To train on it afterwards, start it again on the provider's
  page and enter its new address. RunPod empties the container disk on a stop, so the environments are set up again (some minutes); the
  models stay on the volume.
- **Take a model without a licence gate** (`Qwen/…` for example), or accept the licence and allow the token for this machine.
- **Count the way home.** The merged model of a 4B training is 8.6 GB; bringing it home took 15 minutes of paid time.
- **Delete the machine afterwards.** A stopped one still costs its volume.

### One real run in numbers

RunPod, one RTX 4090 (24 GB) at 0.89 $ per hour, December 2026:

| Step | Size | Time |
|---|---|---|
| Data Prep, chat examples with `Qwen/Qwen3-14B-AWQ`, 32 requests at a time | 250 web pages | 12.5 minutes |
| QLoRA of `Qwen/Qwen3.5-4B`, 2 epochs, batch 2 × 4 | 5,586 examples, 345 tokens on average, 1,491 at most | 55 minutes for 1,398 steps, with loading, evaluation and merge |
| Results to the PC | 8.6 GB | 15 minutes |

The machine was rented for about 2 hours 35 minutes and cost 2.32 $ in all. More than an hour of that was setup, tries and
checks: with everything ready beforehand, the same work needs less.

The loss on held-out examples went from 1.80 to 1.15. Both models then answered 80 PCB questions that were not in the training data,
on the test bench, in 4 bits and with thinking switched off. Marked against reference answers:

| | Right | Partly right | Wrong |
|---|---|---|---|
| Base model | 38 | 14 | 28 |
| Trained model | 48 | 15 | 17 |

A larger model as judge saw the same direction (5.0 against 6.4 of 10, on the 61 questions it scored). Part of the gain is that the
trained model takes a question without context as one about PCBs. It stays a small model: every fifth answer was wrong, sometimes where
the base model was right, and it sounds just as sure then. For facts that matter, use a [knowledge base](rag.md) as well. Test with many
questions: a first try with twelve had shown no gain at all.

## Use it in Data Prep

Choose the machine as the *Connection* and enter the model's Hugging Face name. When you press *Prepare*, Flintbox starts a
[vLLM](https://docs.vllm.ai/) server there, uses it for this one preparation and ends it. With several GPUs the model is spread over them. 32 requests at a
time are a good start on a large GPU. Finished pieces are cached on your computer, so a preparation that was cut off goes on from there.

## What it can cost

| What happens | What the machine does |
|---|---|
| The work is done | The results are checked and home, then it stops |
| The connection breaks | The work goes on; Flintbox tries again for 30 minutes and reads on where it was |
| The machine is restarted while a training runs | The training ends there, and so does the helper that stops the machine when it is idle. When Model Builder looks after the run, at once while it is open or at its next start, it starts the helper again and the machine stops after the idle time. As long as Model Builder is closed, the machine goes on costing money: look at the provider's page after a message about a restart |
| Flintbox or your computer crashes or is closed | A training goes on until it is done or at its time limit, then the machine stops after the idle time. Start Model Builder again before that, and it brings the result home. A language model ends after the idle time |
| The run fails, or you press *Stop* | It saves a checkpoint and stops after the idle time, so you can press *Continue* in between |
| The time limit is reached | It saves a checkpoint (up to 5 minutes), then stops. Whatever still goes on 30 minutes after the limit is cut off |

The time limit and the watchdog run **on the machine**, so they hold without Flintbox. They start with the first piece of
work: a machine you rented but have not used yet costs money until you stop it. The limit counts from the start of a run,
with setup and transfers, and *Continue* starts a new one. The estimate on the page does not include storage and traffic. If a stop request
is refused, it is repeated every minute. Set a spending limit at the provider too: it is the only protection that also covers what
Flintbox cannot see.

## Security

- **Connection:** the OpenSSH client of your computer, with key login only. Your own SSH configuration is not read, and there is
  no agent, X11 or password. The machine's identity is pinned; another one at the same address is refused.
- **What is sent:** the training script, its settings, and only the examples the training reads. The sources, the raw pages
  and the cache of a Data Prep folder stay at home, and so do the paths of your computer. A run's data is deleted on the machine when the
  results are home. Use *Delete Flintbox's files there* before you give a machine back.
- **What comes back:** only safetensors, GGUF and text formats, each with a checksum. Python files and pickled weights are left
  there, because they could run code on your computer. Pickled parts of a checkpoint are kept only to be sent to a rented machine
  again; a run that began on one therefore continues only on one.
- **Your files in Data Prep:** a rented machine counts as another computer, although its tunnel ends at 127.0.0.1. Your own files and
  knowledge bases go there only after *Send my files and knowledge bases too*.
- **The language model** listens only inside the machine, with a new key for every preparation, behind an SSH tunnel.
- **Hugging Face token:** not sent, unless you allow it for a machine (for models with a licence gate). Use one that can only read.
- **The provider can see everything on its machine**, in memory and on disk. SSH does not change that. Keep confidential data on
  your own hardware, or choose a provider your organization has a contract with.
- **Organizations:** `"rented_machines": false` in the [policy](security.md#organization-policy) forbids them. Where `allowed_providers` is set they
  are forbidden unless the policy says `true`. Every connection for work, stop and change is in the audit log.

## Files

On your computer, in `~/.flintbox/machines/`: `machines.json` (the list), `id_ed25519` and `id_ed25519.pub` (the key pair), `known-…` (the
confirmed identities). On the machine, in `/workspace/flintbox` or `~/flintbox-work`: `agent.py` (the helper), `env-train` and `env-llm`,
`hf` (downloaded models), `runs` and `jobs`. When that folder is on a network volume, as `/workspace` is at RunPod, the
environments go to `~/.flintbox-env` on the machine's own disk, if 22 GB are free there: they have tens of thousands of small files. `watch.log` says when and why the machine was stopped.

## Problems

| Message | What to do |
|---|---|
| *does not accept Flintbox's key* | Add the public key at the provider. Many providers copy keys only when a machine is created: start a new one, or add the key to `~/.ssh/authorized_keys` in the web terminal |
| *another identity than the one you confirmed* | Normal after a new rental. Open *Edit*, save the new address, and compare the identity again |
| *No SSH server answers* | Versions up to 1.0.2 also say this on Windows for every current SSH server: update Flintbox. Otherwise the machine is still starting, is stopped, or has a new port: look at the provider's page |
| *This machine is busy* | Another run or program uses it; one piece of work runs at a time |
| *cannot stop itself* | See the table above. Stop the machine on the provider's page after every use |
| The first setup takes more than half an hour | The environment is being written to a network volume, because the machine's own disk has less than 22 GB free (or Flintbox is 1.0.2 or older). Stop it and rent with a larger container disk, or enter a *work folder* on the own disk, such as `/root/flintbox` |
| *COULD NOT BE STOPPED* | The provider refused the stop, or the stop was switched off on the machine. Look at the provider's page at once |
| *memory of the graphics card was full* (training) | See [Batch and memory](model-builder.md#batch-and-memory) |
| *The language model failed* | `language-model.txt` in the run's folder has vLLM's own message; most often the model is too big for the GPU |
