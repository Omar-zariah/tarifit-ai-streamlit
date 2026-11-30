"""Produce side-by-side base/custom chatbot replies for native-speaker review."""
import argparse
import csv
import json
from pathlib import Path
import requests

API = "http://127.0.0.1:11434/api/chat"


def ask(model: str, prompt: str) -> str:
    try:
        response = requests.post(API, json={
            "model": model, "stream": False,
            "messages": [
                {"role": "system", "content": "For Tarifit, use Latin characters. If uncertain, say so."},
                {"role": "user", "content": prompt}
            ],
        }, timeout=180)
        response.raise_for_status()
        return response.json().get("message", {}).get("content", "")
    except requests.RequestException as exc:
        return f"ERROR: {exc}"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, default=Path("data/valid.jsonl"))
    parser.add_argument("--output", type=Path, default=Path("data/comparison.csv"))
    parser.add_argument("--base", default="qwen3.5:2b")
    parser.add_argument("--custom", default="tarifit-ai")
    options = parser.parse_args()
    if not options.input.exists():
        raise SystemExit("Validation set is missing. Run python prepare.py first.")
    with options.input.open(encoding="utf-8") as f:
        records = [json.loads(line) for line in f if line.strip()]
    if not records:
        raise SystemExit("Validation set is empty. Gather at least 10 verified examples first.")
    options.output.parent.mkdir(exist_ok=True, parents=True)
    with options.output.open("w", encoding="utf-8-sig", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=[
            "prompt", "reference_answer", "base_answer", "custom_answer",
            "base_native_score_0_3", "custom_native_score_0_3", "reviewer_notes"
        ])
        writer.writeheader()
        for row in records:
            messages = row["messages"]
            prompt = next(x["content"] for x in messages if x["role"] == "user")
            target = next(x["content"] for x in messages if x["role"] == "assistant")
            writer.writerow({"prompt": prompt, "reference_answer": target,
                "base_answer": ask(options.base, prompt),
                "custom_answer": ask(options.custom, prompt),
                "base_native_score_0_3": "", "custom_native_score_0_3": "", "reviewer_notes": ""})
    print(f"Created {options.output}; have native speakers rate each answer. Scores are not automatic.")

if __name__ == "__main__":
    main()
