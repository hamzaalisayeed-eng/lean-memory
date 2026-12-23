"""Seeded problems must be found; clean files must stay quiet. Fake secrets are assembled at run time."""
import datetime as dt
import json
import unittest

from helpers import Sandbox

TODAY = dt.date.today()
FAKE = {
    "GitHub token": "ghp_" + "a1B2" * 9,
    "AWS access key id": "AKIA" + "Q3EGRT7YUI9OPLK2",
    "Anthropic key": "sk-ant-" + "api03-" + "Zx9" * 10,
    "private key": "-----BEGIN RSA " + "PRIVATE KEY-----",
    "password in URL": "postgres://admin:" + "h7Gq2pLz@db.internal/app",
    "credential assignment": "staging password is " + "Tr0ub4dor99x",
}

# (kind, file, line) that must be reported
SEEDED = {
    "CLAUDE.md": """# Shop
Run `npm run check-all` before pushing.
The router lives in `src/router/index.ts`.
Migrations are described in [the guide](docs/migrating.md).
See @docs/missing-import.md for details.
- Use npm to install packages.
- Always colocate component tests with the component source file.
- Never colocate component tests with the component source file.
- Follow best practices.
- You are an expert TypeScript engineer.
- Indent with tabs.
- Order totals are stored as integer cents in the ledger table.
Deploy with `make ship-it`.
""",
    "CLAUDE.local.md": """- Use pnpm for installing packages.
- Order totals are stored as integer cents in the ledger table.
- Indent with 2 spaces.
""",
    ".claude/rules/loud.md": """- You MUST name branches after the ticket.
- NEVER open two pull requests for one ticket.
- ALWAYS link the ticket in the description.
- IMPORTANT: put screenshots in the description.
- You MUST tag the design team on visual changes.
""",
    ".claude/rules/tree.md": "```\nshop\n├── a\n├── b\n├── c\n└── d\n```\n",
    "package.json": '{"scripts": {"test": "vitest"}}',
    "Makefile": "build:\n\techo\n",
    "src/routes/index.ts": "",
}
EXPECTED = {
    ("stale-reference", "./CLAUDE.md", 2), ("stale-reference", "./CLAUDE.md", 3), ("stale-reference", "./CLAUDE.md", 4),
    ("stale-reference", "./CLAUDE.md", 5), ("stale-reference", "./CLAUDE.md", 13),
    ("contradiction", "./CLAUDE.md", 8), ("contradiction", "./CLAUDE.local.md", 1), ("contradiction", "./CLAUDE.local.md", 3),
    ("default-behaviour", "./CLAUDE.md", 9), ("default-behaviour", "./CLAUDE.md", 10),
    ("duplicate", "./CLAUDE.local.md", 2), ("shouting", "./.claude/rules/loud.md", 1),
    ("derivable", "./.claude/rules/tree.md", 6),
}

