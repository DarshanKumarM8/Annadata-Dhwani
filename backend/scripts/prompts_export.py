#!/usr/bin/env python3
"""Export every IVR prompt to a CSV a native speaker can review in Excel or Google Sheets. Owner: Darshan.

Columns: id, english, kannada, hindi, usage, reviewed
  usage     the call states that play this clip (so the reviewer knows the context)
  reviewed  yes / no. The reviewer sets "yes" once the Kannada and Hindi are right.

  python backend/scripts/prompts_export.py                                  # writes prompts_review.csv
  python backend/scripts/prompts_export.py --only-unreviewed --out todo.csv

Send the CSV, get it back, then: python backend/scripts/prompts_import.py --csv <file> --regenerate
"""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

import yaml

BACKEND = Path(__file__).resolve().parents[1]
PROMPTS = BACKEND / "prompts.yaml"
LANGS = (("english", "en"), ("kannada", "kn"), ("hindi", "hi"))
COLUMNS = ["id", "english", "kannada", "hindi", "usage", "reviewed"]

# clips that are played in front of a state's own prompt, or at the end of a call, not by clips_for()
EXTRA_USAGE = {"bad_input": "any state (wrong key)", "welcome_back": "resumed call", "already_listed": "MAIN, FINAL (crop already listed)",
               "bye": "BYE", "offer_rejected": "BYE", "offer_closed": "BYE", "withdrawn": "WITHDRAW_CONFIRM (done)",
               "withdraw_locked": "WITHDRAW_CONFIRM (refused)", "withdraw_gone": "WITHDRAW_CONFIRM (lot gone)",
               "nothing_to_withdraw": "MAIN (3 with nothing listed)"}


def load_prompts(path: Path = PROMPTS) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def usage_map() -> dict[str, str]:
    """clip id -> comma-separated states, found by asking the flows what each state plays (numbers and crop names by pattern)."""
    sys.path.insert(0, str(BACKEND))
    from app.engine import flows
    sample = {"lang": "en", "data": {
        "rows": [{"crop": "ragi", "qty": 5, "state": st, "price": 3000, "live": True} for st in ("WAITING", "OFFER", "SOLD", "EXPIRED")],
        "lots": [{"id": "x", "crop": "ragi", "qty": 5}], "wd": {"id": "x", "crop": "ragi", "qty": 5},
        "menu": ["ragi", "maize", "tur", "jowar"], "page": 0, "crop": "ragi", "qty": 5, "price": 3000, "code": 1234, "verbal_code": "07",
        "floor": {"modal_price": 3000, "afpp": 2900}, "offer": {"price": 3000, "qty": 5, "crop": "ragi", "ask": 3100}}}
    out: dict[str, list[str]] = {}
    states = list(flows.SPEC) + sorted(flows.TERMINAL | {"BYE"})
    for st in states:
        variants = [{}, {"page": 1}, {"page": 3}, {"offer_rejected": True}, {"offer_closed": True}]
        for v in variants:
            s = {"lang": "en", "data": {**sample["data"], **v}}
            try:
                clips = flows.clips_for(st, s)
            except Exception:
                continue
            for c in clips:
                if c.startswith("kn:") or c.startswith("hi:") or c.startswith("en:"):
                    c = c.split(":", 1)[1]
                if st not in out.setdefault(c, []):
                    out[c].append(st)
    return {k: ", ".join(v) for k, v in out.items()}


def rows(prompts: dict, only_unreviewed: bool = False) -> list[dict]:
    use = usage_map()
    out = []
    for cid, p in prompts.items():
        if only_unreviewed and p.get("reviewed"):
            continue
        out.append({"id": cid, **{col: (p.get(code) or "").replace("\r", "").strip() for col, code in LANGS},
                    "usage": use.get(cid) or EXTRA_USAGE.get(cid, ""), "reviewed": "yes" if p.get("reviewed") else "no"})
    return out


def write_csv(path: Path, data: list[dict]) -> None:
    with open(path, "w", newline="", encoding="utf-8-sig") as f:        # BOM so Excel opens Kannada and Hindi correctly
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(data)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=Path("prompts_review.csv"))
    ap.add_argument("--prompts", type=Path, default=PROMPTS)
    ap.add_argument("--only-unreviewed", action="store_true")
    a = ap.parse_args(argv)
    data = rows(load_prompts(a.prompts), a.only_unreviewed)
    write_csv(a.out, data)
    todo = sum(1 for r in data if r["reviewed"] == "no")
    print(f"wrote {len(data)} prompts to {a.out} ({todo} not yet reviewed)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
