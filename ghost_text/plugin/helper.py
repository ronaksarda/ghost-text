"""A small process in the background that keeps the rules and the model loaded.

Each event is a new process. Loading everything again each time would be slow, so the work is sent to this helper.
Without it the same
work is done in place, more slowly and without the model.
"""

import json
import os
import sys
import time

from ghost_text.plugin import store

STARTER = next(
    p for p in (store.ROOT / "hooks" / "ghost.py", store.ROOT / "ghost_text" / "hook" / "ghost.py") if p.is_file()
)

# seconds for the helper's whole answer: the longest page takes about 4 here, and doing it again must still fit in the
# 20 of hooks.json
WAIT = 8.0
IDLE = 1800  # the helper stops after this many quiet seconds


def running() -> dict | None:
    try:
        state = json.loads((store.DATA / "helper.json").read_text(encoding="utf-8"))
        return state if state.get("root") == str(store.ROOT) else None  # one left over from an older version
    except (OSError, ValueError):
        return None


def talk(state: dict, message: dict):
    from multiprocessing.connection import Client
    from threading import Thread

    answer = []

    def talk():
        with Client(("127.0.0.1", state["port"]), authkey=bytes.fromhex(state["key"])) as c:
            c.send_bytes(json.dumps(message).encode())
            answer.append(json.loads(c.recv_bytes()))

    # a stuck helper can block even the greeting, which has no timeout
    thread = Thread(target=_quietly, args=(talk,), daemon=True)
    thread.start()
    thread.join(WAIT)
    if not answer:
        raise TimeoutError("the helper did not answer")
    return answer[0]


def _quietly(do) -> None:
    try:
        do()
    except (OSError, EOFError, ValueError):
        pass  # _talk reports it
    except Exception as e:
        if type(e).__name__ != "AuthenticationError":
            raise


def ask_helper(texts: list[str], source: str, stranger: bool) -> list | None:
    state = running()
    try:
        return talk(state, {"texts": texts, "source": source, "stranger": stranger}) if state else start_helper()
    except TimeoutError:  # gone, stuck or just busy: do it here. The next call starts a new one
        (store.DATA / "helper.json").unlink(missing_ok=True)
    except Exception:
        return start_helper()


def start_helper() -> None:
    import subprocess

    lock = store.DATA / "helper.lock"
    store.DATA.mkdir(parents=True, exist_ok=True)
    try:
        if lock.exists() and time.time() - lock.stat().st_mtime > 60:
            lock.unlink(missing_ok=True)
        os.close(os.open(lock, os.O_CREAT | os.O_EXCL))  # several hooks can get here at once; one helper is enough
    except OSError:
        return
    own = next(
        (
            p
            for p in (store.DATA / "venv" / "Scripts" / "python.exe", store.DATA / "venv" / "bin" / "python")
            if p.exists()
        ),
        sys.executable,
    )
    # no window; outlives this process
    flags = {"creationflags": 0x08000000 | 0x00000200} if os.name == "nt" else {"start_new_session": True}
    nothing = subprocess.DEVNULL
    subprocess.Popen(
        [str(own), "-I", str(STARTER), "serve"],
        stdin=nothing,
        stdout=nothing,
        stderr=nothing,
        cwd=str(store.DATA),
        **flags,
    )


def serve() -> None:
    from ghost_text.plugin import cleaning  # it needs this file too
    import secrets
    import threading
    from multiprocessing.connection import Listener, answer_challenge, deliver_challenge

    os.environ["GHOST_TEXT_MODEL_DIR"] = str(store.DATA / "model")
    os.environ.pop("JUDGE_URL", None)  # tool results stay on this machine
    from ghost_text.judge import local

    labeler = None
    if local.ready():
        local.score("loading the model takes a second or two, so do it now")
        labeler = local.label
    key, last = secrets.token_bytes(32), [time.monotonic()]
    cleaning.clean_all(["warm up"], "x", True)
    # no key here: the greeting is done per connection, so a silent caller blocks nobody
    with Listener(("127.0.0.1", 0)) as listener:
        path = store.DATA / "helper.json"
        part = store.DATA / f"helper.{os.getpid()}"
        part.touch(mode=0o600)
        part.write_text(
            json.dumps(
                {
                    "port": listener.address[1],
                    "key": key.hex(),
                    "root": str(store.ROOT),
                    "pid": os.getpid(),
                    "model": bool(labeler),
                }
            ),
            encoding="utf-8",
        )
        part.replace(path)
        (store.DATA / "helper.lock").unlink(missing_ok=True)

        def quit_when_idle():
            while time.monotonic() - last[0] < IDLE:
                time.sleep(20)
            os._exit(0)

        threading.Thread(target=quit_when_idle, daemon=True).start()

        def answer(conn):
            with conn:
                deliver_challenge(conn, key)
                answer_challenge(conn, key)
                m = json.loads(conn.recv_bytes())
                if m.get("stop"):
                    os._exit(0)
                conn.send_bytes(
                    json.dumps(cleaning.clean_all(m["texts"], m["source"], m["stranger"], labeler)).encode()
                )

        while True:
            try:
                conn = listener.accept()
            except OSError:  # hung up before we answered
                continue
            last[0] = time.monotonic()
            threading.Thread(target=_quietly, args=(lambda c=conn: answer(c),), daemon=True).start()


def setup() -> None:
    """The optional small model, in an environment of its own."""
    import subprocess
    import venv

    print("making a Python environment for the small model ...", flush=True)
    venv.create(store.DATA / "venv", with_pip=True)
    own = store.DATA / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    subprocess.run(
        [str(own), "-m", "pip", "install", "-q", "onnxruntime>=1.20", "tokenizers>=0.22.2,<1", "numpy"], check=True
    )
    os.environ["GHOST_TEXT_MODEL_DIR"] = str(store.DATA / "model")
    from ghost_text.judge import local

    local.download(say=lambda m: print(m, flush=True))
    if state := running():
        try:
            talk(state, {"stop": True})
        except Exception:
            pass  # it stops without saying goodbye
    (store.DATA / "helper.json").unlink(missing_ok=True)
    start_helper()
    print("ready: mail, issues and tool results are now read by the small model too")
