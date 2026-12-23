#!/usr/bin/env python3
"""Does a rule earn its place? Run one small task with and without it, in throwaway copies of the project.

  ab.py --file CLAUDE.md --lines 12-14 --task "Add a slugify helper with a test" --check "python -m pytest -q"

Without --run this only prints the plan and the most it could cost. With --run it calls `claude -p`, which uses your
plan limits or API credit. Claude may edit files in the copies; the project itself is not touched.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

from audit import PROTECTED, SKIP_DIRS

MAX_FILES, MAX_BYTES = 5000, 100_000_000
PRIVATE = (".env", "id_rsa", "id_ed25519", ".pem", ".key", ".p12", ".pfx")


def parse_lines(spec, count):
    picked = set()
    try:
        for part in spec.split(","):
            a, _, b = part.partition("-")
            picked.update(range(int(a), int(b or a) + 1))
    except ValueError:
        raise SystemExit(f"error: --lines wants something like 12-14 or 3,7; got {spec!r}")
    if not picked or min(picked) < 1 or max(picked) > count:
        raise SystemExit(f"error: --lines {spec} is outside the file (1-{count})")
    return picked


def copy_project(src, dst):
    files = size = 0
    for root, dirs, names in os.walk(src):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not (Path(root) / d).is_symlink()]
        out = dst / Path(root).relative_to(src)
        out.mkdir(parents=True, exist_ok=True)
        for name in names:
            p = Path(root) / name
            if p.is_symlink() or name.startswith(".env") or name.endswith(PRIVATE):
                continue
            files, size = files + 1, size + p.stat().st_size
            if files > MAX_FILES or size > MAX_BYTES:
                raise SystemExit("error: project is too large to copy per run; use a small sample project with the same CLAUDE.md")
            shutil.copy2(p, out / name)


def run_tree(cmd, timeout, data=b"", **options):
    """subprocess.run, except that a timeout also stops whatever the command started."""
    group = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **group, **options)
    try:
        out, err = p.communicate(data, timeout=timeout)
    except BaseException:       # timeout or Ctrl+C
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        p.kill()
        try:
            p.communicate(timeout=10)
        except (subprocess.TimeoutExpired, ValueError):
            pass
        raise
    return subprocess.CompletedProcess(cmd, p.returncode, out, err)


def run_check(command, cwd, timeout):
    try:
        return run_tree(command, timeout, shell=True, cwd=cwd).returncode == 0
    except subprocess.TimeoutExpired:
        return False


def run_claude(claude, args, cwd):
    cmd = [claude, "-p", "--output-format", "json", "--no-session-persistence", "--permission-mode", "acceptEdits",
           "--max-budget-usd", str(args.budget)] + (["--model", args.model] if args.model else [])
    env = {**os.environ, "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"}
    try:
        p = run_tree(cmd, args.timeout, args.task.encode("utf-8"), cwd=cwd, env=env)
    except subprocess.TimeoutExpired:
        return {"error": f"timed out after {args.timeout}s"}
    try:
        data = json.loads(p.stdout.decode("utf-8", "replace"))
        data = data[-1] if isinstance(data, list) else data
    except (ValueError, IndexError):
        return {"error": f"claude exited {p.returncode}: {p.stderr.decode('utf-8', 'replace').strip()[:200]}"}
    if data.get("is_error"):
        data["error"] = str(data.get("result") or data.get("subtype") or "unknown error")[:200]
    return data


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--file", required=True, help="instruction file inside the project")
    ap.add_argument("--lines", required=True, help="lines holding the rule, e.g. 12-14 or 3,7")
    ap.add_argument("--task", required=True, help="a small task where the rule should matter")
    ap.add_argument("--check", required=True, help="shell command, run in the copy; exit 0 means the rule's aim was met")
    ap.add_argument("--project", default=".")
    ap.add_argument("--runs", type=int, default=2, help="runs per side (default 2)")
    ap.add_argument("--budget", type=float, default=0.5, help="US dollar cap per run (default 0.50)")
    ap.add_argument("--timeout", type=int, default=600, help="seconds per run (default 600)")
    ap.add_argument("--model", help="passed to claude; default is your usual model")
    ap.add_argument("--run", action="store_true", help="actually run it")
    args = ap.parse_args(argv)
    project = Path(args.project).resolve()
    target = (project / args.file).resolve()
    if project not in target.parents or not target.is_file():
        raise SystemExit("error: --file must be an existing file inside the project")
    if args.runs < 1 or args.budget <= 0:
        raise SystemExit("error: --runs and --budget must be positive")
    lines = target.read_bytes().decode("utf-8").splitlines(keepends=True)
    picked = parse_lines(args.lines, len(lines))
    rule = "".join(lines[n - 1] for n in sorted(picked)).strip()
    if PROTECTED.search(rule):
        raise SystemExit("refused: this rule touches safety, security, data or approvals. A few clean runs cannot show "
                         "that it is unneeded; its value is in the rare case.")
    total = args.runs * 2
    print(f"Rule under test:\n{rule}\n\nPlan: {total} separate `claude -p` runs ({args.runs} with the rule, {args.runs} "
          f"without), at most ${args.budget * total:.2f} in total at API prices"
          " (on a subscription this counts against your usage limits).")
    if not args.run:
        print("Nothing has been run. Add --run to go ahead.")
        return 0
    claude = shutil.which("claude")
    if not claude:
        raise SystemExit("error: `claude` is not on PATH")
    passes, done, cost = {"with": 0, "without": 0}, {"with": 0, "without": 0}, 0.0
    with tempfile.TemporaryDirectory(prefix="lean-memory-ab-", ignore_cleanup_errors=True) \
            if sys.version_info >= (3, 10) else tempfile.TemporaryDirectory(prefix="lean-memory-ab-") as tmp:
        base = Path(tmp) / "base"
        copy_project(project, base)
        if run_check(args.check, base, args.timeout):
            print("Stopped before spending anything: the check already passes on the untouched project, so it cannot "
                  "tell the two sides apart.")
            return 1
        failed = False
        for i in range(total):
            side = "with" if (i + i // 2) % 2 == 0 else "without"    # with, without, without, with, ...
            folder = Path(tmp) / f"run{i}" / "project"
            copy_project(project, folder)
            if side == "without":
                kept = [l for n, l in enumerate(lines, 1) if n not in picked]
                (folder / target.relative_to(project)).write_bytes("".join(kept).encode("utf-8"))
            result = run_claude(claude, args, folder)
            cost += result.get("total_cost_usd") or 0
            if result.get("error"):
                print(f"  run {i + 1} ({side}): error: {result['error']}")
                failed = True
                break
            ok = run_check(args.check, folder, args.timeout)
            done[side] += 1
            passes[side] += ok
            print(f"  run {i + 1} ({side}): check {'passed' if ok else 'failed'}, {result.get('num_turns', '?')} turns, "
                  f"${result.get('total_cost_usd') or 0:.3f}")
    print(f"\nwith the rule: {passes['with']}/{done['with']} passed; without: {passes['without']}/{done['without']} passed; "
          f"${cost:.2f} spent (API prices)")
    if failed:
        print("Incomplete: stopped at the first error, so draw no conclusion.")
        return 1
    if passes["with"] == passes["without"]:
        print("No difference seen on this task. With so few runs that is a hint, not proof.")
    else:
        print("The two sides differed. With so few runs this may be chance; repeat it before relying on it.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
