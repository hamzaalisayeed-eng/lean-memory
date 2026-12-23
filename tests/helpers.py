import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "lean-memory" / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.dont_write_bytecode = True


class Sandbox(unittest.TestCase):
    """A temp home, config folder and project. Scripts only ever see these."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="lm test ")      # space in the path on purpose
        self.addCleanup(self._tmp.cleanup)
        self.home = Path(self._tmp.name).resolve() / "home"
        self.config = self.home / ".claude"
        self.project = self.home / "work" / "shop"
        self.memory = self.home / "memory"
        for d in (self.config, self.project, self.memory):
            d.mkdir(parents=True)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE")}
        self.env.update(HOME=str(self.home), USERPROFILE=str(self.home), CLAUDE_CONFIG_DIR=str(self.config),
                        PYTHONDONTWRITEBYTECODE="1")

    def write(self, base, files):
        for name, text in files.items():
            path = base / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n") if sys.version_info >= (3, 10) else \
                path.write_bytes(text.encode("utf-8"))

    def script(self, name, *args, stdin="", cwd=None, code=0, env=None):
        p = subprocess.run([sys.executable, str(SCRIPTS / name), *map(str, args)], input=stdin.encode("utf-8"),
                           cwd=cwd or self.project, env={**self.env, **(env or {})}, capture_output=True, timeout=60)
        out, err = p.stdout.decode("utf-8"), p.stderr.decode("utf-8")
        if code is not None:
            self.assertEqual(p.returncode, code, out + err)
        self.stderr = err
        return out

    def audit(self, *args):
        return json.loads(self.script("audit.py", self.project, "--memory-dir", self.memory, "--json", *args))
