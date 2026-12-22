"""CLI progress must be visible during a read without corrupting the saved response."""

import json
import sys
import threading
from pathlib import Path

import pytest

from openreading import api
from openreading.cli import app
from tests.fakes import make_envelope


def test_parse_terminal_progress_while_waiting(monkeypatch, capsys):
    monkeypatch.setattr(sys.stderr, "isatty", lambda: True)
    monkeypatch.setattr(app, "_PROGRESS_INTERVAL", 0.01)
    tick = threading.Event()
    original = sys.stderr.write

    def observe(text):
        if "elapsed" in text:
            tick.set()
        return original(text)

    monkeypatch.setattr(sys.stderr, "write", observe)
    seen = []

    def read(source, **kwargs):
        seen.append(tick.wait(2))
        return make_envelope("claude", text="private contents")

    monkeypatch.setattr(api, "run", read)
    assert app.main(["parse", "drawing.pdf", "--backend", "claude", "--model", "opus"]) == 0
    out, err = capsys.readouterr()
    assert seen == [True]
    assert json.loads(out)["document"]["text"] == "private contents"
    assert "private contents" not in err
    assert "[claude] Reading drawing.pdf" in err
    assert "succeeded" in err
    assert not any(t.name == "openreading-progress" for t in threading.enumerate())


def test_batch_saves_before_next_document(monkeypatch, tmp_path, capsys):
    folder = tmp_path / "input"
    folder.mkdir()
    for name in ("first.pdf", "second.pdf"):
        (folder / name).write_bytes(b"example")
    saved = tmp_path / "out" / "first.pdf.json"
    events = []

    def read(source, **kwargs):
        events.append((capsys.readouterr().err, saved.exists()))
        return make_envelope("codex", text="done")

    monkeypatch.setattr(api, "run", read)
    assert (
        app.main(
            [
                "parse",
                str(folder),
                "--backend",
                "codex",
                "--model",
                "test",
                "--save-dir",
                "out",
                "--progress",
            ]
        )
        == 0
    )
    out, err = capsys.readouterr()
    assert "Reading first.pdf" in events[0][0] and not events[0][1]
    assert "[1/2] first.pdf succeeded" in events[1][0] and events[1][1]
    assert "Reading second.pdf" in events[1][0] and "[2/2] second.pdf succeeded" in err
    assert json.loads(saved.read_text()) == json.loads(out)["items"][0]["response"]


def test_progress_handles_interrupt_and_redacts_urls(monkeypatch, capsys):
    def interrupt(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(api, "run", interrupt)
    with pytest.raises(KeyboardInterrupt):
        app.main(
            ["parse", "https://user:secret@site/doc?secret", "--backend", "pymupdf", "--progress"]
        )
    out, err = capsys.readouterr()
    assert "Reading" in err and "secret" not in err and not out
    assert not any(t.name == "openreading-progress" for t in threading.enumerate())


def test_interrupted_folder_keeps_completed_response(monkeypatch, tmp_path, capsys):
    def read(source, **kwargs):
        if source.endswith("second.pdf"):
            raise KeyboardInterrupt
        return make_envelope("codex", state="partial", text="first")

    monkeypatch.setattr(api, "run", read)
    for name in ("first.pdf", "second.pdf"):
        (tmp_path / name).touch()
    with pytest.raises(KeyboardInterrupt):
        app.main(["parse", ".", "--backend", "pymupdf", "--no-progress", "--save-dir", "out"])
    out, err = capsys.readouterr()
    assert not out and "partial response" in err and "Reading" not in err
    (saved,) = (tmp_path / "out").iterdir()
    assert saved.name == "first.pdf.json"
    assert json.loads(saved.read_text())["status"]["state"] == "partial"


def test_batch_does_not_overwrite_a_pending_input(monkeypatch, tmp_path, capsys):
    (tmp_path / "doc.pdf").write_text("first")
    (tmp_path / "doc.pdf.json").write_text("original")

    def read(source, **kwargs):
        return make_envelope("pymupdf", text=Path(source).read_text())

    monkeypatch.setattr(api, "run", read)
    assert app.main(["parse", ".", "--backend", "pymupdf", "--save-dir", "."]) == 0
    out, err = capsys.readouterr()
    assert "Reading" not in err and "[2/2]" in err
    assert json.loads(out)["items"][1]["response"]["document"]["text"] == "original"
    assert json.loads((tmp_path / "doc.pdf.json").read_text())["document"]["text"] == "first"


def test_parallel_progress_and_duplicate_save_paths(monkeypatch, tmp_path, capsys):
    both_reading = threading.Barrier(2, timeout=5)

    def read(source, **kwargs):
        both_reading.wait()
        return make_envelope("pymupdf", text=Path(source).parent.name)

    monkeypatch.setattr(api, "run", read)
    for directory in ("one", "two"):
        (tmp_path / directory).mkdir()
        (tmp_path / directory / "doc.pdf").touch()
    args = ["parse", "one", "two", "--backend", "pymupdf", "--jobs", "2"]
    assert app.main([*args, "--save-dir", "out", "--progress"]) == 0
    out, err = capsys.readouterr()
    assert err.count("Reading doc.pdf") == 2
    assert err.index("Reading doc.pdf") < err.rindex("Reading doc.pdf") < err.index("[1/2]")
    assert json.loads(out)["summary"]["succeeded"] == 2
    assert json.loads((tmp_path / "out/doc.pdf.json").read_text())["document"]["text"] == "two"


def test_compare_announces_each_reader(monkeypatch, tmp_path, capsys):
    def read(source, backend, **kwargs):
        return make_envelope(backend, text="sample")

    monkeypatch.setattr(api, "run", read)
    (tmp_path / "doc.pdf").touch()
    assert app.main(["compare", "doc.pdf", "--backends", "pymupdf,tesseract", "--progress"]) == 0
    out, err = capsys.readouterr()
    assert "Reading with pymupdf (1/2)" in err and "Reading with tesseract (2/2)" in err
    assert json.loads(out)["mode"] == "pairwise"


def test_compare_saved_progress_and_quiet_mode(tmp_path, capsys):
    files = []
    for name in ("left", "right"):
        path = tmp_path / (name + ".json")
        path.write_text(json.dumps(make_envelope(name, text="sample")))
        files.append(str(path))
    assert app.main(["compare", *files, "--progress"]) == 0
    out, err = capsys.readouterr()
    assert "[compare] Comparing" in err
    assert json.loads(out)["mode"] == "pairwise"
    assert app.main(["compare", *files, "--no-progress"]) == 0
    assert capsys.readouterr() == (out, "")


def test_no_progress_preserves_batch_errors(tmp_path, capsys):
    (tmp_path / "bad.pdf").write_bytes(b"broken")
    assert app.main(["parse", str(tmp_path), "--backend", "pymupdf", "--no-progress"]) == 1
    out, err = capsys.readouterr()
    assert "bad.pdf failed" in err and "Reading" not in err
    assert json.loads(out)["summary"]["failed"] == 1
