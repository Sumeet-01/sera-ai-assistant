"""Export a curated fine-tuning dataset from stored memories (spec §33).

Usage (from repo root):
    backend/.venv/bin/python scripts/export_finetune_dataset.py [--out DIR]

Reads active memory_facts from Postgres, builds the filtered/deduped/
split dataset via backend.memory.dataset, and writes train.jsonl +
eval.jsonl + stats.json. Training itself is NOT performed.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))


async def _fetch_rows(user_id: str | None) -> list[dict]:
    from backend.core.postgres import get_db
    db = await get_db()
    if user_id:
        from backend.utils.security import parse_uuid
        return await db.fetch(
            "SELECT content, category, confirmation_status, confidence FROM memory_facts "
            "WHERE user_id=$1 AND active_status='active' ORDER BY created_at",
            parse_uuid(user_id))
    return await db.fetch(
        "SELECT content, category, confirmation_status, confidence FROM memory_facts "
        "WHERE active_status='active' ORDER BY created_at LIMIT 5000")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/finetune_dataset")
    ap.add_argument("--user-id", default=None)
    args = ap.parse_args()

    from backend.memory.dataset import build_dataset
    rows = asyncio.run(_fetch_rows(args.user_id))
    ds = build_dataset(rows)
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for name, split in (("train.jsonl", ds["train"]), ("eval.jsonl", ds["eval"])):
        (out / name).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in split))
    (out / "stats.json").write_text(json.dumps(ds["stats"], indent=2))
    print(json.dumps(ds["stats"], indent=2))


if __name__ == "__main__":
    main()
