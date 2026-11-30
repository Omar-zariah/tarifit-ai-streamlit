# Tarifit AI starter — Windows + Ollama

**What it does:** runs a local Tarifit-focused chatbot, optionally injects reviewed example pairs as references, lets a native speaker collect new original examples, prepares training and validation JSONL, and includes an optional Unsloth LoRA training script for Colab.

**What it does NOT do:** provide a fully trained native-quality Tarifit model. A system prompt and example retrieval are not weight training. Never trust model output without review.

## Step 1 — Run model locally

Install Ollama from https://ollama.com/download if not already installed.
Open PowerShell in this folder:

```powershell
ollama pull qwen3.5:2b
ollama create tarifit-ai -f Modelfile
ollama run tarifit-ai
```

Stop the CLI with Ctrl+C. Ollama normally remains active as a background app on Windows.

## Step 2 — Run web chatbot

Install Python 3.11 or newer from https://www.python.org/downloads/ (select "Add python.exe to PATH"). In PowerShell in the project folder:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
streamlit run app.py
```

If PowerShell disallows activating scripts, use the venv interpreter directly:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m streamlit run app.py
```

The browser should open at http://localhost:8501 . The Ollama backend is http://127.0.0.1:11434 .

## Step 3 — Collect trustworthy Tarifit examples

Use the "Contribute a correction" tab. Enter an instruction/question and the **verified** correct Latin-script Tarifit answer. Check both speaker review and permission. The app writes entries to `data/reviewed_examples.jsonl`.

Example record structure (the placeholder below is NOT a valid data example):

```json
{"instruction":"<source sentence or question>","response":"<speaker-verified Tarifit response>","dialect":"Nador","reviewed":true,"consent":true,"source":"original_with_permission"}
```

Record the variant, spelling scheme, and contributor consent. Accept real variation: don't mechanically normalize `3`, `7`, digraphs or native-script transliterations without review. Avoid private names, addresses, chat logs without opt-in, and copyrighted books without permission.

The app does **not** train itself on chats. Only checked examples are saved, and reviewed examples might be included as reference context in future chats.

## Step 4 — Prepare data

In PowerShell:

```powershell
.\.venv\Scripts\python.exe prepare.py
```

Writes `data/train.jsonl` and `data/valid.jsonl`. Uses Unicode NFC, whitespace cleanup, consent checks, exact duplicate elimination, and a 90/10 randomized split from 10 examples upward. Below 10, all examples are training; that is not adequate for evaluating a model.

## Step 5 — Fine-tune in Google Colab

Because an RTX 3050 laptop GPU with 4GB VRAM is below the approximate 5GB VRAM requirement listed for Qwen3.5-2B 16-bit LoRA, use a Colab GPU for training. Free GPU access is not guaranteed.

1. Visit https://colab.research.google.com/ and start a notebook with GPU selected.
2. Follow the official notebook / docs for 2B: https://unsloth.ai/docs/models/qwen3.5/fine-tune
3. In Colab, install current packages: `!pip install -U unsloth datasets trl` (restart kernel if requested; Qwen3.5 requires transformers v5 per upstream docs).
4. Upload `train_colab.py` and the training file, keeping its relative path `data/train.jsonl`.
5. Run `!python train_colab.py` in Colab. A tiny dataset is for smoke tests only; serious dialect competence requires much more data and careful evaluation.
6. The adapter is written to `tarifit-lora/`. Save it outside ephemeral Colab storage.
7. After testing, optionally export to GGUF via Unsloth and load the `.gguf` using a new Ollama Modelfile: `FROM ./your-export.gguf`.

**If the tutorial fails due to changing package versions:** follow the official Qwen3.5 notebook linked above and adapt its dataset cells. The local starter is directly usable; model training is a template that requires compatible Colab hardware and may need API adjustments.

## Public data sources (optional; review licensing first)

- https://huggingface.co/datasets/jamalinu/tarifit-spanish-public-services (Latin-script Tarifit, limited public service parallel data; CC BY-NC 4.0, not for commercial training without permission)
- https://huggingface.co/datasets/jamalinu/tarifit-verb-conjugations (verify dataset card and license yourself)
- https://huggingface.co/datasets/jamalinu/amazigh-berber-nlp (verify metadata and language variety)

Different Amazigh varieties are not direct replacements for Riffian Tarifit. Avoid relying on machine-generated pseudo-Tarifit examples as ground truth. Get native-speaker validation.

## Evaluation

Keep a private test set of at least 100 messages not used for training or retrieval. Compare base vs tuned model using native-speaking reviewers: correctness, dialect fit, Latin spelling consistency, code-switching, and refusal to fabricate uncertain translations. Include different age groups and regions.

## Monetization / publishing

Check the model and data licenses independently. This project contains no third-party corpus data. For a commercial model, collect original examples with consent and licensed material permitting commercial use.

## Step 6 — Compare answers with native reviewers

```powershell
.\.venv\Scripts\python.exe evaluate.py
```

This creates `data/comparison.csv` with side-by-side answers from the original base model and the custom prompt model. Have native speakers assign scores (0 = unusable, 1 = mostly incorrect, 2 = understandable with mistakes, 3 = natural and correct). The validation data is not used as example context here. After fine-tuning, update `--custom` to your new Ollama model name and compare again.

## Colab helper

Open `tarifit_train_colab.ipynb` in https://colab.research.google.com/, choose a GPU runtime, follow the cells, and upload `train_colab.py` and `data/train.jsonl` when prompted (you may select both files at once). Save the resulting adapter before the Colab session ends. Training has not been tested on a live Colab GPU in this package; use the official Unsloth notebook if APIs shift.
