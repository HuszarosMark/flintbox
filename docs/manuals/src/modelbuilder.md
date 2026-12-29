# Architecture at a glance

<p class="lead">From an open model and your data to a file that runs anywhere. Every stage is built for a normal graphics card: the methods, the memory savings and the tests afterwards.</p>

[[arch:modelbuilder]]

Follow the arrows. The shape and the colour of a box say what it is; a dashed arrow is a way that is only taken sometimes.

## The techniques, and where to read more

| Technique | What it does for you | Chapter |
|---|---|---|
| **QLoRA, LoRA, DoRA, rsLoRA** | Small adapters are trained while the model itself stays frozen; with QLoRA it is held in 4 bits (NF4) | *How training works* |
| **DPO and ORPO** | The model learns to prefer better answers from pairs | *Choosing method, model and settings* |
| **Layer inheritance by block influence** | A new small model keeps the layers of its teacher that matter most | *New model* |
| **Logit distillation** | The new model learns from the teacher's whole probability distribution, not only its words | *New model* |
| **Gated DeltaNet** | Linear attention, as in Qwen 3.5, keeps long contexts cheap | *New model* |
| **Layer-wise training, Liger and Triton kernels** | Larger models fit into the same memory, or train faster | *New model*, *Adapt a model* |
| **Logit lens, attention maps, ΔW spectra** | A look at what the model thinks layer by layer and what the training changed | *The Inspector*, *Insight* |

# About this manual

<p class="lead">Flintbox Model Builder makes a language model your own. Adapt an existing open-weight model to your data
– QLoRA is the usual way – or build a new small model with the knowledge of a teacher. Then test what changed, look
inside, and run the result in Flintbox, llama.cpp or Ollama.</p>

Model Builder covers the whole path from data to a running model:

1. **Adapt a model** – retrain a model from Hugging Face (Qwen, Llama, Gemma, Phi…) with QLoRA, LoRA, DoRA, full
    fine-tuning, continued pretraining, DPO or ORPO, on a folder made by Flintbox Data Prep.
2. **New model** – design a small model (Qwen 3.5 hybrid, Qwen 3 or Llama) and train it: inherit the best layers of a
    teacher, distill into a new shape, or start from scratch.
3. **My models** – every result is a model of its own: choose the engine that runs it and add it to Flintbox.
4. **Test bench** – the same questions to the base model and your trainings, with scores and a word-level diff.
5. **Insight** and **Inspector** – a model's structure, memory needs and what a training changed; and what happens
    inside a model while it reads a sentence.

Model Builder replaces the earlier programs Flintbox LoRA and Flintbox LLM Builder (up to version 0.15). Datasets and
trainings made with them are still listed and can still be used.

| Program | What it is for | Manual |
|---|---|---|
| **Flintbox** | The agent: chat with a model that can work on your files and tools | *Flintbox User Manual* |
| **Flintbox RAG** | Knowledge bases from your documents and websites, and a research chat | *Flintbox RAG User Manual* |
| **Flintbox Data Prep** | Training data from websites, documents and datasets | *Flintbox Data Prep User Manual* |
| **Flintbox Model Builder** | Adapting existing models and building new small ones | this manual |

!!! note "About the examples"
    The screenshots use demonstration data: a Data Prep folder **Pump station QA** with 48 chat examples about a
    fictional water pumping station, a finished QLoRA training **pump-assistant** on *Qwen/Qwen3-1.7B*, and a new model
    **pump-mini** inherited from *Qwen3.5-0.8B*. The GPU is an NVIDIA GeForce RTX 3060 Laptop GPU with 6 GB. The
    assistants' answers come from a scripted demo model. Your models, numbers and times will differ.

**Conventions.** Buttons and fields are written in **bold** or *italics* as they appear on screen. Text you type is
shown `like this`.

# Getting started

## What you need

- Flintbox Model Builder, installed with Flintbox (setup type *Everything*, or *Custom* with Model Builder).
- The **training environment**: PyTorch and the training libraries, about 6 GB, downloaded once. The setup type
  *Everything* downloads it; otherwise Model Builder offers an **Install** button (see *The training environment*).
- An **NVIDIA graphics card** with CUDA for real training. 6 GB of video memory (VRAM) is enough for QLoRA on models up
  to about 3–4B parameters. Without an NVIDIA GPU, training runs on the CPU – for tiny tests only.
- **Training data** prepared in Flintbox Data Prep (see the *Flintbox Data Prep User Manual*).
- Disk space: base models are downloaded from Hugging Face (a 4B model is about 8 GB), and every result has a GGUF.

## The start page

[[fig:mb-start|The start page: the two ways to a model of your own, the hardware, the training data and the latest
results.]]

The start page shows the two ways side by side:

- **Adapt an existing model.** The **QLoRA** card is the usual choice; the chips below it open the other methods.
  Each one opens *Adapt a model* with that method chosen.
- **Build a new model.** *Inherit layers*, *Distill into a new shape* and *From scratch (mini)* open *New model* with
  that start mode chosen.

Below them:

| Card | What it shows |
|---|---|
| **Hardware** | The GPU and its VRAM; where training runs (Windows or WSL) and whether that environment is ready; and the **largest model** your GPU can adapt with QLoRA, LoRA and full fine-tuning, from the program's memory estimate |
| **Training data** | The finished Data Prep folders, with their format and age; **Open Flintbox Data Prep** |
| **Latest results** | The last five trainings and builds, with their method, base model and whether the GGUF is ready |

The sidebar opens the pages of Model Builder; *Programs* at the bottom opens the other Flintbox programs.

## Your first QLoRA training in six steps

1. Prepare your data in Flintbox Data Prep with the training type **QLoRA**.
2. In Model Builder, click **QLoRA** on the start page.
3. Under **2 · Base model**, type `qwen3` and pick a model whose *Training VRAM* badge is green.
4. Under **3 · Training data**, choose your Data Prep folder.
5. Under **5 · Output**, give the result a **Name**.
6. Press **Start QLoRA**, and follow the run under **Runs**.

When it is done, open it in **My models**, set up an engine and press **Add to Flintbox** to chat with it.

# How training works

You can use Model Builder without knowing what happens inside a training. But the settings make much more sense once
you do, and the numbers of a run tell you a lot. This chapter explains the ideas with the numbers of the demo training
*pump-assistant*: QLoRA on *Qwen/Qwen3-1.7B*, 44 chat examples.

## What the model learns from an example

A language model does one thing: given a text, it predicts the next **token** (a word or a piece of a word; about four
characters on average). Training shows it texts and nudges its weights so that the right next token becomes more
likely.

A chat example is first turned into one text with the model's **chat template** – the special markers the model uses
to tell the system message, the user and the assistant apart. For Qwen it looks like this:

```
<|im_start|>system
You are the maintenance assistant of the North reservoir pumping station.<|im_end|>
<|im_start|>user
How often may a pump be restarted after a trip?<|im_end|>
<|im_start|>assistant
At most 3 times per hour, or the motor windings overheat.<|im_end|>
```

With **Learn the answers only** on, only the tokens of the assistant's answer count: the model learns *how to answer*,
not how to write questions or repeat the system message. That is almost always what you want.

## Loss

The **loss** measures how surprised the model is by the right tokens: the average of −log(probability) over the learned
tokens. A loss of 2.4 means the right token got, on average, about a 9 % probability (e^−2.4); a loss of 0.6 means about
55 %. Training lowers the loss on the training examples.

The **evaluation loss** is the same number on the examples kept apart in the Data Prep folder – questions the model has
never learned from. It is measured before and after the training. In the demo it fell from **2.412 to 0.618**: the
model did not just memorise its 44 examples, it also answers new questions about the handbook far better.

## Steps, epochs and the batch

| Term | Meaning | In the demo |
|---|---|---|
| **Batch** | Examples the GPU processes at once | 1 |
| **Gradient accumulation** | Batches whose learning is summed before the weights change | 8 |
| **Effective batch** | Batch × accumulation: examples per weight update | 8 |
| **Step** | One weight update | – |
| **Steps per epoch** | Examples ÷ effective batch, rounded up | 44 ÷ 8 → 6 |
| **Epochs** | Passes over all the data | 2 |
| **Steps in all** | Steps per epoch × epochs | 12 |

A larger effective batch gives smoother, more reliable steps but fewer of them. Gradient accumulation is how a small
GPU reaches a sensible effective batch: batch 1 fits the memory, accumulation 8 gives the steadiness of batch 8. **Max.
steps** stops earlier, which is handy for a quick test of the settings.

## The learning rate

The **learning rate** is the size of each step. Model Builder uses a **warm-up** over the first 5 % of the steps
(at least one) – starting gently – and then a **cosine** schedule that lowers the rate smoothly to zero by the last
step. So the value you set is the peak.

