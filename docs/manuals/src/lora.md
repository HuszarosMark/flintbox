# About this manual

<p class="lead">Flintbox LoRA adapts an existing open-weight language model to your own data, on your own graphics
card. It also measures what the training changed, shows the inside of models, and writes every result as a GGUF file
that runs in llama.cpp, Ollama or Flintbox.</p>

**LoRA** (*low-rank adaptation*) trains a small set of extra weights – the *adapter*, typically 1 % of the model –
instead of the whole model. **QLoRA** loads the base model in 4-bit precision while the adapter trains, which is how a
4-billion-parameter model fits a 6 GB graphics card.

What fine-tuning is good for, and what it is not:

| Fine-tuning teaches… | Better solved with… |
|---|---|
| a **style** or **format** (short answers, a fixed report layout, your tone) | |
| a **workflow** (how you use tools, the steps of your process) | |
| **domain language** and recurring facts the model should always know | |
| facts that **change** often, or must be cited | a knowledge base – see the *Flintbox RAG User Manual* |
| a completely **new, small model** of your own | the *Flintbox LLM Builder User Manual* |

!!! note "About the examples"
    The screenshots use demonstration data: a dataset of question–answer pairs about a water pumping station
    (*pump-station-qa*), a finished training called *pump-assistant* on the base model *Qwen/Qwen3-1.7B*, and a test set
    called *pump-station-check*. The machine has an NVIDIA RTX 3060 Laptop GPU with 6 GB of video memory. Your numbers
    will differ.

# Getting started

## Requirements

| | Minimum | Comfortable |
|---|---|---|
| Graphics card | NVIDIA with CUDA, 6 GB VRAM | 12–24 GB VRAM |
| System memory | 16 GB | 32 GB or more |
| Disk | ~8 GB for the training environment, plus models and results | a separate data drive |

Training on the CPU is possible for tiny tests only. Everything else in Flintbox LoRA – datasets, the test bench with
connected models, Insight – also works without an NVIDIA card.

## The window

[[fig:lora-training|The *Training* page: the training environment at the top, then *Quick LoRA*, the datasets, the
advanced form and the list of trainings.]]

| Sidebar item | Purpose | Chapter |
|---|---|---|
| **Models** | Find and download models on Hugging Face | *Finding models* |
| **Training** | Datasets and training runs | *Datasets*, *Training a model* |
| **My models** | Every finished training: files and how to run them | *Using your models* |
| **Evaluation** | The test bench: what did the training change? | *The test bench* |
| **Insight** | A model's structure and memory needs, LoRA changes, vector spaces | *Insight* |
| **Inspector** | Neurons, attention and weights, live | *Model inspector* |

## The training environment

Training runs in its own Python environment with PyTorch, in `%USERPROFILE%\.flintbox\train-env`. It is a one-time
download of about **6 GB** (the CPU variant about 1 GB). It is installed either by the Flintbox installer (component
*Training environment*) or here, with **Install – NVIDIA GPU**.

[[fig:lora-env|The training environment is ready: the GPU, the PyTorch version with CUDA, 4-bit support and the location.]]

The 6 GB is disk space and download size, not graphics memory. The environment is shared by Flintbox LoRA, the LLM
Builder, the test bench and the model inspector, and it is kept when Flintbox is upgraded. **Reinstall** repairs a
damaged environment.

# Datasets

A dataset is a list of example conversations: what the user says and what the model should answer. Flintbox stores
datasets as JSONL files (one example per line) in `%USERPROFILE%\.flintbox\train\datasets`.

[[fig:lora-datasets|A dataset with its number of examples, and the three ways to create one.]]

| Button | Creates a dataset from |
|---|---|
| **Create from conversations** | Your Flintbox conversations. Tool calls and their results are kept, so the model learns *how you work*: which files it reads, which commands it runs. |
| **Generate from a knowledge base** | A Flintbox RAG knowledge base: the active chat model writes question–answer pairs from its passages. |
| **Import (JSONL / JSON)** | A file in the OpenAI chat format (`messages`), ShareGPT (`conversations`) or Alpaca (`instruction`, `input`, `output`). |

**Preview** shows the first examples; the bin deletes a dataset. A Hugging Face dataset can also be used directly in
the advanced form.

### What a good dataset looks like

- **Several hundred examples** or more for a style or workflow; a few dozen are enough for a quick try.
- **Consistent answers.** The model learns exactly what it sees – inconsistent examples give an inconsistent model.
- **Representative questions.** Cover the kinds of requests you really make, in their real length.

