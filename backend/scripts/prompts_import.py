#!/usr/bin/env python3
"""Bring a reviewed prompts CSV (from prompts_export.py) back into backend/prompts.yaml. Owner: Darshan.

* Only clips already in prompts.yaml can be edited: an unknown id is an error (a typo must not create a clip that nothing plays).
* An empty cell never deletes text.
* A changed text with no `reviewed` value is marked not reviewed; an unchanged text keeps its flag; yes/no in the column wins.
* --regenerate runs prewarm_audio.py for ONLY the clips and languages whose text changed (needs edge-tts and ffmpeg).

  python backend/scripts/prompts_import.py --csv prompts_review.csv --dry-run
  python backend/scripts/prompts_import.py --csv prompts_review.csv --regenerate
"""
from __future__ import annotations

import argparse
import csv
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

BACKEND = Path(__file__).resolve().parents[1]
PROMPTS = BACKEND / "prompts.yaml"
LANGCOL = {"english": "en", "kannada": "kn", "hindi": "hi"}
YES = {"yes", "y", "true", "1", "reviewed", "ok"}
NO = {"no", "n", "false", "0"}


def norm(t: str) -> str:
    return " ".join((t or "").replace("\r", " ").replace("\n", " ").split())


def read_csv(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        r = csv.DictReader(f)
        missing = {"id"} - {(c or "").strip().lower() for c in (r.fieldnames or [])}
        if missing:
            raise SystemExit(f"{path}: no 'id' column. Export one with prompts_export.py")
        return [{(k or "").strip().lower(): (v or "") for k, v in row.items()} for row in r]


def apply(prompts: dict, rows: list[dict]) -> dict:
    """Edit `prompts` in place. Returns {changed: {id: [langs]}, flag_changed: [ids], unknown: [ids], bad_flag: [(id, value)]}."""
    unknown, bad_flag, flag_changed = [], [], []
    changed: dict[str, list[str]] = {}
    for row in rows:
        cid = (row.get("id") or "").strip()
        if not cid:
            continue
        p = prompts.get(cid)
        if p is None:
            unknown.append(cid)
            continue
        for col, code in LANGCOL.items():
            new = norm(row.get(col, ""))
            if new and new != norm(p.get(code, "")):
                p[code] = new
                changed.setdefault(cid, []).append(code)
        flag = (row.get("reviewed") or "").strip().lower()
        if flag in YES:
            want = True
        elif flag in NO:
            want = False
        elif flag == "":
            want = None
        else:
            bad_flag.append((cid, row.get("reviewed")))
            want = None
        if want is None:
            want = False if cid in changed else bool(p.get("reviewed"))
        if want != bool(p.get("reviewed")):
            flag_changed.append(cid)
        p["reviewed"] = want
    return {"changed": changed, "flag_changed": flag_changed, "unknown": unknown, "bad_flag": bad_flag}


def dump(prompts: dict, path: Path) -> None:
    text = yaml.safe_dump(prompts, allow_unicode=True, sort_keys=False)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, path)


def regenerate(changed: dict[str, list[str]]) -> int:
    """Re-synthesise only the changed clips (one prewarm_audio.py run per clip, only its changed languages)."""
    script = Path(__file__).with_name("prewarm_audio.py")
    failed = 0
    for cid, langs in changed.items():
        r = subprocess.run([sys.executable, str(script), "--langs", ",".join(langs), "--only", cid])
        failed += r.returncode != 0
    return failed


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--csv", required=True, type=Path)
    ap.add_argument("--prompts", type=Path, default=PROMPTS)
    ap.add_argument("--dry-run", action="store_true", help="show what would change, write nothing")
    ap.add_argument("--regenerate", action="store_true", help="re-synthesise the changed clips after saving")
    a = ap.parse_args(argv)

    prompts = yaml.safe_load(a.prompts.read_text(encoding="utf-8")) or {}
    res = apply(prompts, read_csv(a.csv))
    for cid in res["unknown"]:
        print(f"  ERROR unknown clip id: {cid}")
    for cid, v in res["bad_flag"]:
        print(f"  WARNING {cid}: reviewed={v!r} is not yes/no, flag left as it was")
    for cid, langs in res["changed"].items():
        print(f"  text changed: {cid} ({', '.join(langs)})")
    for cid in res["flag_changed"]:
        print(f"  reviewed flag: {cid} -> {'yes' if prompts[cid]['reviewed'] else 'no'}")
    if res["unknown"]:
        print("nothing written: fix the ids above (a typo would create a clip nobody plays)")
        return 1
    print(f"{len(res['changed'])} clip(s) with new text, {len(res['flag_changed'])} flag change(s)")
    if a.dry_run:
        print("(dry run: nothing written)")
        return 0
    dump(prompts, a.prompts)
    if a.regenerate and res["changed"]:
        return 1 if regenerate(res["changed"]) else 0
    if res["changed"]:
        print("audio not regenerated: run again with --regenerate, or: python backend/scripts/prewarm_audio.py --langs kn,hi,en")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