| Method | Default | Why |
|---|---|---|
| QLoRA, LoRA, DoRA | 2e-4 | Adapters are small and start at zero: they need large steps |
| Continued pretraining | 1e-4 | Plain text moves the model more; a little gentler |
| Full fine-tuning | 2e-5 | Every weight moves: large steps would destroy what the model knew |
| DPO, ORPO | 2e-5 | Preference losses are sensitive; small steps keep the model stable |

Too high, and the loss jumps around or the model forgets its general abilities (*catastrophic forgetting*). Too low,
and the loss falls slowly and the model learns little in the time.

## How LoRA works

A layer of a model multiplies its input by a large weight matrix *W*. Full fine-tuning changes *W* itself. **LoRA**
leaves *W* frozen and adds a small correction made of two thin matrices:

```
output = W·x  +  (alpha / r) · B·(A·x)
```

*A* shrinks the input to **r** numbers (the **rank**), *B* expands it back. Only *A* and *B* learn. With a rank of 16 the
correction is tiny compared with *W*, yet it can steer the layer a long way.

Model Builder puts such an adapter on every linear layer of every block. For *Qwen3-1.7B* (28 blocks, hidden size 2048,
feed-forward size 6144) with rank 16, one block has:

| Layer | Shape (in → out) | Adapter parameters: r × (in + out) |
|---|---|---|
| attention q | 2048 → 2048 | 65,536 |
| attention k | 2048 → 1024 | 49,152 |
| attention v | 2048 → 1024 | 49,152 |
| attention o | 2048 → 2048 | 65,536 |
| MLP gate | 2048 → 6144 | 131,072 |
| MLP up | 2048 → 6144 | 131,072 |
| MLP down | 6144 → 2048 | 131,072 |
| **one block** | | **622,592** |

28 blocks × 622,592 = **17,432,576** trainable parameters – exactly the *Trained parameters* of the demo run, 1 % of the
model. Doubling the rank doubles this number.

**Alpha** scales the correction: the effective strength is alpha / r. With the usual alpha = 2 × r it is 2, whatever
the rank. **rsLoRA** uses alpha / √r instead, which keeps large ranks (64 and more) from learning too timidly.

**DoRA** splits each weight into its *size* (magnitude) and its *direction*, and lets LoRA change the direction while
the size is learned separately – closer to how full fine-tuning changes weights, often a little better at the same rank.

## 4-bit loading (the Q in QLoRA)

A 16-bit weight takes 2 bytes; *Qwen3-1.7B*'s weights take about 4 GB that way. **4-bit loading** stores them as NF4
(a 4-bit number format suited to the bell-shaped spread of weights), with *double quantization* of the scaling factors:
about 0.55 bytes per weight. The frozen base model shrinks to under 1.2 GB; the adapter itself still learns in 16-bit
precision. The loss in quality is small – that is the finding the QLoRA method is built on – and the saving is what lets
a 6 GB GPU train models of 3–4B parameters.

## Gradient checkpointing

During training the GPU keeps the intermediate results (*activations*) of every layer for the backward pass. For long
sequences these take more memory than the weights. **Gradient checkpointing** – always on in Model Builder – keeps only
some of them and recomputes the rest when needed: about 30 % slower, but far less memory.

## How the VRAM estimate is calculated

The estimate in the model list is a simple formula, calibrated on measured runs (QLoRA, sequence 1024, batch 2:
Qwen3-0.6B 2.6 GB, Qwen3-4B 5.7 GB). For a model of *P* billion parameters and a sequence of *S* tokens:

| Part | Formula (GB) |
|---|---|
| Weights, 4-bit | 0.75 × P + 0.25 (the embedding and the norms stay 16-bit) |
| Weights, 16-bit (LoRA, DoRA) | 2.05 × P + 0.25 |
| Weights, full fine-tuning | 6.2 × P (weights, gradients and 8-bit optimizer state) |
| Activations | 0.6 + 0.5 × S/1024 × √P |
| DPO / ORPO | activations × 2 + 1.4 × S/1024 (two answers per example, and their scores over the vocabulary) |
| Continued pretraining | activations + 2.8 × S/1024 (every token of a full block is learned) |
| Liger kernels (WSL) | activations × 0.6 |
| CUDA context | 0.7 |

**Worked example:** *Qwen/Qwen3-1.7B* has 2.03 billion parameters (with its embedding). QLoRA, sequence 2048:

- weights: 0.75 × 2.03 + 0.25 = 1.77 GB
- activations: 0.6 + 0.5 × 2 × √2.03 = 0.6 + 1.42 = 2.02 GB
- CUDA context: 0.7 GB
- total: **4.5 GB** – the badge in the model list.

A badge is green when the estimate is at most 92 % of the VRAM and leaves at least 0.6 GB free; yellow (*tight*) up
to the full VRAM; red above it.


# Choosing method, model and settings

## Which method?

Answer these questions in order:

1. **Do you want a new, tiny model of your own, or to change an existing one?** A new one → *New model*. Everything
    else → *Adapt a model*.
2. **What should change?**
    - How the model **answers** – a task, a role, a style, a format, your domain's questions → **QLoRA** (or LoRA / DoRA
     with VRAM to spare).
    - What the model **knows** – the facts and words of a field, from a lot of text → **Continued pretraining**, then
     QLoRA for the task.
    - **Which of its answers it prefers** – specific instead of vague, grounded instead of invented → **DPO** after a
     chat fine-tuning, or **ORPO** in one go.
3. **Is the model small (under ~0.5B on 6 GB, ~1.5B on 8 GB) and do you want the most capacity?** → **Full
    fine-tuning**.

| You have | You want | Method |
|---|---|---|
| A few hundred question–answer examples | An assistant for your documents | QLoRA |
| Millions of tokens of domain text | A model fluent in your field | Continued pretraining (then QLoRA) |
| A fine-tuned model that answers vaguely | Specific, grounded answers | DPO on preference pairs |
| Preference pairs, no fine-tuned model yet | Task and preference at once | ORPO |
| A 0.5B model and enough VRAM | Maximum change | Full fine-tuning |
| A GPU with room to spare and an adapter that underperforms | A little more quality at the same rank | DoRA or LoRA |

## Which base model?

- **Instruct or base?** For an assistant, start from an **instruct** (chat) model: it already follows instructions, and
  your examples only add your task. A **base** model is the better start for continued pretraining of a large corpus,
  or when you want to teach a completely different answer format.
- **Size follows the task, not ambition.** A 1–2B model learns a narrow assistant well; 3–4B handles broader questions
  and reasoning; 7–8B and up generalise best. A smaller model trains faster, so you can try more settings.
- **Language.** The base model must already be good in the language of your data. Fine-tuning improves a weak language
  only a little. Qwen, Gemma and Llama models are strong in many languages; check the model card.
- **Licence.** Apache-2.0 and MIT allow nearly everything; the Llama and Gemma licences have their own conditions; a
  *gated* model needs you to accept its licence on Hugging Face first.
- **Official releases.** The original publisher's repositories are the safest start. Re-uploads and fine-tunes of others
  may have broken templates or unclear licences.
- **Release date.** Newer generations are much better at the same size. The *released* filter with *last year* is a good
  default.

## Settings recipes

Starting points for the chat methods; then let the evaluation loss and the test bench guide you.

| Examples | Epochs | Rank / alpha | Learning rate | Notes |
|---|---|---|---|---|
| under 100 | 3 | 8 / 16 | 2e-4 | A first test. Expect the style to change more than the knowledge. |
| 100–300 | 3 | 16 / 32 | 2e-4 | The demo is here (44 is very small – watch for overfitting) |
| 300–2,000 | 2 | 16 / 32 | 2e-4 | The defaults |
| 2,000–20,000 | 1–2 | 32 / 64 | 1e-4 | Larger data: more capacity, a slightly smaller step |
| above 20,000 | 1 | 64 / 128, rsLoRA | 1e-4 | Consider LoRA instead of QLoRA if the VRAM allows |

For the sequence: the longest examples decide. Short question–answer pairs fit in 1024 tokens; conversations with tool
calls may need 4096. The run reports the average and maximum length (*Data* line) – set the maximum just above it.

## Reading the loss curve

| What the curve does | What it means | What to do |
|---|---|---|
| Falls quickly, then flattens | Normal | Nothing; compare the evaluation loss |
| Falls in steps, one step per epoch | The model starts to memorise when it sees the examples again | Fewer epochs, more data |
| Falls to almost 0 | Memorising (overfitting) | Fewer epochs, smaller rank; check with the test bench |
| Stays high, falls slowly | Too little capacity or too small steps; very varied data | Higher learning rate or rank, more epochs |
| Jumps up and down strongly | Effective batch too small, or the learning rate too high | Raise the accumulation, lower the rate |
| Rises after a while | The learning rate is too high | Lower it by half |

