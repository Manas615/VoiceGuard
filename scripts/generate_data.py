from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    path = ROOT / "data" / "samples" / "events.jsonl"
    path.write_text("", encoding="utf-8")
    print(
        "Initialized empty synthetic sample file. Populate using generated, non-PII data before evaluation."
    )
