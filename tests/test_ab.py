"""ab.py against a fake `claude` on PATH; nothing here calls a model."""
import json
import os
import sys
import unittest

from helpers import Sandbox

FAKE = r'''
import json, os, sys, pathlib
sys.stdin.read()
log = pathlib.Path(os.environ["FAKE_LOG"])
rules = pathlib.Path("CLAUDE.md").read_text()
with log.open("a") as f:
    f.write(json.dumps({"argv": sys.argv[1:], "rule": "suffix" in rules, "env": pathlib.Path(".env").exists(),
                        "nomem": os.environ.get("CLAUDE_CODE_DISABLE_AUTO_MEMORY"), "cwd": os.getcwd()}) + "\n")
mode = os.environ["FAKE_MODE"]
if mode == "limit":
    print(json.dumps({"is_error": True, "subtype": "success", "result": "usage limit reached"})); sys.exit(1)
if mode == "garbage":
    print("boom"); sys.exit(3)
if mode == "same" or "suffix" in rules:
    pathlib.Path("done.txt").write_text("x")
print(json.dumps({"is_error": False, "result": "ok", "num_turns": 2, "total_cost_usd": 0.01}))
'''


class AB(Sandbox):
    def setUp(self):
        super().setUp()
        self.write(self.project, {"CLAUDE.md": "- one\n- name files with the suffix rule\n- Never delete customer data.\n",
                                  ".env": "X=1", "check.py": "import os,sys; sys.exit(not os.path.exists('done.txt'))"})
        bin_ = self.home / "bin"
        self.write(bin_, {"fake.py": FAKE})
        if os.name == "nt":
            self.write(bin_, {"claude.cmd": f'@"{sys.executable}" "{bin_ / "fake.py"}" %*\r\n'})
        else:
            self.write(bin_, {"claude": f'#!/bin/sh\nexec "{sys.executable}" "{bin_ / "fake.py"}" "$@"\n'})
            (bin_ / "claude").chmod(0o755)
        self.log = self.home / "log"
        self.path = str(bin_) + os.pathsep + self.env["PATH"]

    def ab(self, *args, mode="differ", lines="2", check=None, code=0):
        return self.script("ab.py", "--file", "CLAUDE.md", "--lines", lines, "--task", 'do "it" & go %PATH%',
                           "--check", check or f'"{sys.executable}" check.py', *args, code=code,
                           env={"PATH": self.path, "FAKE_LOG": str(self.log), "FAKE_MODE": mode})

    def calls(self):
        return [json.loads(x) for x in self.log.read_text().splitlines()] if self.log.exists() else []

    def test_plan_only_by_default(self):
        out = self.ab()
        self.assertIn("at most $2.00", out)
        self.assertEqual(self.calls(), [])

    def test_runs_both_sides_in_copies(self):
        out = self.ab("--run")
        self.assertIn("with the rule: 2/2 passed; without: 0/2 passed; $0.04", out)
        calls = self.calls()
        self.assertEqual([c["rule"] for c in calls], [True, False, False, True])
        self.assertTrue(all(not c["env"] and c["nomem"] == "1" and str(self.project) not in c["cwd"] for c in calls))
        self.assertIn("--max-budget-usd", calls[0]["argv"])
        self.assertFalse((self.project / "done.txt").exists())

    def test_no_difference_is_not_called_proof(self):
        self.assertIn("not proof", self.ab("--run", "--runs", "1", mode="same"))

    def test_stops_at_first_error(self):
        for n, mode in enumerate(("limit", "garbage"), 1):
            self.assertIn("draw no conclusion", self.ab("--run", mode=mode, code=1))
            self.assertEqual(len(self.calls()), n)

    def test_useless_check_costs_nothing(self):
        self.assertIn("already passes", self.ab("--run", check="exit 0", code=1))
        self.assertEqual(self.calls(), [])

    def test_timeout_stops_grandchildren(self):
        import subprocess
        import time
        import ab
        self.write(self.home, {"child.py": "import pathlib, time\ntime.sleep(8)\npathlib.Path('late.txt').write_text('x')\n",
                               "parent.py": "import subprocess, sys\nsubprocess.Popen([sys.executable, 'child.py']).wait()\n"})
        start = time.time()
        with self.assertRaises(subprocess.TimeoutExpired):
            ab.run_tree(f'"{sys.executable}" parent.py', 3, shell=True, cwd=str(self.home))
        time.sleep(max(0, start + 10 - time.time()))
        self.assertFalse((self.home / "late.txt").exists())

    def test_refusals(self):
        self.ab("--run", lines="3", code=1)
        self.assertIn("refused", self.stderr)
        for bad in ("9", "0", "x", "3-1"):
            self.ab(lines=bad, code=1)
        self.assertEqual(self.calls(), [])


if __name__ == "__main__":
    unittest.main()