The **evaluation loss** is the deciding number. If the training loss falls but the evaluation loss rises from one run to
the next, you are over-training: take the run with the lowest evaluation loss.

# Adapt a model

[[fig:mb-adapt-top|*Adapt a model*: the steps in the middle, the training assistant on the right.]]

*Adapt a model* retrains an existing open-weight model on your data. The page has five numbered steps, a start bar,
the list of runs, and the training assistant on the right. Everything you set is remembered.

## The training environment

[[fig:mb-env|The training environment card: Windows is chosen and ready.]]

The card at the top says where training runs and whether that environment is ready:

| Part | Meaning |
|---|---|
| **Windows / WSL (Linux)** | Which environment trains. A dot marks an installed one. *WSL* is greyed out when WSL is not available on the PC. |
| Status badge | *ready*, *incomplete* (something is missing) or *not installed* |
| Details | PyTorch version, whether CUDA (the GPU) is used, whether 4-bit loading is available, and the environment's folder |
| **Install / Reinstall – NVIDIA GPU (~6 GB)** | Installs PyTorch with CUDA and the training libraries. The log appears under *Runs*. |
| **CPU only (~1 GB)** | A small environment without GPU support – for tests on a PC without an NVIDIA card. |
| ⟳ | Checks the environment again. |

### Windows or WSL?