CLEAN = {
    "CLAUDE.md": """---
owner: platform
---
# Shop

Storefront and admin for a small retailer.

## Commands
- `npm run test:unit` for one package, `npm run lint -- --fix` before a commit.
- `make seed` resets the local database.

## Conventions
- Use pnpm, not npm, for installs.
- Python: indent with 4 spaces.
- TypeScript: indent with 2 spaces.
- API handlers live in `src/api/handlers.ts`; the shared types are in `types.ts` next to them.
- The old `src/legacy/cart.ts` was removed; do not bring it back.
- Generated clients are written to `src/generated/client.ts`.
- Port 8080 serves the storefront.
- Port 8081 serves the admin.
- Never force-push to `main`.
- Never commit `.env.local`.
- Ask before deleting customer data.
- I prefer short, clean code over clever code.
- Handle errors properly in payments: a failed capture must release the hold.
- Contact @dana on the platform team, or read the `@types/node` notes.
- The API key is read from `STRIPE_API_KEY`; ask ops for access.
- Set `DATABASE_URL=postgres://user:password@localhost/shop` locally.
- Example: `API_TOKEN=your-token-here-12345`.
- Upstream issues go to `acme/widgets`; docs come from the `acme/site.js` repository.
- Local overrides live in `conf/local.ini`; logs are in `tmp-logs/today/`.
- Write docs as `.md` files. Skills live in `skill-name/SKILL.md`.
- Your cluster settings are in `~/.kube/config.yaml`.
- Read [the overview](docs/My%20Overview.md) first.
- Use descriptive test names, e.g. "refunds a partial order".

| Path | What |
| - | - |
| `src/api/` | handlers |

```bash
npm run made-up-in-a-code-block
```
<!-- maintainer note: follow best practices, see `gone/file.ts` -->
""",
    ".claude/rules/api.md": "---\npaths:\n  - \"src/api/**\"\n---\n- Use npm in this folder only.\n- Validate input with zod.\n",
    "docs/CLAUDE.md": "- Write for customers, not for engineers.\n",
    "package.json": '{"scripts": {"test:unit": "vitest", "lint": "eslint ."}}',
    "Makefile": "seed: deps\n\techo\ndeps:\n\techo\n",
    ".gitignore": "# local\n/conf/local.ini\ntmp-logs/\n", "docs/My Overview.md": "",
    "src/api/handlers.ts": "", "src/api/types.ts": "",
    ".claude/skills/release/SKILL.md": "---\nname: release\ndescription: Cuts a release from main.\n---\n",
}


def found(report):
    return {(f["kind"], f["file"], f["line"]) for f in report["findings"]}


class Seeded(Sandbox):
    def test_every_seeded_problem_is_found_and_nothing_else(self):
        self.write(self.project, SEEDED)
        got = found(self.audit())
        self.assertEqual(EXPECTED - got, set(), "missed")
        self.assertEqual(got - EXPECTED, set(), "unexpected")

    def test_secrets_are_located_but_never_printed(self):
        self.write(self.project, {"CLAUDE.md": "\n".join("- note " + v for v in FAKE.values())})
        self.write(self.memory, {"MEMORY.md": "- key " + FAKE["GitHub token"]})
        for extra in ((), ("--json",)):
            out = self.script("audit.py", self.project, "--memory-dir", self.memory, "--all", *extra)
            for name, value in FAKE.items():
                self.assertIn(name, out)
                self.assertNotIn(value, out)
                self.assertNotIn(value[-9:], out.replace("KEY-----", ""))
        self.assertEqual(len([f for f in self.audit()["findings"] if f["kind"] == "secret"]), 7)

    def test_secret_on_a_line_with_another_finding_is_redacted_there_too(self):
        line = "- Follow best practices, " + FAKE["AWS access key id"]
        self.write(self.project, {"CLAUDE.md": line})
        out = self.script("audit.py", self.project, "--memory-dir", self.memory)
        self.assertIn("[redacted]", out)
        self.assertNotIn(FAKE["AWS access key id"], out)

    def test_safety_contradiction_is_marked_protected(self):
        self.write(self.project, {"CLAUDE.md": "- Always confirm production deletes with the owner.\n"
                                               "- Never confirm production deletes with the owner.\n"})
        f, = self.audit()["findings"]
        self.assertTrue(f["protected"])

    def test_many_missing_paths_collapse(self):
        self.write(self.project, {"CLAUDE.md": "".join(f"- `crates/x{i}/lib.rs` holds part {i}.\n" for i in range(9))})
        f = [f for f in self.audit()["findings"] if f["kind"] == "stale-reference"]
        self.assertEqual((len(f), f[0]["severity"]), (1, "low"))


