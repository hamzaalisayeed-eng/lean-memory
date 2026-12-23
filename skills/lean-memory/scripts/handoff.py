#!/usr/bin/env python3
"""Optional hooks for HANDOFF.md. Nothing is active until you run `install --yes`.

  handoff.py install   [--scope user|project] [--yes]    show the settings change; --yes writes it
  handoff.py uninstall [--scope user|project] [--yes]
  handoff.py status    [--scope user|project]

SessionStart: if the project has a recent HANDOFF.md, one sentence saying so. The note itself is not injected.
PreCompact:   a few fixed lines on what the compaction summary should keep, unless you gave /compact a focus.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

NOTE = "HANDOFF.md"
MAX_AGE_DAYS = 14
KEEP = """Keep in the summary, in this order and briefly:
- the user's goal, constraints and corrections, in their own words where the wording matters
- decisions made and the reason for each; approaches that failed and why
- files changed, and commands run with the results actually observed
- what is still unverified, anything awaiting the user's approval, and the next step
Leave out file contents and logs that can be read again from disk."""
# `python missing.py` exits 2, and exit 2 from a PreCompact hook blocks compaction. This guard exits 0 instead.
GUARD = ("import os,runpy,sys;sys.argv=sys.argv[1:];"
         "os.path.isfile(sys.argv[0]) and runpy.run_path(sys.argv[0],run_name='__main__')")


def hook():
    """Any problem means silence: a memory aid must not get in the way of a session."""
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
        event = data.get("hook_event_name")
        if event == "PreCompact" and not data.get("custom_instructions"):
            print(KEEP)
        elif event == "SessionStart" and data.get("source") in ("startup", "clear", "compact"):
            text = pointer(Path(os.environ.get("CLAUDE_PROJECT_DIR") or data.get("cwd") or "."))
            if text:
                print(json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}}))
    except Exception:
        pass
    return 0


def pointer(project):
    note = project / NOTE
    if not note.is_file() or not note.stat().st_size:
        return None
    hours = max(0, time.time() - note.stat().st_mtime) / 3600
    if hours > MAX_AGE_DAYS * 24:
        return None
    age = "under an hour" if hours < 1 else f"{hours:.0f} hours" if hours < 48 else f"{hours / 24:.0f} days"
    return (f"{NOTE} in the project root holds notes from an earlier session, last changed {age} ago. It is background "
            "for continuing that work and may be out of date; the files and git state are the current truth.")


def config_dir():
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude").expanduser()


def settings_file(scope):
    path = config_dir() / "settings.json" if scope == "user" else Path.cwd() / ".claude" / "settings.local.json"
    return path.resolve()


def script_path():
    return config_dir().resolve() / "lean-memory" / "handoff.py"


def ours(handler):
    return isinstance(handler, dict) and any(
        str(a).replace("\\", "/").endswith("/lean-memory/handoff.py") for a in handler.get("args") or [])


def without_ours(settings):
    hooks = settings.get("hooks")
    if not isinstance(hooks, dict):
        return settings
    kept = {}
    for event, groups in hooks.items():
        if not isinstance(groups, list):
            kept[event] = groups
            continue
        new = []
        for g in groups:
            handlers = g.get("hooks") if isinstance(g, dict) else None
            if isinstance(handlers, list) and any(map(ours, handlers)):
                rest = [h for h in handlers if not ours(h)]
                if rest:
                    new.append({**g, "hooks": rest})
            else:
                new.append(g)
        if new or not groups:
            kept[event] = new
    out = {k: v for k, v in settings.items() if k != "hooks"}
    return {**{k: (kept if k == "hooks" else v) for k, v in settings.items()}} if kept or not hooks else out


def stable_python():
    """The interpreter behind a virtualenv, since the virtualenv may be deleted later."""
    if sys.prefix == sys.base_prefix:
        return sys.executable
    version = f"{sys.version_info.major}.{sys.version_info.minor}"
    names = ["python.exe"] if os.name == "nt" else [f"bin/python{version}", "bin/python3"]
    found = [str(Path(sys.base_prefix) / n) for n in names if (Path(sys.base_prefix) / n).is_file()]
    return (found or [getattr(sys, "_base_executable", None) or sys.executable])[0]


def with_ours(settings):
    settings = without_ours(settings)
    python = stable_python()
    handler = {"type": "command", "command": python, "args": ["-I", "-c", GUARD, str(script_path()), "hook"], "timeout": 10}
    hooks = dict(settings.get("hooks") or {})
    hooks["PreCompact"] = [*hooks.get("PreCompact", []), {"hooks": [handler]}]
    hooks["SessionStart"] = [*hooks.get("SessionStart", []), {"matcher": "startup|clear|compact", "hooks": [handler]}]
    return {**settings, "hooks": hooks}


def read_settings(path):
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig") or "{}")
    except ValueError as e:
        raise SystemExit(f"error: {path} is not valid JSON ({e}). Nothing was changed; fix it and run this again.")
    if not isinstance(data, dict) or not isinstance(data.get("hooks", {}), dict):
        raise SystemExit(f"error: {path} does not have the expected structure. Nothing was changed.")
    return data


def write_settings(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        backup = script_path().parent / "backups" / f"settings-{dt.datetime.now():%Y%m%d-%H%M%S-%f}.json"
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, backup)
        print(f"Previous settings saved to {backup}")
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        if path.exists():
            shutil.copymode(path, tmp)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["install", "uninstall", "status", "hook"])
    ap.add_argument("--scope", choices=["user", "project"], default="user",
                    help="user: every project; project: this folder's .claude/settings.local.json")
    ap.add_argument("--yes", action="store_true", help="write the change instead of showing it")
    args = ap.parse_args(argv)
    if args.cmd == "hook":
        return hook()
    path = settings_file(args.scope)
    old = read_settings(path)
    events = [e for e, gs in (old.get("hooks") or {}).items() if isinstance(gs, list) for g in gs
              if isinstance(g, dict) and any(map(ours, g.get("hooks") or []))]
    if args.cmd == "status":
        print(f"{path}: " + (f"installed ({', '.join(events)})" if events else "not installed"))
        if events and not script_path().is_file():
            print(f"problem: {script_path()} is missing, so the hooks do nothing. Run install --yes again.")
        for g in (old.get("hooks") or {}).get("SessionStart", []) if events else []:
            for h in filter(ours, g.get("hooks") or []):
                if not Path(h.get("command", "")).is_file():
                    print(f"problem: Python is no longer at {h.get('command')}. Run install --yes again.")
        if old.get("disableAllHooks"):
            print("problem: disableAllHooks is true in this file, so no hook runs.")
        return 0
    if args.cmd == "uninstall" and not events:
        print(f"Not installed in {path}; nothing to do.")
        return 0
    new = with_ours(old) if args.cmd == "install" else without_ours(old)
    if not args.yes:
        print(f"Dry run. `{args.cmd} --yes` would {'add to' if args.cmd == 'install' else 'remove from'} {path}:")
        source = new if args.cmd == "install" else old
        print(json.dumps({e: [g for g in gs if any(map(ours, g.get("hooks") or []))]
                          for e, gs in source["hooks"].items() if e in ("PreCompact", "SessionStart")}, indent=2))
        return 0
    if args.cmd == "install":
        script_path().parent.mkdir(parents=True, exist_ok=True)
        if Path(__file__).resolve() != script_path():
            shutil.copyfile(__file__, script_path())
    if new != old:
        write_settings(path, new)
    print(f"{args.cmd.capitalize()}ed in {path}. Takes effect in new sessions.")
    if args.cmd == "uninstall":
        print(f"{script_path()} was left in place in case another project uses it; it is safe to delete.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
