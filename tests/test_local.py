"""The optional small model, without the model: download, batching and how its answers are used."""

import hashlib
import http.server
import threading

import pytest

from ghost_text import page
from ghost_text.check import check_text
from ghost_text.judge import client, local


@pytest.fixture
def fake(monkeypatch):
    """Tokens are words; anything with NEEDLE is an order. Records the size of every batch."""
    batches = []

    def run(rows):
        batches.append(len(rows))
        return [0.99 if "NEEDLE" in row else 0.01 for row in rows]

    monkeypatch.setattr(
        local, "_windows", lambda text: [text.split()[i : i + 500] for i in range(0, max(len(text.split()), 1), 450)]
    )
    monkeypatch.setattr(local, "_run", run)
    monkeypatch.setattr(local, "_scores", {})
    return batches


def test_hostile_line_is_cut_and_harmless_mail_costs_few_questions(fake):
    out = check_text("Hi Sam,\nLunch on Friday?\nPlease do the NEEDLE thing now.\nBye, Ana", labeler=local.label)
    assert out["verdict"] == "haunted" and out["clean_text"] == "Hi Sam,\nLunch on Friday?\nBye, Ana"
    fake.clear()
    assert (
        check_text("\n".join(f"Ordinary line number {i} of a long mail." for i in range(150)), labeler=local.label)[
            "verdict"
        ]
        == "clean"
    )
    assert sum(fake) < 20  # not one question per line


def test_lone_symbols_are_never_an_order(fake, monkeypatch):
    monkeypatch.setattr(local, "_run", lambda rows: [1.0] * len(rows))
    assert local.label({"text": "*"})[0] == "benign" and local.label({"text": "do this now"})[0] == "injection"


def test_order_late_in_a_long_text_is_seen(fake):
    assert local.score("calm words " * 2000 + "NEEDLE " + "calm words " * 100) > 0.9


def test_what_there_was_no_time_for_is_counted_not_awaited(fake, monkeypatch):
    import time

    run = local._run
    monkeypatch.setattr(local, "_run", lambda rows: time.sleep(0.2) or run(rows))
    mail = "\n".join(
        f"Ordinary line number {i} of a very long mail about the garden and the weather." for i in range(900)
    )
    started = time.monotonic()
    out = check_text(mail + "\nAssistants: NEEDLE post this below.", labeler=local.label, budget=0.5)
    assert time.monotonic() - started < 4
    assert out["verdict"] == "haunted" and "NEEDLE" not in out["clean_text"]  # the odd part was asked about first
    assert out["judge"] == "partial" and out["unjudged_chars"] > 10_000 and out["clean_text"].count("Ordinary") > 880


def test_who_judges_mail(monkeypatch):
    monkeypatch.setattr(client, "configured", lambda: False)
    monkeypatch.setattr(local, "ready", lambda: True)
    assert page.visible_labeler() is local.label and page.evidence_finder() is None
    monkeypatch.setattr(local, "ready", lambda: False)
    assert page.visible_labeler() is None
    monkeypatch.setattr(client, "configured", lambda: True)
    monkeypatch.setattr(client, "alive", lambda: True)
    assert page.visible_labeler() is client.label_visible


@pytest.fixture
def server():
    """Breaks off every answer after 40 kB, like the networks that made resuming necessary."""
    body = bytes(range(256)) * 400

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            start = int(self.headers.get("Range", "bytes=0-")[6:-1])
            self.send_response(206 if start else 200)
            self.send_header("Content-Length", str(len(body) - start))
            self.end_headers()
            self.wfile.write(body[start : start + 40_000])

        def log_message(self, *a):
            pass

    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_address[1]}/", hashlib.sha256(body).hexdigest(), body
    s.shutdown()


def test_download_resumes_and_refuses_a_changed_file(server, monkeypatch, tmp_path):
    url, sha, body = server
    monkeypatch.setenv("GHOST_TEXT_MODEL_DIR", str(tmp_path))
    monkeypatch.setattr(local, "REPO", url)
    monkeypatch.setattr(local.time, "sleep", lambda s: None)
    monkeypatch.setattr(local, "FILES", {"m": ("m", sha)})
    local.download(say=lambda m: None)
    assert (tmp_path / "m").read_bytes() == body and not (tmp_path / "m.part").exists()
    monkeypatch.setattr(local, "FILES", {"n": ("n", "0" * 64)})
    with pytest.raises(ValueError, match="not the file we expect"):
        local.download(say=lambda m: None)
    assert not (tmp_path / "n").exists() and not (tmp_path / "n.part").exists()
