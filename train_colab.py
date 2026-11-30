"""Run in Google Colab AFTER installing current Unsloth and uploading data/*.jsonl.

Requires a compatible CUDA GPU. Uses 16-bit LoRA, not 4-bit QLoRA,
following Unsloth's Qwen3.5 guidance current in November 2026.
Check https://unsloth.ai/docs/models/qwen3.5/fine-tune for updates.
"""
from pathlib import Path
from datasets import load_dataset
from unsloth import FastLanguageModel
from trl import SFTConfig, SFTTrainer

MODEL_ID = "unsloth/Qwen3.5-2B"
MAX_SEQUENCE_LENGTH = 1024
train_path = Path("data/train.jsonl")
if not train_path.exists():
    raise SystemExit("Upload your data/train.jsonl before running this script.")

model, tokenizer = FastLanguageModel.from_pretrained(
    model_name=MODEL_ID,
    max_seq_length=MAX_SEQUENCE_LENGTH,
    load_in_4bit=False,
    load_in_16bit=True,
    full_finetuning=False,
)
model = FastLanguageModel.get_peft_model(
    model,
    r=16,
    target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
    lora_alpha=16,
    lora_dropout=0,
    bias="none",
    use_gradient_checkpointing="unsloth",
    random_state=3407,
    max_seq_length=MAX_SEQUENCE_LENGTH,
)

dataset = load_dataset("json", data_files={"train": str(train_path)}, split="train")
if len(dataset) < 20:
    raise SystemExit("Need at least 20 approved training examples for a minimal smoke test. Aim for many more.")

def format_record(row):
    return {"text": tokenizer.apply_chat_template(row["messages"], tokenize=False, add_generation_prompt=False)}

dataset = dataset.map(format_record, remove_columns=dataset.column_names)
trainer = SFTTrainer(
    model=model,
    train_dataset=dataset,
    tokenizer=tokenizer,
    args=SFTConfig(
        dataset_text_field="text",
        max_seq_length=MAX_SEQUENCE_LENGTH,
        per_device_train_batch_size=1,
        gradient_accumulation_steps=4,
        num_train_epochs=2,
        warmup_steps=5,
        learning_rate=1e-4,
        logging_steps=10,
        output_dir="outputs_tarifit",
        optim="adamw_8bit",
        seed=3407,
        dataset_num_proc=1,
    ),
)
trainer.train()
model.save_pretrained("tarifit-lora")
tokenizer.save_pretrained("tarifit-lora")
print("Saved LoRA adapter in tarifit-lora/. Export to GGUF after evaluation if desired.")
# Optional (can take time and need additional storage):
# model.save_pretrained_gguf("tarifit-gguf", tokenizer, quantization_method="q4_k_m")
