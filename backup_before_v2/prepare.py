"""Validate consented, speaker-reviewed examples and build SFT chat datasets."""
from __future__ import annotations
import argparse
import json
import random
import re
import unicodedata
from pathlib import Path

SYSTEM = (
    "You are a helpful assistant specializing in Tarifit (Riffian Amazigh). "
    "For Tarifit use Latin letters. Be natural, respect the requested dialect, "
    "and acknowledge uncertainty rather than inventing forms."
)


def normalize_space(value: str) -> str:
    value = unicodedata.normalize("NFC", value)
    return re.sub(r"\s+", " ", value).strip()


def load_reviewed(path: Path) -> tuple[list[dict], int]:
    accepted = []
    skipped = 0
    seen = set()
    if not path.exists():
        return accepted, skipped
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON on line {number}: {exc}") from exc
        if not isinstance(row, dict):
            raise ValueError(f"Expected an object on line {number}")
        instruction = normalize_space(str(row.get("instruction", "")))
        response = normalize_space(str(row.get("response", "")))
        # Conservative: only use explicitly approved, consented examples.
        if not (instruction and response and row.get("reviewed") is True and row.get("consent") is True):
            skipped += 1
            continue
        key = (instruction.casefold(), response.casefold())
        if key in seen:
            skipped += 1
            continue
        seen.add(key)
        dialect = normalize_space(str(row.get("dialect", "unspecified")))
        accepted.append({
            "messages": [
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": f"{instruction}\n[Dialect: {dialect}]"},
                {"role": "assistant", "content": response},
            ]
        })
    return accepted, skipped


def save_jsonl(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as file:
        for row in records:
            file.write(json.dumps(row, ensure_ascii=False) + "\n")


def prepare(input_file: Path, output_dir: Path, seed: int = 42) -> dict:
    records, skipped = load_reviewed(input_file)
    rng = random.Random(seed)
    rng.shuffle(records)
    # Keep an independent validation split for realistic evaluation.
    valid_size = max(1, round(0.1 * len(records))) if len(records) >= 10 else 0
    valid = records[:valid_size]
    train = records[valid_size:]
    save_jsonl(output_dir / "train.jsonl", train)
    save_jsonl(output_dir / "valid.jsonl", valid)
    return {"train": len(train), "valid": len(valid), "skipped": skipped}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Prepare validated Tarifit training examples")
    parser.add_argument("--input", type=Path, default=Path("data/reviewed_examples.jsonl"))
    parser.add_argument("--output", type=Path, default=Path("data"))
    args = parser.parse_args()
    print(json.dumps(prepare(args.input, args.output), indent=2))