A single example in the `messages` format:

```
{"messages": [
  {"role": "system", "content": "You are the maintenance assistant of the North reservoir pumping station."},
  {"role": "user", "content": "How often may a pump be restarted after a trip?"},
  {"role": "assistant", "content": "At most 3 times per hour, or the motor windings overheat."}]}
```

## Example: a dataset from a knowledge base

[[fig:lora-from-kb|*Generate from a knowledge base*.|70%]]

1. Click **Generate from a knowledge base**.
2. Choose the **knowledge base** – here *Pump station handbook*.
3. Set how many **chunks** to process (40) and how many **question–answer pairs per chunk** (3).
4. Optional: a **system message** placed in front of every example, for example `You are the maintenance assistant of
   the North reservoir pumping station.`
5. **Start generating.** It runs in the background, about 10–40 seconds per chunk with a local model.

The result is a dataset of up to 120 examples that teaches the model the content and the tone of the handbook.

!!! tip "Fine-tuning and RAG together"
    Fine-tuning on a knowledge base teaches the model the vocabulary and the typical answers. For exact, current
    figures, keep the knowledge base attached as well – the trained model then reads and cites it better.

# Training a model

## Quick LoRA

The quickest way is three choices; Flintbox sets every parameter from them.

[[fig:lora-quick|*Quick LoRA*: base model, training data and goal.]]

**1 · Base model.** The list shows popular trainable models with their size and a badge with the estimated training
memory – green when it fits your GPU. The tabs *Trending* and *New* list other models, *Custom* takes any Hugging Face
ID or a local folder. A smaller model trains faster; on 6 GB, models up to about 4B parameters fit.

**2 · Training data.** One of your datasets, or create one with the links below the list.

**3 · Goal.**

| Goal | What it means | Settings Flintbox chooses |
|---|---|---|
| **Quick try** | a few minutes, to check that everything works | 60 steps, LoRA rank 8 |
| **Normal** (recommended) | a real training | 2 epochs, LoRA rank 16 |
| **Thorough** | more capacity, longer | 3 epochs, LoRA rank 32 |

Then enter a **name**, choose the **GGUF quantization** of the result (*Q4_K_M* is a good balance of size and quality)
and, if you like, another folder under **Save to**. Press **Start training**.

Flintbox also decides: 4-bit loading for models above 1.2B parameters, the sequence length (2048 tokens with ≥ 12 GB
or for small models, otherwise 1024) and the learning rate.

!!! warning "The GPU belongs to the training"
    Before training starts, Flintbox stops its own llama.cpp engines and unloads Ollama's models, so the training gets
    the whole graphics card. Do not run other GPU-heavy programs at the same time.

## Example: training *pump-assistant*

1. Base model **Qwen/Qwen3-1.7B** (2.0B parameters, about 2.8 GB with 4-bit loading – fits).
2. Training data **pump-station-qa**, 48 examples.
3. Goal **Normal**, name `pump-assistant`, quantization *Q4_K_M*.
4. **Start training.**

On the RTX 3060 Laptop this run took 21 minutes. Click it in the trainings list to follow it:

[[fig:lora-job|A finished training: the settings, the loss curve, the answer to a test question, the output files and the log.|80%]]

| Part | Meaning |
|---|---|
| **Data** | Number of examples and their average length in tokens. |
| **Trained parameters** | Size of the adapter: here 17.4 million, 1 % of the model. |
| **Progress** | Step, current loss and memory use. |
| **Loss curve** | How wrong the model still is on the training data. It should fall and then flatten. |
| **Test answer** | After training, the model answers the first question of the dataset. |
| **Usage** | Where the files are; **Open in My models** to run it. |
| **Evaluate / Insight** | Shortcuts to the test bench and to the layer analysis of this training. |

### Reading the loss curve

- **Falls, then flattens** – normal. Typical end values are 0.3–1.0 for chat data.
- **Stays high** – the data is very varied, or the learning rate is too low. Train longer or choose *Thorough*.
- **Drops to almost 0** – the model is memorising the examples (*overfitting*). Use fewer epochs or more data, and
  check with the test bench whether it still answers new questions well.

## Advanced training

**Advanced training (all parameters)** opens the full form.

[[fig:lora-advanced|The advanced training form.]]