[[fig:mb-env-wsl|WSL is chosen: Flintbox's own distribution *FlintboxTrain* is ready, with the Liger kernels.]]

Both environments train the same way and write to the same folders. With room to spare in the VRAM they are about as
fast. **Near the VRAM limit WSL is many times faster**: when a run needs almost all of the GPU's memory, Windows
silently moves part of it into shared system memory and the training slows down dramatically. Measured on an RTX 3060
with 6 GB, Qwen3-4B with QLoRA: **35.8 seconds per step on Windows, 1.0 second in WSL**.

When you choose WSL:

- If Flintbox's own Linux is not installed yet, you get **Install Ubuntu and set up – NVIDIA GPU (~7 GB)**: Ubuntu 24.04
  is installed as a separate WSL distribution called **FlintboxTrain**, in the folder you choose under *Store it in*
  (by default the roomiest drive that is not the system drive). Your other WSL distributions are not touched.
- If you already have other distributions, you can use one of them instead (*Use “…” instead*), and choose it under
  **Distribution**.
- **Check** starts the distribution and checks the environment inside it; **Set up / Reinstall** installs it.
- In WSL an extra switch appears under *Settings*: the **Liger kernels** (see *Settings*).

[[fig:mb-settings-wsl|In WSL, *4 · Settings* has one more switch: *Save VRAM with the Liger kernels*.]]

The test bench and the model inspector always use the Windows environment.

## Training on a rented GPU

If your own GPU is too small, rent one for some hours and choose it under **Train on**. Open **Rented machines…**, press
**Add a machine**, and follow the form: copy Flintbox's key to the provider, start the machine there, paste its SSH command,
and set the price per hour and the time limit. The first time, compare the machine's identity with the provider's terminal and confirm it.

Then switch on **Send the training data to this machine** and start the run as usual. It goes on when the connection breaks or
Flintbox is closed, saves checkpoints, and ends at the time limit. When the results are home, the machine stops.

Before you rent:

- **Prepare everything first**: data, method and base model. The machine costs money from the moment it is created.
- **Take enough disk**: at least 40 GB for the container and 50 GB for the volume. With a small container disk the first setup can take
  more than an hour.
- **A 24 GB card is enough** for QLoRA of a 4B model. Set a stop time at the provider too, where it offers one.

Three things to remember afterwards:

- **Look at the provider's page after a run.** RunPod and Vast.ai machines can stop themselves. Lambda bills until you terminate
  the instance there. Stopped machines still cost a little for storage: delete them when you are done.
- **The provider can see what is on its machine.** Keep confidential data on your own computer.
- **The merged model has to be downloaded** for the GGUF, about 2 GB per billion parameters. *Bring only the adapter home* avoids it.

## 1 · Method

[[fig:mb-methods|The methods. Each card says what the method learns from and whether it trains an adapter or all the
weights.]]

| Method | What learns | Learns from | Default learning rate | Choose it when |
|---|---|---|---|---|
| **QLoRA** *(most used)* | A small adapter; the base model is loaded in 4 bits | chat examples | 2e-4 | The usual choice: the largest model your GPU can adapt |
| **LoRA** | A small adapter; the base model in 16 bits | chat examples | 2e-4 | Slightly more precise than QLoRA, needs about 3× the memory |
| **DoRA** | An adapter that learns the size and the direction of each weight apart | chat examples | 2e-4 | Often a bit better than LoRA at the same rank; a bit slower |
| **Full fine-tuning** | Every weight | chat examples | 2e-5 | Small models (up to ~0.5B on 6 GB, ~1.5B on 8 GB); the most capacity |
| **Continued pretraining** | An adapter, on plain text | clean text | 1e-4 | The model should learn the facts, names and vocabulary of a field |
| **DPO** | An adapter, on preference pairs | preference pairs | 2e-5 | Make the grounded answers more likely than the worse ones – after a chat fine-tuning |
| **ORPO** | An adapter; learns the answers and the preference in one pass | preference pairs | 2e-5 | Preference tuning without a separate fine-tuning step |

### What is an adapter?

LoRA and its relatives do not change the model's weights. They add a small set of new weights – the **adapter**, about
1 % of the model – next to the attention and feed-forward layers, and only those learn. The base model stays as it
was. That is why adapter training needs much less memory than full fine-tuning, and why one base model can carry
several adapters. After training, Model Builder **merges** the adapter into the base model to make a standalone GGUF,
and also keeps the adapter on its own.

### DPO and ORPO

Both learn from **preference pairs**: a question with a better (*chosen*) and a worse (*rejected*) answer, as Data
Prep writes them with *Preference tuning*.

- **DPO** compares the model with a reference – the base model itself (Model Builder switches the adapter off to get
  it, so no second copy is loaded). It pushes the chosen answers up and the rejected ones down. Run it on a model that
  is already fine-tuned for chat: train QLoRA first with **Also keep the merged weights** on, then choose that
  `merged` folder as the base model of the DPO run (*Folder…* under the model list).
- **ORPO** needs no reference and no separate fine-tuning: it learns the chosen answers and the preference together.

The run reports the **preference accuracy**: the share of pairs where the model already prefers the chosen answer.

Next to the methods, *New model* links to the other way: building a new small model.

## 2 · Base model

[[fig:mb-base|Searching for `qwen3` with *Official releases only* and *Fits my GPU with this method*. Each row shows the
training VRAM estimate for the chosen method.]]

The base model is the open-weight model you adapt. The search finds **trainable** models on Hugging Face: original
safetensors weights, text-only, without the quantized and exported copies (GGUF, AWQ, GPTQ, MLX, ExecuTorch…) that
cannot be trained.

| Filter | What it does |
|---|---|
| **Search** | Words of the model's name, for example `qwen3`, `gemma`, `llama 3.2`. |
| **size min – max B** | The size in billions of parameters, for example 1 to 4. |
| **released** | *any time*, *last 3 months*, *last 6 months*, *last year*, *last 2 years* – by the date the model appeared on Hugging Face. |
| **family** | Qwen, Llama, Gemma, Phi, Mistral, SmolLM, Granite, OLMo, DeepSeek, EXAONE, LFM. |
| **licence** | apache-2.0, mit, the Llama licences, gemma, other. Check the licence before you use a model commercially. |
| **sort** | *most downloaded*, *trending*, *newest*, *most liked*. |
| **Chat / instruct models only** | Hides base (pretrained-only) models. For an assistant, start from an instruct model. |
| **Fits my GPU with this method** | Hides models whose training estimate does not fit your VRAM with the chosen method and settings. The count line shows the largest size that fits. |
| **Official releases only** | Only the original publishers (Qwen, meta-llama, google, microsoft, mistralai, HuggingFaceTB, ibm-granite…), not the many re-uploads and fine-tunes of others. |

Each result shows its size, release date, downloads and the **Training VRAM** estimate as a badge:

| Badge | Meaning |
|---|---|
| green | fits with room to spare |
| yellow *tight* | fits only just – close other GPU programs, or train in WSL |
| red *too big* | does not fit; choose a smaller model, a shorter sequence, or another method |
| *CPU only* | no NVIDIA GPU was found |
| *gated* | the publisher requires you to accept a licence on Hugging Face; add your token as `HF_TOKEN` in *Settings › Keys* |

Below the list you can also type any **Hugging Face ID** or a **local model folder** (*Use*, *Folder…*) – for example
the `merged` folder of an earlier training. The line at the bottom repeats the chosen model, its size and the estimate.

!!! note "How the estimate is made"
    Weights (4-bit or 16-bit) + the adapter and its optimizer state + activations with gradient checkpointing + the
    CUDA context, calibrated on measured runs on an RTX 3060 Laptop GPU. It is an estimate: the real peak depends on
    the data and the model's architecture. Preference methods need more (two answers per example), continued
    pretraining too (every token is learned); a longer sequence needs more.

## 3 · Training data

[[fig:mb-data|The chosen Data Prep folder: its path, the number of chat examples and the model that wrote them.]]

The training data is always a folder made by **Flintbox Data Prep**. The list shows only the finished folders that
can train the chosen method: chat examples for QLoRA, LoRA, DoRA and full fine-tuning; text for continued pretraining;
preference pairs for DPO and ORPO.

| Control | What it does |
|---|---|
| **Data Prep folder** | The finished folders of this PC, with their size and age. |
| **Choose folder** | Any other Data Prep folder, for example one copied from another PC. A folder that is unfinished or holds the wrong format is refused with the reason. |
| **Open Flintbox Data Prep** | Starts Data Prep to prepare new data. |
| **Datasets kept from Flintbox LoRA** | Datasets made with the earlier Flintbox LoRA; used only when no folder is chosen (chat methods). |

[[fig:mb-data-dpo|With DPO chosen, only folders with preference pairs are offered.]]

If no folder fits the method yet, the card says which Data Prep training type to prepare.

## 4 · Settings

[[fig:mb-settings|The settings of QLoRA.]]

The defaults suit most runs. The settings that appear depend on the method.

| Setting | Default | What it does |
|---|---|---|
| **Epochs** | 2 | How many times the model goes through all the data. 1–3 is usual; with fewer than ~300 examples, 3. |
| **Learning rate** | by method | How big each learning step is. Lower is safer, higher learns faster but can make the model forget what it knew. |
| **Max. sequence (tokens)** | 2048 (1024 for continued pretraining) | Longer examples are cut. A shorter sequence needs less VRAM. |
| **Max. steps** | 0 | Stops after this many steps; 0 = run all the epochs. Good for a quick test. |
| **Batch** | 1 | Examples per step on the GPU. More needs more VRAM. |
| **Gradient accumulation** | 8 | Steps whose learning is added up before the weights change. *Batch × accumulation* is the effective batch (8 by default). |
| **LoRA rank (r)** | 16 | The adapter's capacity. 8–32 is usual; small data → small rank. |
| **LoRA alpha** | 32 | How strongly the adapter acts; usually 2 × rank. |
| **DPO beta** | 0.1 | DPO only: how far the model may move from the reference. Lower lets it move more. |
| **ORPO lambda** | 0.1 | ORPO only: the weight of the preference part of the loss. |
| **4-bit base model** | by method | LoRA, DoRA, continued pretraining, DPO and ORPO: load the base model in 4 bits, as QLoRA does – far less VRAM. QLoRA is always 4-bit, full fine-tuning never. |
| **rsLoRA** | off | Scales the adapter by alpha / √r instead of alpha / r, which keeps higher ranks (64+) stable. |
| **Learn the answers only** | on | Chat methods: the model learns to write the answers, not to repeat the questions and the system message. Leave it on. |
| **trust_remote_code** | off | Lets a model repository run its own Python code. Only for models from publishers you trust. |
| **Save VRAM with the Liger kernels** | off | WSL only: fused kernels that save 16–19 % VRAM but are 1.6–2.5× slower (measured on an RTX 3060 6 GB). Turn it on only when a model does not fit otherwise. |
| **Test prompt at the end** | the first evaluation question | After training, the model answers this question; the answer is shown on the run. |

[[fig:mb-settings-dpo|DPO adds *DPO beta* and offers 4-bit loading; there is no *Learn the answers only*, because
preference pairs always compare answers.]]

Fixed choices, for the curious: the adapter is attached to every linear layer, with a dropout of 0.05; the learning
rate follows a cosine curve after a warm-up of 5 % of the steps; runs with a 4-bit base model use the paged 8-bit
AdamW optimizer, full fine-tuning the 8-bit AdamW when available, the others the standard AdamW; gradient
checkpointing is on. A base model without a chat template is taught
the widely understood ChatML template, which is saved with the result.

## 5 · Output

[[fig:mb-output|The output settings.]]

| Setting | Default | What it does |
|---|---|---|
| **Name** | flintbox-model | The name of the result and its files. |
| **GGUF quantization** | Q4_K_M | How the standalone GGUF is compressed: *Q4_K_M* (~4.8 bits per weight, the usual choice), *Q5_K_M*, *Q6_K*, *Q8_0* (nearly lossless), *F16* (not compressed). |
| **Save to** | `~/.flintbox/train/jobs` | The folder for the results; every training gets its own subfolder. Choose a large drive. |
| **Also keep the merged weights** | off | Keeps the base model with the adapter merged in (safetensors) – needed if you want to train further on it, for example DPO after QLoRA. It is as large as the base model in 16 bits. |

## Starting a run

[[fig:mb-go|The start bar.]]

**Start QLoRA** (the button names the method) is available once a base model and the training data are chosen; the
line next to it says what is missing. Two notes may appear below it:

- **This run needs ~X GB of the Y GB** – on Windows, when the estimate is above 80 % of the VRAM: near the limit
  Windows spills into shared system memory and training gets many times slower. Train in WSL, or turn off
  *CUDA – Sysmem Fallback Policy* in the NVIDIA Control Panel.
- **These programs are using the GPU now** – other programs holding GPU memory. The training shares the memory with
  them; close them for the most room.

## Following a run

[[fig:mb-job|A finished QLoRA run.]]

Click a run under **Runs** to see it. While it runs, the view updates every few seconds and **Stop** ends it.

Every 20 minutes the run saves a checkpoint. If it was stopped, failed, or was cut off, for example by a power cut,
**Continue** appears: it goes on from the last checkpoint in the same run, so at most about 20 minutes of training are
done again. When the run finishes, the checkpoints are removed.

| Line | Meaning |
|---|---|
| **Base model**, **Device** | The model, the GPU, and whether 4-bit loading and Linux (WSL) were used |
| **Data** | Training examples (or text blocks, or pairs), their average length in tokens, and how many are kept for evaluation |
| **Trained parameters** | The size of the adapter, and its share of the model (here 17.4 million, 1 %) |
| **Progress** | Step, current loss, VRAM used; for DPO and ORPO also the preference accuracy and the margin |
| **Evaluation loss** | The loss on the evaluation examples **before → after** training: on questions the model never learned from |
| **Loss curve** | How wrong the model still is on the training data, step by step |
| **Test answer** | The model's answer to the test prompt after training |
| **Result** | The folder, the standalone GGUF and the LoRA adapter |
| **Log** | Everything the training printed |

### Reading the numbers

- The **loss curve** should fall and then flatten. Typical end values for chat data are 0.3–1.0.
- The **evaluation loss** is the honest number: it should fall clearly. If the training loss keeps falling but the
  evaluation loss rises again, the model memorises the examples (**overfitting**): use fewer epochs, a smaller rank or
  more data.
- A loss that **stays high** means very varied data or a too low learning rate: train longer.
- A loss that drops to **almost 0** means memorising: check with the test bench whether it still answers new questions
  well.

The buttons lead on: **Test bench: what changed?** and **Insight: which layers changed?** open those pages with this
run selected, and **Open in My models** sets it up to run.

### What a run produces

| File | Content |
|---|---|
| `adapter/` | The adapter in safetensors (PEFT format), for Python tools |
| `adapter-lora.gguf` | The adapter as a GGUF LoRA for llama.cpp's `--lora` |
| `<name>-<QUANT>.gguf` | The standalone model: base and adapter merged and quantized |
| `merged/` | Only with *Also keep the merged weights*, or for full fine-tuning (where it is the model itself) |

The GGUF export uses llama.cpp's converters, which ship with Flintbox. If it fails (a full disk, a brand-new
architecture), the run stays *done*, the error is shown, and **My models** offers **Retry GGUF export** – the training
does not have to run again.

## The training assistant

[[fig:mb-assistant|The training assistant set up a QLoRA run: every change is listed with an *Undo* button.]]

The training assistant is a chat with **your Flintbox model**, with fixed instructions for this page. It reads and
changes the settings (method, base model, data folder, epochs, rank…), searches base models with the same filters and
the same VRAM estimate as the page, lists your Data Prep folders, reads the web (model cards, papers) and looks at
images. It uses the program's numbers – GPU memory, estimates, data counts – instead of inventing its own.

Ask, for example:

- `Which method and base model fit my GPU for a Hungarian support assistant?`
- `Set up QLoRA for the newest Qwen around 4B and my pump station data.`
- `Is 2 epochs enough for 400 examples?`

Every change is listed under the answer with **Undo**. The assistant **never starts the training** – that is your
button – and it pauses while a model trains, because the GPU then belongs to the training.

# New model

[[fig:mb-new-top|*New model*: the hardware at the top, then the six steps; the design assistant on the right.]]

*New model* builds a **small language model** on your PC: you choose how it starts, how big it is and what it learns
from. The result is one GGUF that runs in Flintbox, llama.cpp and Ollama.

!!! warning "Set your expectations"
    Small models are for narrow tasks and experiments. A 100–500M-parameter model can write fluent text in a narrow
    field, but it will not be a general assistant. If you want a capable assistant, **adapt** an existing model instead.
    The size advisor tells you honestly what your hardware can do in what time.

## Hardware

[[fig:mb-new-hardware|The hardware card.]]

The card shows the detected GPU and memory, and whether the training environment is ready. **Plan for** lets you size
a model for another machine: pick a GPU from the list (RTX 30, 40 and 50 series, laptop parts, T4, L4, A100, H100…) or
*Custom…* with its VRAM and bf16 TFLOPS. All the numbers on the page then refer to that GPU.

## 1 · How it starts

[[fig:mb-new-start|The three start modes, the architecture and the teacher.]]

Recent small open models know a lot for their size, so New model reuses that knowledge: a **teacher** model passes it
on through its layers, its output distribution or its writing.

| Start mode | What happens | Best for |
|---|---|---|
| **Inherit layers** | The new model keeps the teacher's width, tokenizer and its **most influential layers**, then is healed by training with the teacher. | The most capable small model per training hour |
| **Distill into a new shape** | A new, randomly initialised model with **your own** width, depth and heads, using the teacher's tokenizer, learns to reproduce the teacher's output distribution. | A new shape, experiments |
| **From scratch (mini)** | Its own tokenizer, trained on your text (4K–32K tokens), the Llama layout and random weights. The teacher can only write extra text before training. | Truly tiny models of a few million parameters, full control |

**How the layers are chosen when inheriting.** The program runs the teacher on samples of your data and measures how
much each layer changes the hidden state (*block influence*, the ShortGPT method). The layers that change it least are
dropped first; the first and the last always stay. In the Qwen 3.5 hybrid, layers come in blocks of 4 (3 linear
attention + 1 full attention) and are kept or dropped as whole blocks, so the result still runs in llama.cpp and Ollama.

| Field | Meaning |
|---|---|
| **Architecture** | *Qwen 3.5 / 3.6 hybrid* (Gated DeltaNet + full attention, 3:1 – small KV cache for long contexts; teachers Qwen3.5-0.8B / 2B / 4B), *Qwen 3 (dense)* (standard attention; teachers Qwen3-0.6B / 1.7B), or *Llama (mini)* (only for *From scratch*). |
| **Teacher model** | The model whose knowledge is used. Downloaded from Hugging Face on first use. For *From scratch* it is optional and only writes extra text. |

## 2 · Size advisor

[[fig:mb-new-advisor|The size advisor for the current design on a 6 GB GPU.]]

The advisor lists ready-made sizes for the chosen start mode and architecture and evaluates your own design:

| Column | Meaning |
|---|---|
| **Size** | The preset's name; *recommended* marks the best one that fits |
| **Parameters** | The parameter count, and the share of the embedding (with a large vocabulary it is a big part of a small model) |
| **VRAM need** | With a badge: fits, tight, does not fit |
| **Recommended data** | Tokens to train on: about 20 per parameter from scratch, about 12 when distilling, and only enough to heal when inheriting (at least 50M) |
| **Time** | The estimated training time for the recommended data on this GPU |
| **Use** | Copies the preset's sizes into *3 · Architecture* |

**Your design** sums up the current design: parameters, VRAM, the token count and the hours. When it does not fit, the
advisor says what to try: layer-wise training, a shorter sequence, a smaller batch, fewer layers or a smaller size.
All the times are estimates, calibrated on real builds.

## 3 · Architecture

[[fig:mb-new-architecture|The architecture of an inherited model: only the number of layers can be changed.]]

| Field | Meaning |
|---|---|
| **Layers** | The depth. When inheriting: how many of the teacher's layers stay (a multiple of 4 for Qwen 3.5). |
| **Hidden size** | The width of the model. |
| **FFN size** | The width of the feed-forward layers. |
| **Attention heads**, **KV heads**, **Head dim** | The attention layout (KV heads < heads: grouped-query attention, a smaller KV cache). |
| **Linear key / value heads**, **Linear head dim** | Qwen 3.5 only: the linear-attention layers. |
| **Vocabulary** | The teacher's when it has a teacher; your own tokenizer's size from scratch. |
| **Context length** | The longest text the model handles. |

When inheriting, the width comes from the teacher and cannot be changed – only the number of layers.

## 4 · Training data

[[fig:mb-new-data|The training data of a new model.]]

| Field | Meaning |
|---|---|
| **Data Prep folder** | The text to learn the language and knowledge from – any finished Data Prep folder (every folder holds text). |
| **Chat fine-tuning dataset** | Optional, after the text phase: a dataset kept from Flintbox LoRA. Only the answers are learned. |
| **Documents written by the teacher** | Before training, the teacher writes explanations of topics taken from your text, which join the data (sequence-level distillation). 0 = off. The way a *from scratch* model can learn from a teacher. |
| **Teacher answers per question** | Extra answers the teacher writes to the fine-tuning questions (0–4). |

## 5 · Training

[[fig:mb-new-training|The training settings.]]

| Setting | What it does |
|---|---|
| **Training tokens** | How much text to train on; 0 = the advisor's recommendation. The hint shows the time. |
| **Sequence length** | Tokens per training example. |
| **Batch size**, **Gradient accumulation** | As in *Adapt a model*; the effective batch is their product. |
| **Learning rate** | Halved automatically when inheriting. |
| **Fine-tuning epochs** | Passes over the chat fine-tuning dataset. |
| **Distillation weight** | How much the teacher's distribution counts against plain next-token learning (default 0.7; 0 = no distillation). |
| **Distillation temperature** | How soft the teacher's distribution is made (default 2). |
| **Train the embedding** | Off by default when inheriting: the inherited embedding stays frozen and shared with the teacher, which saves VRAM. |
| **8-bit optimizer** | Less VRAM for the optimizer state. |
| **Speed optimizer** | On by default: tries a few batch sizes for some steps and keeps the fastest that fits, uses activation checkpointing only when needed, and sizes the loss computation for the vocabulary. The effective batch – and so the result – does not change. |
| **Layer-wise training** | Only *N* random layers learn at a time, a new set every *K* steps (like LISA). A bigger model fits in the same VRAM; it is **not** faster. |

When a step does not fit in the VRAM, the training turns on checkpointing, makes the loss chunks smaller and halves the
micro-batch (doubling the accumulation, so the result stays the same) by itself. The model is saved every 20 minutes;
a stopped build can still be exported from *My models*.

## 6 · Output and building

[[fig:mb-new-output|The output of a new model.]]

| Setting | What it does |
|---|---|
| **Name** | The name of the result. |
| **GGUF quantization** | **Q8_0** by default – tiny models lose a lot at 4 bits. F16, Q6_K, Q5_K_M and Q4_K_M are also available. |
| **Save to** | The folder for the result. |

**Build the model** starts. A local LLM must not share the GPU with the training: Flintbox stops its own llama.cpp
engines and unloads the Ollama models first. If other programs are still computing on the GPU, a dialog lists them:
close them and press **Check again**, press **Stop it** (with a confirmation – unsaved work in that program is lost),
or **Start anyway**.

[[fig:mb-new-job|A finished build: the inherited layers, the speed optimizer's choice, the loss curve with its phases.]]

The build view shows the design, the parameter count, which layers were inherited, the speed optimizer's choice with
its trials, and the progress: phase, step, loss (with its cross-entropy and distillation parts), tokens per second, VRAM
and the time left.

## The design assistant

[[fig:mb-new-assistant|The design assistant answers *What is the best model I can train in one night?* with the size
advisor's numbers.]]

Like the training assistant, but for the design: it reads and changes the start mode, architecture, teacher, sizes,
training settings and the data folder, and it asks the size advisor for its numbers. Give it a time limit – *in one
night*, *in 10 hours* – and the advisor itself works out which sizes finish in time and how many tokens each reaches,
so the answer does not depend on the model's arithmetic. It never starts the build.

# My models

[[fig:mb-mymodels|*My models*: every training and build with its files and engines.]]

Every finished training and build is a model of its own. Each card shows its base model (or how it was built), its
folder with **Open**, and its files with their sizes. **Folder for new models › Change** sets where new results go.

For each model you choose an **engine** with **Set up**:

| Engine | What runs | When to choose it |
|---|---|---|
| **llama.cpp · standalone GGUF** | The merged, quantized GGUF on Flintbox's own llama.cpp engine | The simplest: one file |
| **llama.cpp · base model + LoRA** | A shared, quantized GGUF of the base model with the small adapter on top; the adapter strength can be tuned. Choose the base model's quantization next to *Set up*. | Several trainings of the same base model, or comparing adapter strengths |
| **Ollama** | The GGUF imported into Ollama (`ollama create`) | You already use Ollama, or want the model in other tools (shown only when Ollama is installed) |

A model enters Flintbox's model picker **only** when you press **Add to Flintbox** for an engine; **Remove from
Flintbox** takes it out again, and 🗑 removes the engine setup (the files stay). **Evaluate** and **Insight** open those
pages for the model; **Look inside** (built models) opens it in the Inspector.

### Example: chatting with *pump-assistant*

1. *My models* › *pump-assistant* › **llama.cpp · standalone GGUF** › **Set up**.
2. **Add to Flintbox**.
3. In Flintbox, choose *llama.cpp · pump-assistant* in the model picker and ask `How long may a pump run below the
    dry-run flow?`

## How the engine places a model in memory

Both llama.cpp engines plan their memory before each start: Flintbox reads the model's size and the free video memory,
puts as much as possible on the card, and checks again after the start. A model trained here usually fits completely.
For larger models:

| Model | What happens |
|---|---|
| Fits | Everything runs on the GPU |
| Mixture of experts, does not fit | The experts go to main memory; with an NVIDIA card and Ollama's CUDA build of llama.cpp the most-used ones are cached on the card |
| Dense, does not fit | As many layers as possible on the GPU, the rest on the processor |

An engine stops after 20 minutes without use and gives its memory back; the next message starts it again. A model with a
LoRA adapter does not draft with a prediction layer (MTP), and models built in *New model* have none. The plan and all
settings are in *Settings › Models*; the *Flintbox User Manual* has a chapter about them.

## GGUF quantization in numbers

The standalone GGUF is what Flintbox, llama.cpp and Ollama run. Its quantization decides its size, its speed and a
little of its quality. For a model of about 2 billion parameters (like *pump-assistant*):

| Quantization | Bits per weight | File size (≈) | Quality | Use |
|---|---|---|---|---|
| **Q4_K_M** (default) | ~4.8 | 1.1–1.2 GB | very close to the original for models of 1.5B and more | the usual choice |
| Q5_K_M | ~5.7 | 1.4 GB | closer still | a little more quality, a little slower |
| Q6_K | ~6.6 | 1.6 GB | practically lossless | when memory allows |
| Q8_0 | 8.5 | 2.1 GB | lossless for practical purposes | small models (under ~1B) and built models |
| F16 | 16 | 4.0 GB | the original | further conversion, comparisons |

The smaller the model, the more it loses at 4 bits – that is why *New model* defaults to Q8_0. Without llama.cpp's
quantizer, only Q8_0 and F16 can be written; Model Builder then falls back to Q8_0 by itself.

## The two llama.cpp engines compared

| | Standalone GGUF | Base model + LoRA |
|---|---|---|
| Files | one GGUF per training | one shared base-model GGUF + a small adapter GGUF per training |
| Disk for five trainings of the same base | 5 × the model | 1 × the model + 5 × ~35 MB |
| Adapter strength | fixed (merged) | adjustable from 0 (the base model) through 1 (as trained) to 2 (stronger), in *Settings › Models* |
| Speed | slightly faster | slightly slower (the adapter is applied at run time) |
| Best for | the finished model you use every day | comparing trainings and strengths |

The base-model GGUF is made once per base model and quantization, in the *base-models* folder of your output folder,
and reused by every training of that base.

# The test bench

[[fig:mb-evals|The test bench: test sets on the left, a set with the form for a new run.]]

The test bench measures what a training changed: the base model and one or more trainings – and any connected model –
answer the same questions.

## Test sets

**New test set** makes one:

- **From a Data Prep folder** – takes the examples the folder keeps apart (*Evaluation share*), with their reference
  answers. No training has seen them, and the folder is not changed. *At most* limits the number (0 = all).
  *All examples* also takes the training part: use it only for a folder that none of the tested models was trained on,
  for example one made from new documents just for testing.
- **From a dataset** – takes questions from a dataset kept from Flintbox LoRA. With **Hold out from training** on
  (recommended), those examples are removed from the dataset, so you measure the model on questions it has not seen.
- **Manually** – one question per line; a reference answer follows a tab or ` || `, for example
  `What is the notice period? || 60 days`.

*Edit questions* changes a set later: the question, a **reference answer** and **required keywords** for each item.

!!! tip "Data Prep folders measure themselves"
    A Data Prep folder keeps its own evaluation part, and every run measures it before and after training (*Evaluation
    loss*). The test bench adds what a single number cannot: the answers themselves, side by side.

!!! tip "How many questions?"
    30–50 are a good start; with fewer than about 20 one answer moves the score by several points. The kept-apart
    questions come from the same documents as the training data, so add 10–15 of your own with **New question**:
    real questions, hard ones, and a few outside the topic to see that the model has not become worse elsewhere.

## Running a test

| Choice | Meaning |
|---|---|
| **Trained models (LoRA)** | One or more trainings of the **same** base model. They are tested with one model load, switching adapters. |
| **Include the base model** | The untrained model, for comparison. Recommended. Its ID is filled in from the trainings. |
| **Connected models** | Any model from *Settings › Models*, where *New connection* can also set one up with the Flintbox engine or PolyStrata – for example the Ollama export of a training, or a larger model as a yardstick. |
| **Max. answer length** | Tokens per answer (default 256). |
| **Think before answering** | Off: the models answer at once. On: up to 2,048 more tokens per answer for the thoughts of models that can think; only the answer is scored, and it takes several times as long. Compare only runs with the same setting. |
| **Judge** | The active chat model scores every answer from 1 to 10. **Judge** on a finished, stopped or cut-off run adds it later. |

## Reading the results

[[fig:mb-eval-run|A run: the scores per model and the answers per question, with the words that changed compared with
the base model highlighted.]]

| Column | Meaning |
|---|---|
| **Judge** | The judge's score as a percentage |
| **Match** | Word overlap with the reference answer (token F1) |
| **ROUGE-L** | The longest common word sequence with the reference |
| **Keywords** | The share of the required keywords that appear |
| **Ref. perplexity** | How natural the reference answer is to the model – lower is better (local models only) |
| **Change** | How much the answer differs from the base model's |
| **Length**, **Time** | Average answer length and time |
| **vs. base** | Questions won / lost / tied against the base model |

The best value of each column is marked. Below the table every question is listed with all the answers side by side;
for the model chosen under *Difference from the base model*, new words are green and dropped words struck through.
With two or more runs on a set, a chart shows how the scores changed from run to run.

!!! tip "Trust the comparison, not one number"
    Automatic scores reward word overlap. Read a few answers yourself, and use the judge for open-ended questions.

## Test bench scores in detail

All scores are 0–100 %, except *Ref. perplexity*, *Length* and *Time*.

| Score | How it is calculated |
|---|---|
| **Match** (token F1) | Words of the answer that also occur in the reference (counted with repetition): precision = shared ÷ answer words, recall = shared ÷ reference words, F1 = 2·P·R ÷ (P + R) |
| **ROUGE-L** | The same F1, but over the longest sequence of words that the answer and the reference share in the same order |
| **Keywords** | Required keywords found in the answer (case ignored) ÷ all keywords |
| **Change** | 1 − ROUGE-L between this answer and the base model's: 0 % = word for word the same |
| **Ref. perplexity** | e^(average negative log-likelihood of the reference answer's tokens): how natural the model finds the right answer. Lower is better. Local adapters and base models only |
| **Judge** | The active chat model's score from 1 to 10, divided by 10; it sees all the answers to a question together, and the reference |
| **vs. base** | Per question: the judge score (when present) or Match against the base model's; a difference under 1 point is a tie |

Match and ROUGE-L reward the words of the reference: a correct answer in other words scores low. Keywords check the
facts that matter regardless of wording. The judge understands meaning but has its own preferences. Use all three
together, and read the answers.

[[fig:mb-evals-new|*New test set*: from a Data Prep folder, from a dataset, or written by hand.]]

# Insight

[[fig:mb-insight-model|Insight for *Qwen/Qwen3-1.7B*: architecture, size, the share of each component, and the layers.]]

Insight shows a model's structure from the headers of its files – **without downloading its weights**. Enter a Hugging
Face ID, a GGUF file, an Ollama model, a local folder or one of your trainings, and press **Analyze**.

| Tab | Shows |
|---|---|
| **Layers** | Every layer by component – attention, linear attention, MLP, the experts of mixture-of-experts models and more – coloured by component or by quantization. Click a layer to see its tensors. |
| **Quantization** | Bits per weight, and the file size of other quantizations with a *fits* badge for your GPU. |
| **Memory** | The weights plus the KV cache at a chosen context length, with llama.cpp settings for moving experts to the CPU. |
| **LoRA change** | For a training: how much each layer and module changed, the singular-value spectrum and effective rank, and a comparison of two trainings. |
| **Vector space** | A knowledge base's embeddings projected onto a plane, and where a question lands. |

### Example: will a model fit?

Analyze `Qwen/Qwen3-14B`, open **Memory**, set the context to 16 384 tokens and the KV cache to *q8_0*. The total shows
whether it fits in 6 GB, and how much would run from system memory.

[[fig:mb-vector-space|The vector space of the *Pump station handbook*: every dot is a passage, ⊕ is the question, and
below are the nearest passages.]]

## Insight in more detail

[[fig:mb-insight-quant|*Quantization*: the bits per weight of the analysed files, and the size of each GGUF
quantization with a *fits* badge for your GPU.]]

[[fig:mb-insight-memory|*Memory*: weights plus the KV cache at 8,192 tokens of context – 4.66 GB in all, which fits the
6 GB GPU entirely.]]

The **Memory** tab is the quickest answer to *will this model run on my PC?*:

| Number | Meaning |
|---|---|
| **Weights** | The size of the weights in the chosen format |
| **KV cache** | The memory for the context: grows with the context length; *q8_0* halves it compared with *f16* |
| **Total** | Weights + KV cache; compare it with the VRAM line |
| **Weights read per token** | How many bytes must be read for every generated token – the main factor of the speed |
| **KV / token** | The memory each token of context takes |
| **Layers holding KV** | Layers with a KV cache; linear-attention layers (Qwen 3.5) have none, which is why those models need little memory for long contexts |

When the total does not fit, the tab says how many layers fit on the GPU (llama.cpp `-ngl`), and for mixture-of-experts
models how to keep the experts in system memory (`--n-cpu-moe` or `-ot "exps=CPU"`) – the usual way to run a large MoE model on a
small GPU. Flintbox's own engine does this by itself; the values are for a `llama-server` you start by hand.

# The Inspector

[[fig:mb-inspector|The Inspector before a model is chosen.]]

The Inspector shows what happens inside a language model while it reads a sentence. Open a model: one of your built
models, a downloaded Hugging Face model, a folder, or any GGUF file (*GGUF file…*, *Model folder…*).

| View | What it shows |
|---|---|
| **Layer strip** | Every layer from input to output, as bars as tall as the layer's parameter count; after a run, coloured by how strongly its neurons reacted. *Step through the layers* walks through them. |
| **Live view** | Type a sentence and press *Run*. For the chosen layer, a heat map of the most active neurons per token; hover a token to see the three tokens the model expected next. Click a neuron to see its reaction to every token. |
| **Prediction flow** | The *logit lens*: what the model would answer if it stopped after each layer. Early layers guess something generic; somewhere in the middle the right kind of word appears, and the top layers grow sure of it. *Play from the bottom* reveals it layer by layer. |
| **Attention** | For full-attention layers, one small map per head of which earlier tokens each token reads, with a guess of the head's role (*previous token*, *first token*, *broad context*…). |
| **Weights** | Any weight matrix as a map, with statistics and a histogram – also of GGUF files of very large models, because only the matrix you look at is read. |

The Inspector runs **on the CPU** in the training environment, with half of the CPU threads, so it never disturbs a
training on the GPU. The live view handles models up to about 9B parameters; the weight view any size.

# Worked examples

Six complete projects, from the data to a model you can chat with. They build on each other but can be read alone.

## Example 1 – A pump station assistant with QLoRA, end to end

**Goal.** A model that answers the operators' questions from the pump station handbook. Data: the Data Prep folder
*Pump station QA* (44 training and 4 evaluation examples; see the *Flintbox Data Prep User Manual*, Example 1).

**1. Choose the method and the base model.** On the start page click **QLoRA**. Under *2 · Base model* keep *Chat /
instruct models only*, *Fits my GPU with this method* and *Official releases only* on, and type `qwen3`. On the 6 GB GPU
the list shows the models up to 2.9B; pick **Qwen/Qwen3-1.7B** (~4.5 GB, green).

**2. Choose the data.** Under *3 · Training data* choose *Pump station QA*. The line below confirms 48 chat examples.

**3. Settings.** 44 examples are few, so raise **Epochs** to 3; keep rank 16 / alpha 32 and the learning rate 2e-4.
Leave the test prompt empty: the first evaluation question is used.

**4. Output.** Name `pump-assistant`, quantization *Q4_K_M*.

**5. Start.** **Start QLoRA**. The run appears under *Runs*:

[[fig:mb-runs|The runs: the finished *pump-assistant* and the environment installation, with their status and last loss.]]

**6. Read the result.** On the RTX 3060 Laptop the run took about 20 minutes. The evaluation loss fell from 2.41 to
0.62, and the test answer quotes the handbook's limit exactly (see *Following a run*).

**7. Measure.** **Test bench: what changed?** → create the test set `pump-station-check` (*Manually*, six questions with
reference answers and keywords) → tick *pump-assistant*, keep *Include the base model* → **Start test**. In the demo
the trained model matches the references 91 % against the base model's 20 % and wins all six questions.

**8. Run it.** *My models* › *pump-assistant* › **llama.cpp · standalone GGUF** › **Set up**:

[[fig:mb-mymodels-engine|The engine is set up: it starts on first use. *Add to Flintbox* puts it into the model picker.]]

**9. Chat.** **Add to Flintbox**, then in Flintbox choose *llama.cpp · pump-assistant* and ask `How long may a pump run
below the dry-run flow?`

## Example 2 – First the field, then the task (continued pretraining + QLoRA)

**Goal.** A model that knows water engineering terminology and then answers like the assistant of Example 1.

1. In Data Prep, prepare a *Continued pretraining* folder from your domain text (millions of tokens).
2. In *Adapt a model*, choose **Continued pretraining**. The data card now lists folders with clean text:

[[fig:mb-data-continued|With *Continued pretraining* the data card offers folders with clean text and shows their size
in tokens.]]

[[fig:mb-settings-continued|The settings of continued pretraining: a shorter default sequence and no *Learn the answers
only* – every token of the text is learned.]]

3. Base model: a **base** or instruct model of the same family you will use later. Turn on **Also keep the merged
    weights** under *Output* – the next step trains on them.
4. Start. The test answer of a text run is a continuation of the beginning of the first document.
5. When it is done, choose **QLoRA**, and as the base model the `merged` folder of this run (*Folder…* under the model
    list; the folder is shown on the run). Choose the chat folder and start.

The result knows the field from step 4 and the task from step 5.

## Example 3 – Specific instead of vague (DPO after QLoRA)

**Goal.** The assistant of Example 1 sometimes answers *check the manual*. DPO teaches it to prefer the specific answer.

1. Train Example 1 with **Also keep the merged weights** on.
2. In Data Prep, prepare *Pump station preferences* with the type *Preference tuning*.
3. Choose **DPO**. Base model: the `merged` folder of step 1. Data: the preference folder (only preference folders are
    offered).
4. Keep **DPO beta** at 0.1 and the learning rate at 2e-5; 1–2 epochs are enough.
5. Start. The run shows the **preference accuracy** – the share of pairs where the model prefers the grounded answer –
    before and after. It should rise clearly, for example from about 50 % to above 80 %.

If the accuracy is already high before training, the model preferred the right answers anyway: DPO has little to teach.

## Example 4 – Preference without a separate fine-tuning (ORPO)

If you have no fine-tuned model yet, **ORPO** does both in one run: it learns the chosen answers like a chat fine-tuning
and the preference at the same time. Choose **ORPO**, the base instruct model, the preference folder, and keep *ORPO
lambda* at 0.1 (a higher value weighs the preference more). The result usually lies between a plain QLoRA and QLoRA +
DPO, at the cost of one run.

## Example 5 – Moving the training to WSL

**When.** The badge of your model is yellow (*tight*), or a run is much slower than expected (more than a few seconds
per step for a small model). That is Windows spilling GPU memory into system memory.

1. In *Training environment* click **WSL (Linux)**.
2. If it is not set up: under *Store it in* choose a drive with 20+ GB free, then **Install Ubuntu and set up – NVIDIA
    GPU (~7 GB)**. The installation log appears under *Runs*; it takes 10–30 minutes. Windows may ask for confirmation
    the first time WSL itself is installed.
3. When the badge says *ready*, start the same run again. Your Data Prep folders, outputs and *My models* stay the
    same – WSL reads and writes the Windows folders.
4. Only if it still does not fit: turn on **Save VRAM with the Liger kernels** (16–19 % less VRAM, slower).

The Qwen3-4B example in *Windows or WSL?* went from 35.8 to 1.0 second per step this way.

## Example 6 – The best new model in one night

**Goal.** A small model that finishes training overnight (about 8 hours) on a 6 GB GPU.

1. *New model* › **Inherit layers**, architecture *Qwen 3.5 hybrid*, teacher *Qwen3.5-0.8B*.
2. Ask the design assistant: `What is the best model I can train in one night?` It asks the size advisor which sizes
    finish in 8 hours and how many tokens each reaches, and suggests – in the demo – 8 of 24 layers (420M parameters,
    4.4 GB) with about 45M training tokens.
3. Under *4 · Training data* choose a Data Prep folder with enough text (the advisor's token count).
4. **Build the model.** Close other programs that use the GPU when the dialog lists them.
5. In the morning: *My models* › the new model › set up an engine, and try it.

Compare the other start modes on the same GPU:

[[fig:mb-new-start-distill|*Distill into a new shape*: a new model of your own shape learns the teacher's answers.]]

[[fig:mb-new-arch-distill|Distilling: width, depth and heads are free to choose; the vocabulary is the teacher's.]]

[[fig:mb-new-advisor-distill|The size advisor for distillation: more tokens are recommended than for inheriting, because
the new model starts from random weights.]]

[[fig:mb-new-start-scratch|*From scratch (mini)*: the Llama layout with its own tokenizer; a teacher can only write
extra text.]]

[[fig:mb-new-arch-scratch|A scratch design: every dimension is yours, including the vocabulary of its own tokenizer.]]

[[fig:mb-new-advisor-scratch|The size advisor from scratch: tiny models of a few million parameters train in minutes to
hours.]]

# Sizing guide

Rough limits for **QLoRA** (batch 1, sequence 2048), from the program's estimate. A sequence of 1024 tokens leaves room
for a somewhat larger model.

| Video memory | Largest base model |
|---|---|
| 6 GB | about 3B parameters (4B with a 1024-token sequence, near the limit: train in WSL) |
| 8 GB | about 4–5B |
| 12 GB | about 8B |
| 16 GB | about 12B |
| 24 GB | about 20B |

LoRA needs about three times the memory of QLoRA for the weights; full fine-tuning about eight times. Mixture-of-experts
models are trained at their **total** size: a 35B-A3B model does not fit a consumer card for training – train a dense
1–4B relative instead. The start page shows the limits for your own GPU.

# Files and folders

| What | Where |
|---|---|
| Runs and builds (metadata, logs, progress) | `%USERPROFILE%\.flintbox\train\jobs\<id>\` – `job.json`, `log.txt`, `metrics.jsonl` |
| Results | the *Save to* folder, one subfolder per run; without one, `…\train\jobs\<id>\out\` |
| Shared base-model GGUFs | `<output folder>\base-models\`, or `%USERPROFILE%\.flintbox\models\gguf\` |
| Training environment (Windows) | `%USERPROFILE%\.flintbox\train-env\` |
| Training environment (WSL) | `~/.flintbox/train-env` inside the *FlintboxTrain* distribution |
| Downloaded base models | the Hugging Face cache, `%USERPROFILE%\.cache\huggingface\` |
| Test sets and test runs | `%USERPROFILE%\.flintbox\train\evals\` |
| Datasets kept from Flintbox LoRA | `%USERPROFILE%\.flintbox\train\datasets\` |

Every result folder is self-contained: copy it to another PC and the GGUF runs there in llama.cpp or Ollama. Deleting a
result folder removes the model from *My models* (the run's log stays under `jobs`).

# Frequently asked questions

**How long does a training take?**
It grows with the number of tokens (examples × length × epochs) and the model size. QLoRA on a 1.7B model with a few
hundred short examples: 15–30 minutes on a 6 GB laptop GPU; a 4B model: about twice as long; continued pretraining on
millions of tokens: hours. The progress line shows the time left once the first steps are done.

**Can I use the PC while it trains?**
For office work, yes. Games, video editing and other programs that use the GPU slow the training down and may make it
run out of memory. A local LLM must not run at the same time; *New model* stops Flintbox's own engines for you.

**Can I stop a run and continue later?**
An adaptation run can: press **Continue** in the run. It goes on from its last checkpoint, which is saved every 20
minutes. A *New model* build cannot continue yet, but it saves the model every 20 minutes, and the last saved model can be
exported from *My models*.

**Why is my trained model worse at general questions?**
Fine-tuning shifts the model toward your data. Fewer epochs, a lower learning rate or a smaller rank keep more of its
general abilities; so does mixing some general examples into the data.

**Can I train a model larger than my GPU?**
Not with these methods – the estimate is a hard practical limit. Use a smaller relative of the model; a recent 4B model
trained on your data often beats an untrained 14B model on your task.

**Do I need the merged weights?**
Only to train further on the result (DPO after QLoRA, QLoRA after continued pretraining) or to use it in Python tools
that cannot apply an adapter. They are as large as the base model, so they are off by default.

**Can I use the result outside Flintbox?**
Yes. The GGUF runs in llama.cpp, Ollama, LM Studio and any other GGUF runtime; the adapter (`adapter/`) loads in
Hugging Face PEFT; the merged weights in any Transformers-based tool. Check the base model's licence before you share a
result.

**What does *gated* mean?**
The publisher requires you to accept its licence on Hugging Face before downloading. Accept it on the model's page, then
add a Hugging Face access token as `HF_TOKEN` in *Settings › Keys*.

# Troubleshooting

| Symptom | Cause and solution |
|---|---|
| *Training environment not installed* | Install it in *Adapt a model* › *Training environment* (about 6 GB). |
| *Choose the training data* | No Data Prep folder is chosen, or none fits the method. Prepare one in Data Prep with the matching training type. |
| *This folder holds …, which cannot train …* | The folder's format does not fit the method (for example chat examples for DPO). |
| *the longest examples do not fit 4 at a time: 2 at a time* | No fault: Flintbox tried the longest examples before the training and chose a smaller batch with more accumulation. The result is the same. |
| *CUDA out of memory* | A smaller base model, 4-bit loading, a shorter *Max. sequence*, or close other programs using the GPU. In WSL, the Liger kernels save 16–19 %. |
| *The GPU is busy* before a build | Another program, or a training, build or test run of Flintbox itself, computes on the graphics card. End other programs in the dialog; wait for Flintbox's own work or stop it on its page. *Start anyway* shares the card, which is slow and may run out of memory. |
| Training is very slow | The run does not fit and Windows uses shared system memory. Train in WSL, or use a smaller model or sequence. |
| *The training text has too few different words for a vocabulary of …* | A new model from scratch learns its own words from your text, and there are not enough. Lower **Vocabulary** to the number the message names, or add more varied text in Data Prep. |
| The loss does not fall | Learning rate too low or very varied data; train longer, or check the data with *Look at examples* in Data Prep. |
| The model repeats itself or rambles | Overfitting: fewer epochs, a smaller rank, more data. |
| *GGUF export failed* | Check the disk space; *My models* › **Retry GGUF export**. |
| A gated model cannot be downloaded | Accept its licence on Hugging Face and set `HF_TOKEN` in *Settings › Keys*. |
| WSL: *wsl --install failed* | WSL itself is not enabled: in an administrator PowerShell run `wsl --install --no-distribution`, restart Windows, try again. |
| WSL: *no GPU seen* | Update the NVIDIA driver in Windows (not inside Linux). |
| A model's engine does not start, or is slow | Open its log in *Settings › Models*, and press *Show the memory plan*: another program may hold the video memory. |
| *The assistant is paused while a model is training* | The GPU belongs to the training; ask again when it is done. |

Every run writes a log (shown on the run) and keeps its files in its folder, which **Open** shows in Explorer.

# Glossary

| Term | Meaning |
|---|---|
| **Adapter** | The small set of weights LoRA-type methods train; it is added to the frozen base model. |
| **Base model** | The existing model that is adapted. |
| **Distillation** | Training a model to reproduce a teacher model's output distribution. |
| **DoRA** | Weight-decomposed LoRA: learns the size and the direction of each weight apart. |
| **DPO / ORPO** | Preference tuning methods that learn from pairs of a better and a worse answer. |
| **Epoch** | One pass through all the training data. |
| **Evaluation loss** | The loss on examples kept out of training – how well the model does on questions it has not seen. |
| **GGUF** | The model file format of llama.cpp and Ollama. |
| **Learning rate** | How big each training step is. |
| **Loss** | How wrong the model is on the training examples; training lowers it. |
| **LoRA rank (r)** | The capacity of the adapter. |
| **Overfitting** | Memorising the training examples instead of learning from them. |
| **QLoRA** | LoRA with the base model loaded in 4 bits. |
| **Quantization** | Storing weights with fewer bits (Q4_K_M ≈ 4.8 bits) so a model is smaller and faster. |
| **Teacher** | The existing model whose knowledge a new model inherits or learns. |
| **VRAM** | The memory of the graphics card. |
| **WSL** | Windows Subsystem for Linux: Linux inside Windows, with access to the GPU. |
