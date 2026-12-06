"""D2.4: prompt review pipeline (export, import) and recording import. No network, no ffmpeg (conversion is faked)."""
import csv
import shutil
import sys
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import import_recordings as ir  # noqa: E402
import prewarm_audio as pw  # noqa: E402
import prompts_export as pe  # noqa: E402
import prompts_import as pi  # noqa: E402

PROMPTS = {"welcome": {"en": "Welcome.", "kn": "ಸ್ವಾಗತ.", "hi": "स्वागत है।", "reviewed": True},
           "bye": {"en": "Goodbye.", "reviewed": False},
           "ask_qty": {"en": "How many quintals?", "kn": "ಎಷ್ಟು ಕ್ವಿಂಟಲ್?", "reviewed": False}}


@pytest.fixture
def yml(tmp_path):
    p = tmp_path / "prompts.yaml"
    p.write_text(yaml.safe_dump(PROMPTS, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return p


def test_export_has_every_prompt_with_usage_and_review_flag(tmp_path):
    out = tmp_path / "r.csv"
    assert pe.main(["--out", str(out)]) == 0
    with open(out, encoding="utf-8-sig", newline="") as f:
        rows = {r["id"]: r for r in csv.DictReader(f)}
    real = yaml.safe_load(pe.PROMPTS.read_text(encoding="utf-8"))
    assert set(rows) == set(real) and list(next(iter(rows.values()))) == pe.COLUMNS
    assert "STATUS" in rows["st_waiting"]["usage"] and "WITHDRAW_PICK" in rows["back_key_0"]["usage"]
    assert rows["bad_input"]["usage"] and rows["welcome"]["reviewed"] == "yes" and rows["main_menu_v2"]["reviewed"] == "no"
    assert rows["crop_menu_intro"]["kannada"].startswith("ಇಂದು")                 # Kannada survives the round trip
    todo = tmp_path / "t.csv"
    pe.main(["--out", str(todo), "--only-unreviewed"])
    with open(todo, encoding="utf-8-sig", newline="") as f:
        assert all(r["reviewed"] == "no" for r in csv.DictReader(f))


def _csv(path, rows):
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=pe.COLUMNS)
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, "") for c in pe.COLUMNS})
    return path


def test_import_changes_only_edited_text_and_tracks_the_flag(tmp_path, yml):
    c = _csv(tmp_path / "in.csv", [
        {"id": "welcome", "english": "Welcome.", "kannada": "ಸ್ವಾಗತ.", "hindi": "स्वागत है।", "reviewed": "yes"},     # nothing changed
        {"id": "bye", "english": "Goodbye.", "kannada": "ವಿದಾಯ.", "hindi": "अलविदा।", "reviewed": ""},                # new kn + hi, no flag
        {"id": "ask_qty", "english": "How many quintals?", "kannada": "ಎಷ್ಟು ಕ್ವಿಂಟಲ್?", "hindi": "", "reviewed": "yes"}])  # only the flag
    assert pi.main(["--csv", str(c), "--prompts", str(yml)]) == 0
    got = yaml.safe_load(yml.read_text(encoding="utf-8"))
    assert got["welcome"] == PROMPTS["welcome"]
    assert got["bye"] == {"en": "Goodbye.", "kn": "ವಿದಾಯ.", "hi": "अलविदा।", "reviewed": False}        # changed text without a flag: not reviewed
    assert got["ask_qty"]["reviewed"] is True and "hi" not in got["ask_qty"]                            # empty cell never deletes or adds


def test_changed_text_of_a_reviewed_clip_loses_its_reviewed_flag(tmp_path, yml):
    c = _csv(tmp_path / "in.csv", [{"id": "welcome", "english": "Hello and welcome.", "kannada": "ಸ್ವಾಗತ.", "hindi": "स्वागत है।"}])
    res = pi.apply(prompts := yaml.safe_load(yml.read_text(encoding="utf-8")), pi.read_csv(c))
    assert res["changed"] == {"welcome": ["en"]} and prompts["welcome"]["reviewed"] is False