| Parameter | Default | Meaning |
|---|---|---|
| Base model | – | Hugging Face ID or local folder; the estimated memory is shown below it |
| Dataset / Hugging Face dataset | – | one of yours, or a dataset on Hugging Face by ID |
| Epochs | 2 | passes through the data |
| Learning rate | 2e-4 | step size; lower is safer, higher is faster |
| LoRA rank (r) / alpha | 16 / 32 | capacity of the adapter; alpha is usually 2 × r |
| Max. sequence | 2048 | longer examples are cut |
| Batch × gradient accumulation | 1 × 8 | the effective batch is their product |
| Max. steps | 0 | stop after this many steps; 0 = by epochs |
| 4-bit QLoRA | on | loads the base model in 4 bits |
| Train on assistant replies only | on | the model learns to answer, not to repeat the questions |
| Also keep the merged weights | off | additionally saves the full model in safetensors |
| trust_remote_code | off | only for model repositories you trust |
| Test prompt | first question | answered after training |
| llama.cpp folder | automatic | where the GGUF converters are |

## What a training produces

| File | Content |
|---|---|
| `adapter/` | The LoRA adapter (safetensors, PEFT format), for Python tools |
| `adapter-lora.gguf` | The adapter for llama.cpp's `--lora` |
| `<name>-Q4_K_M.gguf` | A standalone model: base and adapter merged and quantized |

If the GGUF export fails, for example because the disk was full, repeat it from *My models* with **Export GGUF** – the
training itself does not have to run again.

# Using your models

Every finished training and every LLM Builder build is a model of its own on the **My models** page.

[[fig:lora-mymodels|*My models*: each model with its files and the engines it can run on.]]

For each model you choose an **engine** with **Set up**:

| Engine | What runs | When to choose it |
|---|---|---|
| **llama.cpp · standalone GGUF** | the merged, quantized GGUF | the simplest; one file |
| **llama.cpp · base model + LoRA** | a shared base-model GGUF plus the small adapter, with adjustable strength | several trainings of the same base; compare strengths |
| **Ollama** | the GGUF imported with `ollama create` | you already use Ollama, or want the model in other tools |

A model enters Flintbox's model picker only when you choose **Add to Flintbox** for an engine; **Remove from Flintbox**
takes it out again. **Look inside** opens the model in the Inspector. **Change** at the top sets the folder for new
trainings – choose a large drive.

### Example: chatting with *pump-assistant*

1. *My models* › *pump-assistant* › **llama.cpp · standalone GGUF** › **Set up**.
2. **Add to Flintbox**.
3. In Flintbox, choose *llama.cpp · pump-assistant* in the model picker and ask `How long may a pump run below the
   dry-run flow?`

# The test bench

The **Evaluation** page measures what a training changed – on questions the model has not seen during training.

[[fig:lora-evals|A test set, the form for a new run, and the result of a run.]]

## Test sets

Click **New test set** and write questions with a **reference answer** and optional **keywords**, or split a test set
off a dataset (those examples are then left out of training). *Edit questions* changes a test set later.

## Running a test

Choose what to compare:

- **Trained models (LoRA)** – one or more trainings of the same base model. They are tested with one model load,
  switching adapters, which is fast.
- **Include the base model** – the untrained model, for comparison. Recommended.
- **Connected models** – any model from *Settings › Models*, for example the Ollama export of your training, or a
  larger model as a yardstick.
- **Judge** – optionally, the active chat model scores every answer from 1 to 10.

Press **Start test**.

## Reading the results

| Column | Meaning |
|---|---|
| **Match** | Word overlap with the reference answer (token F1) |
| **ROUGE-L** | Longest common word sequence with the reference |
| **Keywords** | Share of the keywords that appear in the answer |
| **Ref. perplexity** | How surprised the model is by the reference answer – lower is better (local models only) |
| **Change** | How different the answer is from the base model's |
| **Length**, **Time** | Average answer length and time |
| **vs. base** | Wins / losses / ties against the base model per question |

In the example, *pump-assistant* matches the references 91 % against the base model's 20 %, hits every keyword and
wins all six questions. Below the table each question is listed with the answers side by side; words that are new
compared with the base model are highlighted green, dropped words are struck through:

[[fig:lora-eval-run|Question-by-question comparison of the base model and *pump-assistant*.]]

!!! tip "Trust the comparison, not one number"
    Automatic scores reward word overlap. Read a few answers yourself, and use the judge for open-ended questions.

# Insight

**Insight** shows a model's structure from the headers of its files – without downloading its weights. Enter a
Hugging Face ID, a GGUF file, an Ollama model, a local folder or one of your trainings, and press **Analyze**.