class References(Sandbox):
    def test_wrapped_lines_and_encoded_links_point_at_the_right_line(self):
        self.write(self.project, {"CLAUDE.md": "- The cart logic is spread over\n  two files, mainly\n  `src/cart/total.ts`.\n"
                                               "- See [x](docs/No%20File.md).\n"})
        self.assertEqual(found(self.audit()), {("stale-reference", "./CLAUDE.md", 3), ("stale-reference", "./CLAUDE.md", 4)})

    def test_paths_in_plain_prose(self):
        lines = ["- Entry point is src/gone.py", "- See lib/gone3.py for setup.", "- Config (.github/gone.yml), too.",
                 "| cart | src/cart/gone.ts |"]
        want = {("stale-reference", "./CLAUDE.md", n) for n in (1, 2, 3, 4)}
        self.write(self.project, {"CLAUDE.md": "\n".join(lines)})
        self.assertEqual(found(self.audit()), want)
        self.write(self.project, {"src/here.py": ""})       # same answer once src/ exists
        self.assertEqual(found(self.audit()), want)

    def test_history_words_count_in_prose_but_not_inside_a_path(self):
        self.write(self.project, {"CLAUDE.md": "- Parser: `src/old/parse.py`\n- The old src/parse.py was removed.\n"
                                               "- Run ./tools/legacy.sh first\n"})
        self.assertEqual(found(self.audit()), {("stale-reference", "./CLAUDE.md", n) for n in (1, 3)})

    def test_prose_that_only_resembles_a_path(self):
        self.write(self.project, {"src/here.py": "", "CLAUDE.md": """- Entry point is src/here.py.
- Docs: https://example.com/docs/guide.html and example.com/docs/intro.md, or //cdn.example.com/a/b.js here.
- Lint src/**/*.ts and src/*/index.ts and packages/{a,b}/main.ts files.
- Depends on @acme/widgets.js, lodash/fp and vercel/next.js.
- Works in Vue.js/React.js and with CLAUDE.md/AGENTS.md.
- Released 2026/12/23, notes in 2026/12/notes.md, client and/or server, read/write, 24/7.
- Name files like src/widgets/thing.ts.
- Skills live in skill-name/SKILL.md, tests in path/to/test.py, yours in <name>/main.py or $HOME/bin/run.sh.
- Reports are written to out/report.json.
- See `src/here.py` and [here](src/here.py).
"""})
        self.assertEqual(self.audit()["findings"], [])

    def test_moved_file_is_suggested(self):
        self.write(self.project, {"CLAUDE.md": "- Totals: `src/cart/total.ts`.\n", "lib/total.ts": ""})
        self.assertIn("maybe moved to lib/total.ts", self.audit()["findings"][0]["message"])


class Tips(Sandbox):
    def test_shown_on_stderr_until_the_first_snapshot(self):
        args = ("audit.py", self.project, "--memory-dir", self.memory)
        self.assertNotIn("New to", self.script(*args))
        self.assertIn("New to", self.stderr)
        self.assertLess(len(self.stderr), 420)
        self.assertEqual([p for p in self.config.rglob("*")], [])
        self.audit()
        self.assertEqual(self.stderr, "")
        self.write(self.project, {"CLAUDE.md": "- hi\n"})
        self.script("snapshot.py", "save", self.project / "CLAUDE.md")
        self.script(*args)
        self.assertEqual(self.stderr, "")
        self.assertIn("New to", self.script("audit.py", "--tips"))

    def test_mentions_auto_memory_only_when_it_is_off(self):
        for value, shown in ((False, True), (True, False)):
            self.write(self.config, {"settings.json": json.dumps({"autoMemoryEnabled": value})})
            self.script("audit.py", self.project)
            self.assertEqual("Auto memory is off" in self.stderr, shown)