def test_unknown_id_stops_everything_and_dry_run_writes_nothing(tmp_path, yml, capsys):
    before = yml.read_text(encoding="utf-8")
    c = _csv(tmp_path / "in.csv", [{"id": "bye", "english": "See you.", "reviewed": "yes"}, {"id": "byee", "english": "x"}])
    assert pi.main(["--csv", str(c), "--prompts", str(yml)]) == 1
    assert "unknown clip id: byee" in capsys.readouterr().out and yml.read_text(encoding="utf-8") == before
    c = _csv(tmp_path / "ok.csv", [{"id": "bye", "english": "See you."}])
    assert pi.main(["--csv", str(c), "--prompts", str(yml), "--dry-run"]) == 0
    assert yml.read_text(encoding="utf-8") == before


def test_regenerate_runs_prewarm_only_for_the_changed_clip_and_language(tmp_path, yml, monkeypatch):
    calls = []
    monkeypatch.setattr(pi.subprocess, "run", lambda cmd, **k: calls.append(cmd) or type("R", (), {"returncode": 0})())
    c = _csv(tmp_path / "in.csv", [{"id": "welcome", "english": "Welcome.", "kannada": "ಹೊಸ ಸ್ವಾಗತ.", "hindi": "स्वागत है।"},
                                   {"id": "bye", "english": "Goodbye."}])
    assert pi.main(["--csv", str(c), "--prompts", str(yml), "--regenerate"]) == 0
    assert len(calls) == 1 and calls[0][-4:] == ["--langs", "kn", "--only", "welcome"]


def test_import_blank_bom_and_whitespace_are_tolerated(tmp_path, yml):
    c = tmp_path / "in.csv"
    c.write_text("\ufeffID, English ,Kannada\nbye,\"  See   you\r\nsoon \",\n", encoding="utf-8")
    prompts = yaml.safe_load(yml.read_text(encoding="utf-8"))
    pi.apply(prompts, pi.read_csv(c))
    assert prompts["bye"]["en"] == "See you soon"


def test_recordings_plan_and_import_with_a_fake_ffmpeg(tmp_path, monkeypatch):
    rec, audio = tmp_path / "rec", tmp_path / "audio"
    rec.mkdir()
    for n in ("welcome.wav", "bye.MP3", "ask_qty.m4a", "notes.txt", "typo_clip.wav"):
        (rec / n).write_bytes(b"RIFFfake")
    prompts = dict(PROMPTS)
    ok, unknown, missing = ir.plan(rec, prompts)
    assert [c for c, _ in ok] == ["ask_qty", "bye", "welcome"] and [f.name for f in unknown] == ["typo_clip.wav"] and missing == []

    monkeypatch.setattr(pw, "AUDIO_ROOT", audio)
    monkeypatch.setattr(pw, "ffmpeg_convert", lambda src, dest: (dest.parent.mkdir(parents=True, exist_ok=True), shutil.copy(src, dest)))
    ir.import_one("welcome", rec / "welcome.wav", "kn", prompts, "kn-IN-SapnaNeural")
    assert (audio / "kn" / "welcome.wav").exists()
    # the stored sha equals what prewarm would compute, so a human recording is not overwritten by synthetic speech
    assert (audio / "kn" / "welcome.sha").read_text() == pw.compute_sha("kn", "kn-IN-SapnaNeural", "ಸ್ವಾಗತ.")


def test_recordings_cli_dry_run_and_missing_ffmpeg(tmp_path, monkeypatch, capsys):
    rec = tmp_path / "rec"
    rec.mkdir()
    (rec / "bye.wav").write_bytes(b"x")
    assert ir.main(["--lang", "kn", "--dir", str(rec), "--dry-run"]) == 0
    assert "would import bye.wav" in capsys.readouterr().out
    monkeypatch.setattr(ir.shutil, "which", lambda n: None)
    assert ir.main(["--lang", "kn", "--dir", str(rec)]) == 1
    assert "ffmpeg is not installed" in capsys.readouterr().out
    assert ir.main(["--lang", "kn", "--dir", str(tmp_path / "nope")]) == 1
