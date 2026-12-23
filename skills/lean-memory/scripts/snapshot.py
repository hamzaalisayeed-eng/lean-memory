#!/usr/bin/env python3
"""Copy instruction or memory files aside before editing them, and put them back.

  snapshot.py save FILE [FILE ...]    prints an id
  snapshot.py list
  snapshot.py restore ID [--yes]      shows what would change; --yes does it, after snapshotting the current state

Copies live in <config>/lean-memory/backups, outside every folder Claude Code loads instructions from.
"""
from __future__ import annotations

import argparse
import datetime as dt
import difflib
import json
import os
import shutil
import sys
from pathlib import Path


def store():
    config = os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude"
    return Path(config).expanduser() / "lean-memory" / "backups"


def save(files, note=""):
    """Snapshot files. A path that does not exist is recorded as absent, so restore can remove it again."""
    paths = []
    for f in files:
        p = Path(f).expanduser().resolve()
        if p.exists() and not p.is_file():
            raise SystemExit(f"error: not a regular file: {p}")
        if p not in paths:
            paths.append(p)
    base = stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    n = 1
    while True:
        folder = store() / stamp
        try:
            folder.mkdir(mode=0o700, parents=True)      # copies may hold private notes
            break
        except FileExistsError:
            n += 1
            stamp = f"{base}-{n}"
    entries = []
    for i, p in enumerate(paths):
        copy = f"{i:03d}-{p.name}.bak" if p.exists() else None
        if copy:
            shutil.copy2(p, folder / copy)
            if (folder / copy).read_bytes() != p.read_bytes():
                raise SystemExit(f"error: {p} changed while it was being copied; try again")
        entries.append({"path": str(p), "copy": copy})
    (folder / "manifest.json").write_text(json.dumps({"note": note, "files": entries}, indent=2), encoding="utf-8")
    return stamp


def load(stamp):
    folder = store() / stamp
    if Path(stamp).name != stamp or not (folder / "manifest.json").is_file():
        raise SystemExit(f"error: no snapshot {stamp!r}; run `snapshot.py list`")
    return folder, json.loads((folder / "manifest.json").read_text(encoding="utf-8"))


def restore(stamp, apply):
    folder, manifest = load(stamp)
    changed = []
    for e in manifest["files"]:
        path = Path(e["path"])
        now = path.read_bytes() if path.is_file() else None
        then = (folder / e["copy"]).read_bytes() if e["copy"] else None
        if now == then:
            continue
        changed.append((path, then))
        a, b = ((x or b"").decode("utf-8", "replace").splitlines() for x in (now, then))
        print("\n".join(difflib.unified_diff(a, b, f"{path} (now)", f"{path} (snapshot)", lineterm="")))
    if not changed:
        print("Nothing to restore: files already match the snapshot.")
        return
    if not apply:
        print(f"\nDry run: {len(changed)} file(s) would change. Add --yes to restore.")
        return
    undo = save([p for p, _ in changed], f"before restoring {stamp}")
    for path, then in changed:
        if then is None:
            path.unlink()
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(then)
    print(f"\nRestored {len(changed)} file(s). To undo: snapshot.py restore {undo} --yes")


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("save")
    s.add_argument("files", nargs="+")
    sub.add_parser("list")
    r = sub.add_parser("restore")
    r.add_argument("id")
    r.add_argument("--yes", action="store_true")
    args = ap.parse_args(argv)
    if args.cmd == "save":
        stamp = save(args.files)
        print(f"{stamp}\nSaved to {store() / stamp}")
    elif args.cmd == "restore":
        restore(args.id, args.yes)
    else:
        found = sorted(store().glob("*/manifest.json"))
        for m in found:
            data = json.loads(m.read_text(encoding="utf-8"))
            print(m.parent.name, *(f"\n    {e['path']}" for e in data["files"]), sep="")
        if not found:
            print("No snapshots.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