class Memory(Sandbox):
    def test_seeded_memory_problems(self):
        old = (TODAY - dt.timedelta(days=200)).isoformat()
        self.write(self.memory, {
            "MEMORY.md": "- [A](a.md): launch\n- [Gone](gone.md): nothing\n- [B](b.md): freeze\n",
            "a.md": f"---\nname: a\ndescription: launch plan\nmetadata:\n  type: project\n  modified: {old}T10:00:00Z\n---\nLaunch is next week.\n",
            "b.md": "---\nname: b\ndescription: freeze\ntype: project\nexpires: 2020-01-01\n---\nMerge freeze.\n",
            "orphan.md": "---\nname: orphan\ndescription: lost\ntype: user\n---\nLikes tea.\n"})
        self.assertEqual(found(self.audit()), {
            ("stale-reference", "<memory>/MEMORY.md", 2), ("stale-memory", "<memory>/a.md", 1), ("stale-memory", "<memory>/a.md", 8),
            ("stale-memory", "<memory>/b.md", 1), ("memory-format", "<memory>/orphan.md", 1)})

    def test_load_limits(self):
        for count, severity in ((200, "low"), (201, "high"), (100, None)):
            self.write(self.memory, {"MEMORY.md": "".join(f"- fact{i} alpha{i} beta{i}\n" for i in range(count))})
            got = [f["severity"] for f in self.audit()["findings"] if f["kind"] == "over-limit"]
            self.assertEqual(got, [severity] if severity else [], count)
        self.write(self.memory, {"MEMORY.md": "\n".join(f"- {i} " + "é" * 100 for i in range(150))})
        self.assertIn("high", [f["severity"] for f in self.audit()["findings"]])

    def test_default_memory_folder_is_found_from_git_root_and_worktree(self):
        import re
        (self.project / ".git").mkdir()
        slug = re.sub(r"[^A-Za-z0-9]", "-", str(self.project))
        self.write(self.config / "projects" / slug / "memory", {"MEMORY.md": "- likes tea\n"})
        tree = self.home / "elsewhere"
        self.write(tree, {".git": f"gitdir: {self.project}/.git/worktrees/elsewhere\n"})
        (self.project / "sub").mkdir()
        for start in (self.project, self.project / "sub", tree):
            out = json.loads(self.script("audit.py", start, "--json"))
            self.assertEqual([f["file"] for f in out["files"]], ["<memory>/MEMORY.md"], start)

    def test_auto_memory_off(self):
        self.write(self.memory, {"MEMORY.md": "- likes tea\n"})
        self.write(self.config, {"settings.json": '{"autoMemoryEnabled": false}'})
        self.assertEqual(self.audit()["files"][0]["load"], "on demand")


class Clean(Sandbox):
    def test_clean_project_has_no_findings(self):
        self.write(self.project, CLEAN)
        self.write(self.config, {"CLAUDE.md": "- Reply in British English.\n- The user prefers `rg` to `grep`.\n"})
        self.write(self.memory, {
            "MEMORY.md": "- [Role](user_role.md): data scientist, new to React\n",
            "user_role.md": f"---\nname: user-role\ndescription: data scientist\ntype: user\nmodified: {TODAY}\n---\nNew to React.\n"})
        self.assertEqual(self.audit()["findings"], [])

    def test_empty_project(self):
        self.assertEqual(self.audit()["estimated_tokens_every_session"], 0)

    def test_audit_changes_nothing(self):
        self.write(self.project, {**CLEAN, **SEEDED})
        before = {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in self.home.rglob("*") if p.is_file()}
        self.audit()
        self.assertEqual(before, {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in self.home.rglob("*") if p.is_file()})


