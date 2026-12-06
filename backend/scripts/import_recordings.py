#!/usr/bin/env python3
"""Turn voice recordings (WAV, MP3, M4A) into IVR clips: 8 kHz, mono, 16-bit, loudness-normalised. Owner: Darshan.

Name each file after the clip it replaces: ask_qty.m4a, crop_ragi.mp3, bye.wav ... (the id is the file name without extension).
Files go to audio/<lang>/<clip_id>.wav. The recording's .sha is set to the current prompt text so prewarm_audio.py will NOT
overwrite a human recording with synthetic speech (it only regenerates a clip if its text in prompts.yaml changes later).

  python backend/scripts/import_recordings.py --lang kn --dir recordings/kn --dry-run
  python backend/scripts/import_recordings.py --lang kn --dir recordings/kn

Needs ffmpeg on PATH (the same tool prewarm_audio.py uses).
"""
from __future__ import annotations

import argparse
import shutil
import sys
import tempfile
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import prewarm_audio as pw  # noqa: E402

EXTS = {".wav", ".mp3", ".m4a"}


def plan(directory: Path, prompts: dict) -> tuple[list[tuple[str, Path]], list[Path], list[str]]:
    """(clips to import [(id, file)], files whose name is not a clip id, clip ids in prompts with no recording)."""
    files = sorted(p for p in directory.iterdir() if p.is_file() and p.suffix.lower() in EXTS)
    ok, unknown, seen = [], [], set()
    for f in files:
        if f.stem in prompts and f.stem not in seen:
            ok.append((f.stem, f))
            seen.add(f.stem)
        else:
            unknown.append(f)
    return ok, unknown, [c for c in prompts if c not in seen]


def import_one(clip_id: str, src: Path, lang: str, prompts: dict, voice: str) -> None:
    pw.ffmpeg_convert(src, pw.wav_path(lang, clip_id))
    text = (prompts[clip_id].get(lang) or "").strip()
    pw.atomic_write_text(pw.sha_path(lang, clip_id), pw.compute_sha(lang, voice, text))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lang", required=True, help="kn, hi or en")
    ap.add_argument("--dir", required=True, type=Path, help="folder with the recordings")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)

    if not a.dir.is_dir():
        print(f"ERROR: {a.dir} is not a folder")
        return 1
    prompts = yaml.safe_load(pw.PROMPTS_YAML.read_text(encoding="utf-8"))
    ok, unknown, missing = plan(a.dir, prompts)
    voice = pw.VOICE_MAP.get(a.lang, a.lang)
    for f in unknown:
        print(f"  skipped (not a clip id): {f.name}")
    if not a.dry_run and ok and shutil.which("ffmpeg") is None:
        print("ERROR: ffmpeg is not installed or not on PATH (needed to convert recordings)")
        return 1
    done = failed = 0
    for cid, f in ok:
        if a.dry_run:
            print(f"  would import {f.name} -> audio/{a.lang}/{cid}.wav")
            continue
        try:
            import_one(cid, f, a.lang, prompts, voice)
            done += 1
        except Exception as e:                                   # one bad file must not stop the rest
            failed += 1
            print(f"  FAILED {f.name}: {e}")
    print(f"{len(ok)} recording(s) matched, {done} imported, {failed} failed, {len(unknown)} skipped; "
          f"{len(missing)} clip(s) in prompts.yaml still have no recording")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
