"""A copy of files just before a command takes them away, so that the person can have them back.

The copies stay on this computer for a week, in a folder only this user can open. Nothing is copied that a build or a
download makes
again. Above MOST_BYTES, or when one file can't be read, there is no copy at all rather than half of one, and the person
is asked.
Standard library only: the plugin loads it.
"""

import json
import os
import shutil
import stat
import time
from pathlib import Path

MOST_BYTES, MOST_FILES, SECONDS = 100_000_000, 5_000, 4.0  # for one command. The hook has ten seconds for everything
ALL_BYTES, DAYS = 1_000_000_000, 7


def _link(path: Path) -> bool:
    # Windows has a second kind of link. Python 3.11 can't see it
    return path.is_symlink() or getattr(path, "is_junction", bool)()


def _walk(path: Path, skip: set[str]):
    """Every file below, without following links out of the folder."""
    if path.is_symlink() or path.is_file():
        yield path
        return

    def stop(error: OSError):
        raise error

    for folder, folders, names in os.walk(path, onerror=stop if path.exists() else None):
        folders[:] = [f for f in folders if f not in skip and not _link(Path(folder) / f)]
        yield from (Path(folder) / n for n in names)


def keep(
    paths: list[Path],
    store: Path,
    skip: set[str] = frozenset(),
    inside: set[str] = frozenset(),
    spare: str = "",
    **about,
) -> str | None:
    """Copy them. Gives the name of the copy, None when there is nothing worth copying, or "" when it could not be done.
    skip: names that are not worth a copy when they are what is deleted. inside: the same for folders further down.
    spare: an older copy that must not be thrown away now."""
    until, files, size = time.monotonic() + SECONDS, [], 0
    paths = [p for p in dict.fromkeys(paths) if p.name not in skip and not str(p).startswith(("\\\\", "//"))]
    paths = [p for p in paths if not any(other in p.parents for other in paths)]
    part = None
    try:
        for path in paths:
            for f in _walk(path, set() if ".git" in path.parts else set(inside)):
                size += f.lstat().st_size
                files.append(f)
                if size > MOST_BYTES or len(files) > MOST_FILES or time.monotonic() > until:
                    return ""
        if not files:
            return None
        tidy(store, spare)
        name = f"{time.strftime('%m%d-%H%M%S')}-{os.urandom(2).hex()}"
        part = store / f"{name}.part"
        part.mkdir(parents=True, mode=0o700)
        for k, f in enumerate(files):
            shutil.copy2(f, part / str(k), follow_symlinks=False)
            if time.monotonic() > until:
                raise TimeoutError
        index = {
            "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "files": list(map(str, files)),
            "bytes": size,
            **about,
        }
        (part / "index.json").write_text(json.dumps(index), encoding="utf-8")
        part.rename(store / name)
        return name
    except OSError:  # TimeoutError is one too
        if part:
            _throw_away(part)
        return ""


def copies(store: Path) -> list[dict]:
    """Newest first."""
    out = []
    for index in store.glob("*/index.json") if store.exists() else ():
        try:
            out.append({"id": index.parent.name, **json.loads(index.read_text(encoding="utf-8"))})
        except (OSError, ValueError):
            continue
    return sorted((c for c in out if not c["id"].endswith(".part")), key=lambda c: (c["time"], c["id"]), reverse=True)


def put_back(name: str, store: Path) -> dict:
    """Restore one copy ("last" for the newest). What stands in its place now is kept first, so this can be undone
    too."""
    found = next((c for c in copies(store) if name in ("last", c["id"])), None)
    if not found:
        raise FileNotFoundError(f"there is no copy called {name}" if name != "last" else "there is no copy yet")
    here = store / found["id"]
    changed = [(k, Path(f)) for k, f in enumerate(found["files"]) if not _same(here / str(k), Path(f))]
    for _, path in changed:  # everything is looked at before anything is written
        blocking = (
            path if path.is_dir() and not path.is_symlink() else next((p for p in path.parents if p.is_file()), None)
        )
        if blocking:
            raise OSError(f"{blocking} is in the way now. Move it, then try again. Nothing was changed")
    now = [p for _, p in changed if p.is_symlink() or p.is_file()]
    if now and not keep(
        now, store, spare=found["id"], command="before undo " + found["id"], project=found.get("project", "")
    ):
        raise OSError("the files that are there now could not be saved first, so nothing was changed")
    done = []
    for k, path in changed:
        part = path.with_name(f".{path.name}.ghost-part")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(here / str(k), part, follow_symlinks=False)
            if path.exists() and not path.is_symlink():
                path.chmod(path.stat().st_mode | stat.S_IWRITE)  # Windows replaces no read-only file
            os.replace(part, path)  # a link is replaced, not written through
            done.append(str(path))
        except OSError as e:
            part.unlink(missing_ok=True)
            raise OSError(
                f"stopped after {len(done)} of {len(changed)} files, at {path}: {e.strerror or e}. The copy is still there, so it can be tried again"
            ) from None
    return {**found, "restored": done}


def _same(a: Path, b: Path) -> bool:
    try:
        if a.is_symlink() or b.is_symlink():
            return a.is_symlink() and b.is_symlink() and os.readlink(a) == os.readlink(b)
        return b.is_file() and a.stat().st_size == b.stat().st_size and a.read_bytes() == b.read_bytes()
    except OSError:
        return False


def _throw_away(folder: Path) -> None:
    for f in folder.iterdir():
        if not f.is_symlink():
            try:
                f.chmod(stat.S_IWRITE | stat.S_IREAD)  # Windows deletes no read-only file
            except OSError:
                pass
    shutil.rmtree(folder, ignore_errors=True)


def tidy(store: Path, spare: str = "") -> None:
    """Old copies go, and the oldest when all of them together are too big."""
    total, oldest = 0, time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - DAYS * 86400))
    for c in copies(store):
        total += c["bytes"]
        if (total > ALL_BYTES or c["time"] < oldest) and c["id"] != spare:
            _throw_away(store / c["id"])
    for part in store.glob("*.part") if store.exists() else ():
        if time.time() - part.stat().st_mtime > 3600:
            _throw_away(part)