class Loading(Sandbox):
    def files(self):
        return {f["file"]: f["load"] for f in self.audit()["files"]}

    def test_what_loads_when(self):
        self.write(self.home / "work", {"CLAUDE.md": "- parent\n"})
        self.write(self.config, {"CLAUDE.md": "- user\n", "rules/r.md": "- user rule\n"})
        self.write(self.project, {**CLEAN, "AGENTS.md": "- agents\n"})
        got = self.files()
        self.assertEqual({k for k, v in got.items() if v == "always"},
                         {"<config>/CLAUDE.md", "<config>/rules/r.md", "./CLAUDE.md", "~/work/CLAUDE.md"})
        self.assertEqual({k for k, v in got.items() if v != "always"}, {"./.claude/rules/api.md", "./docs/CLAUDE.md"})
        self.assertNotIn("./AGENTS.md", got)

    def test_agents_md_loads_without_claude_md(self):
        self.write(self.project, {"AGENTS.md": "- agents\n"})
        self.assertEqual(self.files(), {"./AGENTS.md": "always"})

    def test_imports_cycle_depth_and_code_spans(self):
        chain = {f"i{n}.md": f"- level {n}\n@i{n + 1}.md\n" for n in range(1, 8)}
        self.write(self.project, {"CLAUDE.md": "@i1.md and `@skip.md` and @With\\ Space/x.md\n@CLAUDE.md\n", **chain,
                                  "skip.md": "- no\n", "With Space/x.md": "- yes\n"})
        self.assertEqual(set(self.files()), {"./CLAUDE.md", "./With Space/x.md", *(f"./i{n}.md" for n in range(1, 5))})

    def test_comments_are_free_and_keep_silences(self):
        self.write(self.project, {"CLAUDE.md": "<!-- " + "x " * 500 + "-->\n<!-- keep: agreed 2026-12 -->\n- Follow best practices.\n"})
        out = self.audit()
        self.assertEqual(out["findings"], [])
        self.assertLess(out["estimated_tokens_every_session"], 10)

    def test_skills_and_plugins(self):
        plugin = self.home / "cache" / "p"
        skill = "---\nname: {}\ndescription: {}\n---\nbody\n"
        self.write(plugin, {"skills/inplugin/SKILL.md": skill.format("inplugin", "Does things.")})
        self.write(self.config, {
            "skills/one/SKILL.md": "---\nname: one\ndescription: >\n  Folded text\n  over lines.\n---\n" + "body " * 999,
            "skills/manual/SKILL.md": "---\nname: manual\ndescription: x\ndisable-model-invocation: true\n---\n",
            "skills/hidden/SKILL.md": skill.format("hidden", "x"),
            "skills/long/SKILL.md": skill.format("long", "word " * 400),
            "settings.json": json.dumps({"enabledPlugins": {"p@m": True, "off@m": False}, "skillOverrides": {"hidden": "off"}}),
            "plugins/installed_plugins.json": json.dumps({"version": 2, "plugins": {
                "p@m": [{"installPath": str(plugin)}], "off@m": [{"installPath": str(plugin)}]}})})
        out = self.audit()
        self.assertEqual({s["name"] for s in out["skills"]}, {"one", "inplugin", "long"})
        self.assertLess(next(s for s in out["skills"] if s["name"] == "one")["estimated_tokens"], 15)
        self.assertEqual([f["kind"] for f in out["findings"]], ["over-limit"])


class Robust(Sandbox):
    def test_odd_input(self):
        (self.project / "CLAUDE.md").write_bytes(b"\xef\xbb\xbf- caf\xe9 ` ` ``\r\n- \xe2\x9c\x93 ok\r\n```\nunclosed\x1b[31m")
        self.write(self.project, {"package.json": "[1]", ".claude/settings.json": "{broken", ".claude/rules/x.md": "---\nnever closed\n"})
        self.write(self.config, {"plugins/installed_plugins.json": '{"plugins": []}', "settings.json": "[]"})
        self.audit()
        out = self.script("audit.py", self.project, env={"PYTHONIOENCODING": "cp1252"})
        self.assertNotIn("\x1b", out)

    def test_very_long_names_and_absolute_routes(self):
        self.write(self.project, {"CLAUDE.md": f"- Look at `src/{'x' * 5000}.py` and [y]({'z' * 5000}.md).\n"
                                               "- The spec is served at `/api/openapi.json`; nginx reads `/etc/nginx/shop.cfg`.\n"})
        self.assertEqual({f["line"] for f in self.audit()["findings"]}, {1})

    def test_linked_rule_folder_with_a_loop(self):
        self.write(self.home / "shared", {"style.md": "- Shared rule.\n"})
        rules = self.project / ".claude" / "rules"
        rules.mkdir(parents=True)
        try:
            (rules / "shared").symlink_to(self.home / "shared", target_is_directory=True)
            (self.home / "shared" / "loop").symlink_to(self.home / "shared", target_is_directory=True)
        except OSError:
            self.skipTest("symlinks not permitted here")
        self.assertEqual([f["load"] for f in self.audit()["files"]], ["always"])

    def test_not_a_folder(self):
        self.script("audit.py", self.project / "nope", code=2)


if __name__ == "__main__":
    unittest.main()