[[fig:lora-insight-model|Insight for *Qwen/Qwen3-1.7B*: architecture, size, the share of each component, and the layers.]]

| Tab | Shows |
|---|---|
| **Layers** | Every layer by component – attention, MLP, experts of mixture-of-experts models and more – coloured by component or by quantization. Click a layer to see its tensors. |
| **Quantization** | Bits per weight, and the file size of other quantizations with a *fits* badge for your GPU. |
| **Memory** | Memory for the weights plus the KV cache at a chosen context length, with llama.cpp settings for offloading experts to the CPU. |
| **LoRA change** | For a training: how much each layer and module changed, the singular-value spectrum, and a comparison of two trainings. |
| **Vector space** | A knowledge base's embeddings in 2-D; see the *Flintbox RAG User Manual*. |

### Example: will a model fit?

Analyze `Qwen/Qwen3-14B`, open **Memory**, set the context to 16 384 tokens and the KV cache to *q8_0*. The total
shows whether it fits in 6 GB, and how much would run from system memory.

# Model inspector

The **Inspector** shows what happens inside a model while it reads a sentence.

[[fig:lora-inspector|The Inspector before a model is chosen. *GGUF file…* and *Model folder…* open any model.]]

- **Live view.** Type a sentence and press *Run*. For each layer you see which neurons react to which token (a heat
  map), and for each token the three tokens the model expected next.
- **Attention.** For attention layers, one small map per head showing which earlier tokens each token reads, with a
  guess of the head's role (*previous token*, *first token*, *broad context*…).
- **Weights.** Any weight matrix as a heat map with statistics and a histogram – also of GGUF files of very large models,
  because only the matrix you look at is read.

The Inspector runs on the CPU in the training environment, so it never disturbs a training on the GPU. Its live view
handles models up to about 9B parameters; the weight view handles any size.

# Finding models

The **Models** page searches Hugging Face. It is the same page as in Flintbox; see the *Flintbox User Manual*.

[[fig:lora-hub|Searching for Qwen3 models, sorted by downloads. The badges compare each model with your hardware.]]

For training you need the **original** (safetensors) version of a model; GGUF files are for running models, not for
training them. The base-model list of *Quick LoRA* already shows only trainable models.

## Sizing guide

Rough limits for QLoRA training (batch 1, sequence 1024–2048):

| Video memory | Largest base model |
|---|---|
| 6 GB | about 4B parameters |
| 8 GB | about 7–8B |
| 12 GB | about 13–14B |
| 24 GB | about 32B |

Mixture-of-experts models are trained at their **total** size: a 35B-A3B model does not fit a consumer card for
training. Train a dense 1–4B relative instead.

# Troubleshooting

| Symptom | Cause and solution |
|---|---|
| *Training environment not installed* | Install it on the *Training* page (about 6 GB). |
| *CUDA out of memory* | Choose a smaller base model, keep 4-bit on, lower the max. sequence to 1024, or close other programs using the GPU. |
| Training is very slow | The model does not fit and Windows uses system memory. Use a smaller model or shorter sequences. |
| The loss does not fall | Learning rate too low or data too varied; try *Thorough*, or check the dataset with *Preview*. |
| The trained model repeats itself or rambles | Overfitting or too high LoRA rank on little data. Fewer epochs, more examples. |
| *GGUF export failed* | Check disk space; repeat with *My models* › **Export GGUF**. |
| A gated model cannot be downloaded | Accept its licence on Hugging Face and set `HF_TOKEN` in *Settings › Keys*. |

Each training writes a log (shown under the loss curve) and its files in its folder, which **Open** shows in
Explorer.

# Glossary

| Term | Meaning |
|---|---|
| **Adapter** | The small set of weights LoRA trains; it is added to the frozen base model. |
| **Base model** | The existing model that is fine-tuned. |
| **Epoch** | One pass through the whole dataset. |
| **Learning rate** | How big each training step is. |
| **Loss** | How wrong the model is on the training examples; training lowers it. |
| **LoRA rank (r)** | The capacity of the adapter. |
| **Overfitting** | Memorising the training examples instead of learning from them. |
| **QLoRA** | LoRA with the base model loaded in 4-bit precision. |
| **Quantization** | Storing weights with fewer bits (Q4_K_M ≈ 4.8 bits) so the model is smaller and faster. |
| **VRAM** | The memory of the graphics card. |
