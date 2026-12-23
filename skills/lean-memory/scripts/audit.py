#!/usr/bin/env python3
"""Report what Claude Code loads as standing context, and what in it looks wrong.

Read-only: this script never writes, runs a subprocess, or uses the network.
Token counts are estimates from character counts; `/context` has the real ones.
Findings are candidates for a person to judge, not verdicts.
"""
from __future__ import annotations

import argparse
import datetime as dt
import fnmatch
import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import unquote

SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", "target",
             ".next", "vendor", ".tox", ".mypy_cache", ".pytest_cache", "worktrees", "coverage"}
SOFT_DIRS = {"dist", "build", "target", "vendor", "coverage"}   # usually output, sometimes source
WALK_LIMIT = 200_000          # files indexed before giving up on "does this file exist"
MEMORY_LINES, MEMORY_BYTES = 200, 25_000   # documented load limit of MEMORY.md
CLAUDE_MD_LINES = 200       # documented target per CLAUDE.md
ON_DEMAND_CHARS = 40_000    # documented cut-off for on-demand files at a 200K window
SKILL_DESC_CHARS = 1536     # documented cap per skill listing entry
STALE_DAYS = 90
SEVERITY = {"high": 0, "medium": 1, "low": 2}

SECRET_PATTERNS = [
    ("private key", r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----"),
    ("Anthropic key", r"\bsk-ant-[A-Za-z0-9_-]{16,}"),
    ("OpenAI-style key", r"\bsk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{24,}"),
    ("AWS access key id", r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    ("GitHub token", r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})"),
    ("GitLab token", r"\bglpat-[A-Za-z0-9_-]{20,}"),
    ("Slack token", r"\bxox[abeoprs]-[A-Za-z0-9-]{12,}"),
    ("Google API key", r"\bAIza[0-9A-Za-z_-]{35}"),
    ("Stripe key", r"\b[rs]k_(?:live|test)_[0-9A-Za-z]{16,}"),
    ("JWT", r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{8,}"),
    ("password in URL", r"\b[a-z][a-z0-9+.-]*://[^\s/:@<>{}$]+:(?P<v>[^\s/@<>{}$]{4,})@"),
    ("credential assignment",
     r"(?i)\b[\w-]*(?:password|passwd|secret|api[_-]?key|access[_-]?key|auth[_-]?token|token)\b"
     r"[\"'`]*\s*(?:=|:|\bis\b)\s*[\"'`]*(?P<v>[^\s\"'`,;<>(){}$]{8,})"),
]
SECRET_RES = [(n, re.compile(p)) for n, p in SECRET_PATTERNS]
PLACEHOLDER = re.compile(
    r"(?i)x{4,}|\*{3,}|\.{3}|your|example|placeholder|change.?me|redacted|dummy|sample|<|\$|^(?:postgres|password|secret)$")

# Lines on these subjects are never offered for removal on the grounds that they look unnecessary.
PROTECTED = re.compile(
    r"(?i)\b(?:secur\w*|secrets?|credentials?|passwords?|api keys?|tokens?|encrypt\w*|sanitiz\w*|inject\w*|"
    r"vulnerab\w*|auth\w*|permissions?|approv\w*|confirm\w*|ask (?:me |us |the user |first|before)|"
    r"destructive|delet\w*|drop(?:s|ping)? (?:the )?(?:table|database)|rm -rf|force.?push\w*|production|prod|"
    r"backups?|migrations?|complian\w*|legal\w*|licen[sc]\w*|gdpr|hipaa|pci|sox|pii|phi|privacy|personal data|"
    r"customer data|patients?|safety|audit log\w*|payments?|live trad\w*|real money|\.env)\b|(?<!\w)\.env\b")
PREFERENCE = re.compile(r"(?i)\b(?:I|we|the user|user)(?:'d)? (?:strongly )?(?:prefers?|likes?|wants?|hates?|"
                        r"dislikes?|asked|needs?|would (?:like|rather)|don't want)\b|\bmy preference\b")

DEFAULTS = [(re.compile(p, re.I), why) for p, why in [
    (r"\b(?:write|produce|generate|keep)\b.{0,25}\b(?:clean|readable|maintainable|high.quality|elegant)\b.{0,30}\bcode\b",
     "asks for good code without saying what good means here"),
    (r"\bfollow (?:the )?(?:industry |coding |software |established |general )*best practices\b(?! (?:in|from|doc|defined|described|listed|outlined|below|at)|:)",
     "names no practice"),
    (r"\byou are (?:an? |the )?(?:\w+[- ]){0,3}(?:expert|senior|world.class|10x|experienced|skilled)\b", "persona line"),
    (r"\bthink (?:step.by.step|carefully|hard|deeply)\b|\btake a deep breath\b", "generic reasoning prompt"),
    (r"\b(?:use|choose|pick|give)\b.{0,20}\b(?:meaningful|descriptive|clear)\b.{0,25}\bnames?\b",
     "generic naming advice"),
    (r"\b(?:handle|manage) (?:all )?(?:errors?|exceptions?|edge cases?) (?:properly|gracefully|appropriately|correctly)\b",
     "generic error handling advice"),
    (r"\b(?:do not|don't|never|avoid) (?:hallucinat\w*|mak(?:e|ing) (?:things|stuff|facts) up|invent(?:ing)? (?:facts|apis?))\b",
     "generic honesty prompt"),
    (r"\bread (?:the |a |each |any |every )?(?:relevant |existing |whole |entire )*(?:files?|code) before (?:you )?"
     r"(?:edit|modif|chang|writ|mak)", "already part of how the editing tool works"),
    (r"\bdouble.?check (?:your|all) (?:work|code|answers?|changes)\b", "names no check to run"),
    (r"\b(?:add|write|include) (?:helpful |clear |appropriate |useful )?comments (?:where|when|if|as) "
     r"(?:needed|necessary|appropriate|helpful)\b", "leaves the decision to judgement anyway"),
    (r"\b(?:don't repeat yourself|avoid (?:code )?duplicat\w+(?: code)?|follow (?:the )?(?:dry|solid|kiss))\b",
     "general programming advice"),
    (r"\bmake sure (?:that )?(?:the |your |all )?code (?:works|compiles|runs|is correct)\b", "names no check to run"),
]]
SHOUT = re.compile(r"\b(?:MUST(?: NOT)?|NEVER|ALWAYS|IMPORTANT|CRITICAL|MANDATORY|REQUIRED|FORBIDDEN|"
                   r"DO NOT|DON'T|ABSOLUTELY|UNDER NO CIRCUMSTANCES|WARNING)\b")
RELATIVE_DATE = re.compile(r"(?i)\b(?:yesterday|today|tomorrow|tonight|(?:last|next|this) (?:week|month|sprint|quarter|"
                           r"monday|tuesday|wednesday|thursday|friday)|recently|a few (?:days|weeks) ago)\b")
HISTORICAL = re.compile(r"(?i)\b(?:removed|deleted|deprecated|legacy|formerly|renamed|no longer|used to|old|moved|"
                        r"gone|does(?:n't| not) exist|there is no|obsolete|previously)\b")
# Words shortly before a path that mean it is an example, an output, or somewhere else.
NOT_A_POINTER = re.compile(r"(?i)(?:\b(?:creat\w*|generat\w*|outputs?|written|writes?|saves?|emits?|produces?|e\.g|i\.e|examples?|"
                           r"such as|like|called|named?|naming|if (?:it |they )?exists?|optional\w*|gitignored|never|don't|avoid|"
                           r"no|not|instead of|mirrors?|adding|add(?: a| an)?(?: new)?|new|format|"
                           r"pattern|template|convention\w*|installs?|download\w*|copy)\b|\u2192|->|=>)[^.;]{0,30}$|\b(?:repo(?:sitory)?|fork of|github)\s*[(\[]?$")
NOT_A_POINTER_AFTER = re.compile(r"(?i)^\s*\(?(?:if (?:it |they )?(?:exists?|present)|repo(?:sitory)?\b|fork\b|when present)")
CONVENTION = re.compile(r"(?i)(?:kebab|camel|snake|pascal)[-_]?case|^(?:foo|bar|baz|example|sample)\b|^(?:my|your|some|new)[-_]|"
                        r"^(?:skill|component|feature|module|package|file|test|plugin|rule)[-_]?name\b|^\.env|x{3}|nnn|yyyy")

# Mutually exclusive choices. Two standing lines that assert different members are contradiction candidates.
CHOICES = {
    "package manager": {"npm": r"\bnpm\b(?! (?:package|registry|audit|publish))", "yarn": r"\byarn\b",
                        "pnpm": r"\bpnpm\b", "bun": r"\bbun\b"},
    "Python environment tool": {"pip": r"\bpip\b", "poetry": r"\bpoetry\b", "uv": r"\buv\b", "pipenv": r"\bpipenv\b"},
    "indent character": {"tabs": r"\btabs\b(?! \w*bar)", "spaces": r"\bspaces\b|\b\d.space\b"},
    "indent width": {"2": r"\b(?:2|two)[- ]spaces?\b", "4": r"\b(?:4|four)[- ]spaces?\b",
                     "8": r"\b(?:8|eight)[- ]spaces?\b"},
    "quote style": {"single": r"\bsingle[- ]quotes?\b", "double": r"\bdouble[- ]quotes?\b"},
    "export style": {"named": r"\bnamed exports?\b", "default": r"\bdefault exports?\b"},
    "merge style": {"squash": r"\bsquash\b", "rebase": r"\brebas(?:e|ing)\b", "merge commit": r"\bmerge commits?\b"},
}
CHOICE_RES = {g: {k: re.compile(p, re.I) for k, p in m.items()} for g, m in CHOICES.items()}
ASSERTS = re.compile(r"(?i)\b(?:use|uses|using|prefer|prefers|always|only|indent\w*|must|should|run|install|stick)\b")
REJECTS = re.compile(r"(?i)(?:\bnot?|\bnever|\bdon't(?: use)?|\bdo not(?: use)?|\binstead of|\bover|\brather than|\bavoid\w*|"
                     r"\bwithout|\bban\w*|\bno longer|\bexcept)\s+(?:\w+\s+){0,2}[`'\"*]*$")
QUALIFIER = re.compile(r"(?i)\b(?:python|javascript|typescript|js|ts|jsx|tsx|go|golang|rust|java|kotlin|swift|ruby|php|"
                       r"css|scss|html|sql|yaml|json|markdown|shell|bash|makefiles?|c\+\+|c#|frontend|backend|server|client|"
                       r"tests?|docs|scripts?|ci|docker|infra|terraform|mobile|web|api|monorepo|legacy)\b|[\w.-]+/")
NEGATIVE = re.compile(r"(?i)\b(?:never|not|don't|do not|avoid|no|without|stop|forbidden|disallow\w*|can't|cannot)\b")
STOP = set("a an the to of in on at for and or is are be it this that these those with by from as we you your our all any "
           "always never not don't do does should must use using used when if no will can may please make sure every each "
           "avoid prefer only into than then them they its i".split())
WORD = re.compile(r"[a-z0-9_][a-z0-9_.+#/-]*[a-z0-9_+#]|[a-z0-9]")
FILE_EXT = r"(?:py|js|jsx|ts|tsx|mjs|cjs|mts|cts|go|rs|rb|java|kt|swift|c|cc|cpp|h|hpp|cs|php|sh|ps1|bat|sql|md|mdx|mdc|rst|txt|json|" \
           r"jsonc|json5|ya?ml|toml|ini|cfg|html|css|scss|vue|svelte|proto|graphql|prisma|tf|lock|ipynb|csv)"
PATHLIKE = re.compile(r"^(?:~|\.{1,2}|[A-Za-z]:)?[\\/]?[\w.@+()\[\]-]+(?:[\\/][\w.@+()\[\]-]+)*[\\/]?$")

# A path in plain prose needs a slash and a known extension; anything looser is mostly package names and "and/or".
BARE_PATH = re.compile(r"(?<![\w`/\\@:.~$<>{}*%=+#&?\[\]-])((?:\.{1,2}/|~/)?(?:[\w.-]+/)+[\w.-]*\w\." + FILE_EXT
                       + r")(?![\w/\\*<>{}$%=\[-]|\.\w)")
JS_NAMES = re.compile(r"(?i)^(?:next|node|vue|react|nuxt|three|d3|express|ember|backbone|chart|discord|socket|p5|alpine|"
                      r"day|moment|solid|astro|nest|electron)\.js$")


def bare_paths(text):
    """Yield (offset, path) for paths written without backticks, ignoring code spans, links and URLs."""
    blank = lambda m: " " * len(m.group(0))
    text = re.sub(r"`[^`]*`|\[[^\]]*\]\([^)]*\)|\b[a-zA-Z][\w+.-]*://\S+", blank, text)
    for m in BARE_PATH.finditer(text):
        *folders, name = m.group(1).split("/")
        first = folders[0]
        if any(re.search(r"\." + FILE_EXT + "$", f, re.I) for f in folders) or JS_NAMES.match(name):
            continue        # Vue.js/React.js, CLAUDE.md/AGENTS.md, vercel/next.js
        if first.isdigit() or re.match(r"[\w-]+(?:\.[\w-]+)+$", first):
            continue        # 2026/12/notes.md, example.com/page.html
        yield m.start(), m.group(1)


def read_text(path):
    try:
        return path.read_bytes().decode("utf-8-sig", errors="replace").replace("\r\n", "\n")
    except OSError:
        return None


def md_files(folder):
    """Every .md file, following linked folders as Claude Code does, without looping."""
    out, seen = [], set()
    for root, dirs, names in os.walk(folder, followlinks=True):
        real = os.path.realpath(root)
        if real in seen:
            dirs[:] = []
            continue
        seen.add(real)
        out += [Path(root) / n for n in names if n.endswith(".md")]
    return sorted(out)


def load_json(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def estimate_tokens(text):
    """Rough: 4 characters per token, 1 per character outside Latin scripts."""
    wide = sum(1 for c in text if ord(c) > 0x2E7F)
    return (len(text) - wide + 3) // 4 + wide


def frontmatter(text):
    """Return (flat dict, number of lines consumed). Enough YAML for skills, rules and memory files."""
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        return {}, 0
    end = next((i for i, l in enumerate(lines[1:], 1) if l.strip() == "---"), None)
    if end is None:
        return {}, 0
    data, key = {}, None
    for line in lines[1:end]:
        m = re.match(r"^\s*([A-Za-z_][\w-]*):(?:\s+(.*))?$", line)
        if m and not (key and data.get(key, "").startswith("\0")
                      and line.startswith((" ", "\t")) and m.group(1) not in ("type", "modified", "expires")):
            key, value = m.group(1), (m.group(2) or "").strip()
            data[key] = "\0" if re.fullmatch(r"[>|][+-]?", value) else value.strip("\"'")
        elif key and line.strip():
            data[key] = (data[key] + " " + line.strip()).strip()
    return {k: v.lstrip("\0").strip() for k, v in data.items()}, end + 1


class Doc:
    def __init__(self, path, scope, load, text, project_refs=True):
        self.path, self.scope, self.load, self.raw = path, scope, load, text
        self.project_refs = project_refs
        self.meta, skip = frontmatter(text)
        self.lines = text.split("\n")
        self.units, self.keep, self.body, self.tree_line = [], set(), "", 0
        self._parse(skip)
        self.tokens = estimate_tokens(self.body)

    def _parse(self, skip):
        """Split into instruction units (a bullet or paragraph with its wrapped lines), dropping what never loads."""
        fence, comment, heading, unit, keep_next, body, tree = None, False, "", None, False, [], 0
        for n, line in enumerate(self.lines, 1):
            if n <= skip:
                continue
            s = line.strip()
            if comment:
                comment = "-->" not in s
                continue
            if fence is None and s.startswith("<!--"):
                keep_next = keep_next or bool(re.match(r"<!--\s*keep\b", s, re.I))
                comment = "-->" not in s
                unit = None
                if comment or s.endswith("-->"):
                    continue
            body.append(line)
            m = re.match(r"(`{3,}|~{3,})", s)
            if m:
                if fence is None:
                    fence = m.group(1)
                elif s.startswith(fence):
                    fence = None
                unit = None
                continue
            tree = tree + 1 if re.search(r"[├└]──", line) else 0
            if tree == 4:
                self.tree_line = n
            if fence:
                continue
            if not s:
                unit = None
            elif s.startswith("#"):
                heading, unit = s.lstrip("# "), None
            elif s.startswith("|") or tree:
                unit = None
                self.units.append({"line": n, "text": s, "heading": heading, "table": True})
            elif unit is None or re.match(r"(?:[-*+]|\d+[.)])\s", s) or line[0] not in " \t" \
                    and unit["text"][-1] in ".!:" and not s[0].islower():
                unit = {"line": n, "text": re.sub(r"^(?:[-*+]|\d+[.)])\s+(?:\[[ x]\]\s+)?", "", s), "heading": heading,
                        "table": False}
                self.units.append(unit)
                if keep_next:
                    self.keep.add(n)
                    keep_next = False
            else:
                unit["text"] += " " + s
        self.body = "\n".join(body)

    def line_of(self, unit, needle):
        """A wrapped instruction spans lines; point at the one holding the needle."""
        span = range(unit["line"], min(unit["line"] + 40, len(self.lines) + 1))
        return next((n for n in span if needle in self.lines[n - 1]), unit["line"])


def imports_in(doc):
    """@path imports outside code spans. Yields (line, path string)."""
    for u in doc.units:
        text = re.sub(r"`[^`]*`", " ", u["text"])
        for m in re.finditer(r"(?:^|(?<=[\s(]))@((?:\\ |[^\s`\\)])+)", text):
            yield doc.line_of(u, m.group(1)), m.group(1).replace("\\ ", " ").rstrip(".,;:")


class Audit:
    def __init__(self, project, config, memory_dir=None, include_user=True):
        self.project, self.config, self.include_user = project, config, include_user
        self.docs, self.skills, self.findings, self.notes, self.seen = [], [], [], [], set()
        self.settings = {}
        sources = ([config / "settings.json"] if include_user else []) + [
            project / ".claude" / "settings.json", project / ".claude" / "settings.local.json"]
        for src in sources:
            for k, v in load_json(src).items():
                both = isinstance(v, dict) and isinstance(self.settings.get(k), dict)
                self.settings[k] = {**self.settings[k], **v} if both else v
        self.index_project()
        self.collect_instructions()
        self.collect_memory(memory_dir)
        self.collect_skills()

    # ---- discovery -------------------------------------------------------------------------------------------------
    def index_project(self):
        self.files, self.by_name, self.complete, self.scripts, self.targets = set(), {}, True, set(), set()
        self.packages = self.makefiles = 0
        lines = [l.strip() for l in (read_text(self.project / ".gitignore") or "").split("\n")]
        lines = [l for l in lines if l and l[0] not in "#!"]
        self.anchored = {l.strip("/") for l in lines if l.startswith("/")}
        self.gitignore = {l.strip("/") for l in lines} - {"*", "**", ""}
        self.nested = []
        soft = 0
        for root, dirs, names in os.walk(self.project):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS or d in SOFT_DIRS and soft < 20000]
            in_soft = not SOFT_DIRS.isdisjoint(Path(root).relative_to(self.project).parts)
            soft += len(names) if in_soft else 0
            rel = Path(root).relative_to(self.project).as_posix()
            prefix = "" if rel == "." else rel + "/"
            for name in list(names) + [d + "/" for d in dirs]:
                self.files.add((prefix + name).lower())
                self.by_name.setdefault(name.rstrip("/").lower(), []).append(prefix + name)
            if in_soft:
                continue
            if "package.json" in names:
                self.packages += 1
                scripts = load_json(Path(root) / "package.json").get("scripts")
                self.scripts.update(scripts if isinstance(scripts, dict) else {})
            for mk in names:
                if mk in ("Makefile", "makefile", "GNUmakefile") or mk.endswith(".mk"):
                    self.makefiles += 1
                    text = read_text(Path(root) / mk) or ""
                    self.targets.update(t for g in re.findall(r"(?m)^([\w./%\- ]+?)\s*:(?!=)", text) for t in g.split())
                    self.dynamic_make = getattr(self, "dynamic_make", False) or bool(
                        re.search(r"(?m)^-?include\b|%.*:|\$\([\w-]+\)\s*:", text))
            if prefix and not rel.startswith(".claude"):
                self.nested += [Path(root) / n for n in names if n in ("CLAUDE.md", "CLAUDE.local.md")]
            if len(self.files) > WALK_LIMIT:
                self.complete = False
                self.notes.append(f"Project has over {WALK_LIMIT} files; missing-reference checks were skipped.")
                break

    def ignored(self, ref):
        """Simple reading of the root .gitignore: an ignored file may be missing here and present for someone else."""
        parts = ref.strip("/").split("/")
        parts = parts[1:] if parts[0] == "." else parts
        for pattern in self.gitignore:
            depth = pattern.count("/") + 1
            tries = ["/".join(parts[:depth])] if depth > 1 or pattern in self.anchored else parts
            if any(fnmatch.fnmatch(x, pattern) for x in tries):
                return True
        return False

    def add(self, path, scope, load, project_refs=True, depth=0):
        if str(path).startswith(("\\\\", "//")):
            return None
        try:
            real = path.resolve()
        except (OSError, RuntimeError):
            return None
        if real in self.seen or not os.path.isfile(path):
            return None
        text = read_text(path)
        if text is None:
            self.notes.append(f"Could not read {self.show(path)}")
            return None
        self.seen.add(real)
        doc = Doc(path, scope, load, text, project_refs)
        self.docs.append(doc)
        if scope == "memory":
            return doc
        for line, target in imports_in(doc):
            dest = Path(os.path.expanduser(target))
            dest = dest if dest.is_absolute() else path.parent / dest
            if os.path.isfile(dest):
                if depth < 4:
                    self.add(dest, "import", load, project_refs, depth + 1)
            elif re.search(r"\." + FILE_EXT + r"$", target) and ("/" in target or target.endswith(".md")) \
                    and not re.match(r"[\w.-]+/[\w.-]+\.js$", target):     # @scope/name.js is a package
                self.find("medium", "stale-reference", doc, line, f"@import target does not exist: {target}")
        return doc

    def add_rules(self, folder, scope, project_refs):
        if os.path.isdir(folder):
            for path in md_files(folder):
                meta, _ = frontmatter(read_text(path) or "")
                self.add(path, scope, "on demand" if meta.get("paths") else "always", project_refs)

    def collect_instructions(self):
        managed = {"darwin": "/Library/Application Support/ClaudeCode/CLAUDE.md",
                   "win32": r"C:\Program Files\ClaudeCode\CLAUDE.md"}.get(sys.platform, "/etc/claude-code/CLAUDE.md")
        if self.include_user:
            self.add(Path(managed), "managed", "always", False)
            self.add(self.config / "CLAUDE.md", "user", "always", False)
            self.add_rules(self.config / "rules", "user rule", False)
        chain = [self.project]
        if self.include_user:
            chain += [p for p in self.project.parents if p != Path(p.anchor)]
        chain.reverse()
        names = ("CLAUDE.md", ".claude/CLAUDE.md", "CLAUDE.local.md")
        for folder in chain:
            if folder / ".claude" == self.config:
                continue
            for name in names:
                self.add(folder / name, "project" if folder == self.project else "parent", "always")
            self.add_rules(folder / ".claude" / "rules", "rule", True)
        has_claude_md = any(d.scope in ("project", "parent") for d in self.docs)
        option = str(self.settings.get("pluginConfigs", {}))
        for folder in chain:
            for name in ("AGENTS.md", ".claude/AGENTS.md"):
                if not has_claude_md or "claude-md-and-agents-md" in option:
                    self.add(folder / name, "project" if folder == self.project else "parent", "always")
                elif os.path.isfile(folder / name) and (folder / name).resolve() not in self.seen \
                        and read_text(folder / name) not in {d.raw for d in self.docs}:
                    self.notes.append(f"{self.show(folder / name)} exists but Claude Code does not load it by default "
                                      "while a CLAUDE.md is present; import it with @AGENTS.md if it should count.")
        for path in self.nested:
            self.add(path, "subdirectory", "on demand")

    def collect_memory(self, given):
        self.memory_dir, custom = given, self.settings.get("autoMemoryDirectory")
        if not given and custom and self.include_user:
            self.memory_dir = Path(os.path.expanduser(custom))
        if not self.memory_dir:
            if not self.include_user:
                return
            slug = re.sub(r"[^A-Za-z0-9]", "-", str(git_root(self.project) or self.project))
            self.memory_dir = self.config / "projects" / slug / "memory"
        if not os.path.isdir(self.memory_dir):
            self.notes.append(f"No auto memory found at {self.show(self.memory_dir)} (pass --memory-dir if it is elsewhere).")
            return
        off = self.settings.get("autoMemoryEnabled") is False or os.environ.get("CLAUDE_CODE_DISABLE_AUTO_MEMORY") == "1"
        if off:
            self.notes.append("Auto memory is switched off, so MEMORY.md is not loaded.")
        index = self.add(self.memory_dir / "MEMORY.md", "memory", "on demand" if off else "always")
        topics = [self.add(p, "memory", "on demand") for p in md_files(self.memory_dir) if p.name != "MEMORY.md"]
        self.check_memory(index, [t for t in topics if t])

    def collect_skills(self):
        roots = [("project", self.project / ".claude" / "skills")]
        if self.include_user:
            roots.insert(0, ("user", self.config / "skills"))
            enabled = self.settings.get("enabledPlugins", {})
            plugins = load_json(self.config / "plugins" / "installed_plugins.json").get("plugins", {})
            for name, entries in (plugins.items() if isinstance(plugins, dict) else []):
                if isinstance(enabled, dict) and not enabled.get(name):
                    continue
                paths = {e.get("installPath") for e in (entries if isinstance(entries, list) else [entries])
                         if isinstance(e, dict)}
                roots += [(name, Path(p) / "skills") for p in sorted(p for p in paths if p)]
        overrides = self.settings.get("skillOverrides", {})
        for source, root in roots:
            for path in sorted(root.glob("*/SKILL.md")) if os.path.isdir(root) else []:
                meta, _ = frontmatter(read_text(path) or "")
                name = meta.get("name") or path.parent.name
                state = overrides.get(name, "on") if isinstance(overrides, dict) else "on"
                if meta.get("disable-model-invocation", "").lower() == "true" or state in ("off", "user-invocable-only"):
                    continue
                desc = "" if state == "name-only" else (
                    meta.get("description", "") + " " + meta.get("when_to_use", "")).strip()
                self.skills.append({"name": name, "source": source, "path": path, "description": desc,
                                    "tokens": estimate_tokens(name + desc[:SKILL_DESC_CHARS])})
                if len(desc) > SKILL_DESC_CHARS:
                    self.find("medium", "over-limit", path, 1, f"skill `{name}`: description is {len(desc)} characters; "
                              f"text after {SKILL_DESC_CHARS} is cut from the listing")
        for i, a in enumerate(self.skills):
            for b in self.skills[i + 1:]:
                if a["name"] == b["name"] and a["description"] == b["description"] and a["description"]:
                    self.find("medium", "duplicate", b["path"], 1,
                              f"skill `{a['name']}` is installed twice ({a['source']} and {b['source']})")
                elif len(words(a["description"])) >= 6 and similar(a["description"], b["description"]) >= 0.6:
                    self.find("low", "duplicate", b["path"], 1,
                              f"skills `{a['name']}` and `{b['name']}` have similar descriptions and may compete to trigger")

    # ---- checks ----------------------------------------------------------------------------------------------------
    def show(self, path):
        text = os.path.normpath(str(path))
        for base, label in ((self.memory_dir if hasattr(self, "memory_dir") else None, "<memory>"),
                            (self.project, "."), (self.config, "<config>"), (Path.home(), "~")):
            if base and (text == str(base) or text.startswith(str(base) + os.sep)):
                return (label + text[len(str(base)):]).replace("\\", "/")
        return text.replace("\\", "/")

    def find(self, severity, kind, where, line, message, text="", protected=False):
        path = where.path if isinstance(where, Doc) else where
        self.findings.append({"severity": severity, "kind": kind, "file": self.show(path), "line": line,
                              "message": redact(message), "text": clip(redact(text)), "protected": protected})

    def run(self):
        for doc in self.docs:
            self.check_secrets(doc)
            if doc.scope != "memory":
                self.check_size(doc)
                self.check_wording(doc)
            if self.complete:
                self.check_references(doc)
        self.check_pairs()
        self.findings.sort(key=lambda f: (SEVERITY[f["severity"]], f["kind"], f["file"], f["line"]))
        return self

    def check_secrets(self, doc):
        for n, line in enumerate(doc.lines, 1):
            name = secret_in(line)
            if name:
                self.find("high", "secret", doc, n, f"possible {name}; value not shown. If real, rotate it, then remove it")

    def check_size(self, doc):
        count = len([l for l in doc.body.split("\n")])
        if doc.load == "always" and count > CLAUDE_MD_LINES:
            self.find("medium", "over-limit", doc, 1, f"{count} lines load every session (documented target: under "
                      f"{CLAUDE_MD_LINES}). Path-scoped rules or a skill load on demand; @imports do not save context")
        if doc.load == "on demand" and len(doc.body) > ON_DEMAND_CHARS:
            self.find("medium", "over-limit", doc, 1, f"{len(doc.body)} characters; with a 200K window only the first "
                      f"{ON_DEMAND_CHARS} arrive")
        if doc.tree_line:
            self.find("low", "derivable", doc, doc.tree_line, "directory tree: Claude can list files, and a tree goes stale")

    def check_wording(self, doc):
        shouted, total = 0, 0
        for u in doc.units:
            total += 1
            text = u["text"]
            if SHOUT.search(text) and text.upper() != text:
                shouted += 1
            if u["line"] in doc.keep or u["table"] or PROTECTED.search(text) or PREFERENCE.search(text) or len(text) > 220 \
                    or text.endswith(":") or re.search(r"`|e\.g\.|such as", text):
                continue
            for rx, why in DEFAULTS:
                if rx.search(text):
                    self.find("low", "default-behaviour", doc, u["line"], f"probably adds nothing: {why}", text)
                    break
        if shouted >= 5 and shouted / total >= 0.2:
            self.find("low", "shouting", doc, 1, f"{shouted} of {total} instructions use MUST/NEVER/ALWAYS/IMPORTANT-style "
                      "capitals. When everything is urgent nothing is; keep it for the few that are, and give the reason")

    def check_references(self, doc):
        missing = []
        for u in doc.units:
            text = u["text"]
            index = doc.scope == "memory" and doc.path.name == "MEMORY.md"
            prose = re.sub(r"`[^`]*`|\]\([^)]*\)|\S+/\S+", " ", text)      # a path may itself contain "old" or "legacy"
            if u["line"] in doc.keep or HISTORICAL.search(prose) and not index:
                continue
            for raw in re.findall(r"`([^`\n]+)`", text):
                span = raw.strip()
                problem = self.stale_command(span) if doc.project_refs else None
                if problem:
                    self.find("medium", "stale-reference", doc, doc.line_of(u, span), problem, text)
                    continue
                at = text.index("`" + raw + "`")
                if not NOT_A_POINTER.search(text[max(0, at - 60):at]) \
                        and not NOT_A_POINTER_AFTER.match(text[at + len(raw) + 2:]):
                    problem = self.stale_path(span, doc)
                    if problem and problem not in {m[1] for m in missing}:
                        missing.append((doc.line_of(u, span), problem, text))
            for at, ref in bare_paths(text):
                if not NOT_A_POINTER.search(text[max(0, at - 60):at]) and not NOT_A_POINTER_AFTER.match(text[at + len(ref):]):
                    problem = self.stale_path(ref, doc)
                    if problem and problem not in {m[1] for m in missing}:
                        missing.append((doc.line_of(u, ref), problem, text))
            for target in re.findall(r"\[[^\]]*\]\(([^)\s]+)\)", text):
                target = unquote(target.split("#")[0])
                if target and "://" not in target and not target.startswith(("mailto:", "/", "#")):
                    if re.search(r"\." + FILE_EXT + "$", target) and not os.path.exists(doc.path.parent / target) \
                            and not os.path.exists(self.project / target):
                        self.find("medium", "stale-reference", doc, doc.line_of(u, target), f"link target does not exist: {target}", text)

        if len(missing) > 4:    # that many at once is usually another repository, or a folder that was renamed
            lines = ", ".join(str(n) for n in sorted({m[0] for m in missing})[:8])
            self.find("low", "stale-reference", doc, missing[0][0], f"{len(missing)} paths do not exist here (lines {lines}); "
                      f"they may belong to another repository. First: {missing[0][1]}")
        else:
            for line, problem, text in missing:
                self.find("medium", "stale-reference", doc, line, problem, text)

    def stale_command(self, span):
        m = re.match(r"(?:npm|pnpm|yarn|bun) run ([\w:.-]+)", span)
        if m and self.packages and m.group(1) not in self.scripts:
            return f"no package.json script named `{m.group(1)}`"
        m = re.match(r"make ([a-z][\w.-]*)(?:\s|$)", span)
        if m and self.makefiles and not getattr(self, "dynamic_make", False) and m.group(1) not in self.targets \
                and m.group(1).lower() not in self.files:
            return f"no Makefile target named `{m.group(1)}`"
        return None

    def stale_path(self, span, doc):
        parts = span.split()
        if not parts:
            return None
        if len(parts) > 1:      # a command: only judge a script handed to an interpreter
            if parts[0] in ("python", "python3", "node", "bash", "sh", "ruby", "tsx", "ts-node"):
                parts = [parts[1]]
            elif parts[0].startswith("./"):
                parts = [parts[0]]
            else:
                return None
        ref = re.sub(r"(?::\d+(?:-\d+)?|#.*|:[A-Za-z_]\w*(?:\(\))?)$", "", parts[0]).rstrip(",;")
        if not PATHLIKE.match(ref) or ref.startswith(("//", "\\\\", "@")):
            return None
        has_ext = bool(re.search(r"\." + FILE_EXT + "$", ref))
        rooted = ref.startswith("~") or bool(re.match(r"^[A-Za-z]:[\\/]", ref)) or ref.startswith("/")
        if rooted:
            if ref.startswith("~") and doc.project_refs and doc.scope != "memory":
                return None     # shared file, someone else's home folder
            windows_path = bool(re.match(r"^[A-Za-z]:", ref))
            if ref.startswith("/") and not has_ext or ref.startswith("/") and os.name == "nt" \
                    or windows_path and os.name != "nt" or not has_ext and not ref.startswith("~/"):
                return None
            if ref.startswith("/") and doc.project_refs and os.path.exists(self.project / ref[1:]):
                return None
            if ref.startswith("/") and not ref.startswith(str(Path.home()) + "/"):
                return None     # as likely a URL route, or a path on a server or in a container
            return None if os.path.exists(os.path.expanduser(ref)) else f"path does not exist: {ref}"
        if not doc.project_refs or doc.scope in ("parent", "import") and not (doc.path.parent == self.project):
            return None
        norm = ref.replace("\\", "/")
        folder = norm.endswith("/")
        if not has_ext and not (folder and norm.count("/") >= 2):
            return None         # `foo/bar` alone is as often a branch, package or route as a path
        if ".." in norm.split("/") and self.project not in Path(os.path.normpath(doc.path.parent / norm)).parents:
            return None
        if norm.startswith(".") and "/" not in norm and norm.count(".") == 1 or self.ignored(norm):
            return None
        if re.search(r"(?:^|/)path/to/", norm):
            return None
        if any(p in SKIP_DIRS or CONVENTION.search(p) for p in norm.lower().split("/")):
            return None
        clean = norm[2:] if norm.startswith("./") else norm
        if os.path.exists(doc.path.parent / norm) or os.path.exists(self.project / clean):
            return None
        low, name = clean.lstrip("./").lower(), clean.rstrip("/").split("/")[-1].lower()
        if any(c.lower().rstrip("/").endswith("/" + low.rstrip("/")) for c in self.by_name.get(name, [])):
            return None
        if "/" not in clean.rstrip("/"):
            if name in self.by_name or name in ("claude.md", "claude.local.md", "agents.md") or doc.scope == "memory" or not re.search(r"[_\-A-Z]|\.md$", clean):
                return None     # lone `index.ts` style names are usually a convention, not a pointer
        moved = [c for c in self.by_name.get(name, []) if c.lower() != low]
        hint = f" (maybe moved to {moved[0]})" if len(moved) == 1 else ""
        return f"path does not exist: {ref}{hint}"

    def check_memory(self, index, topics):
        names = {t.path.relative_to(self.memory_dir).as_posix() for t in topics}
        linked = set()
        if index:
            size, count = len(index.raw.encode("utf-8")), len(index.raw.rstrip("\n").split("\n"))
            loaded = index.raw.encode("utf-8")[:MEMORY_BYTES].decode("utf-8", "ignore").split("\n")[:MEMORY_LINES]
            if index.load == "always":
                index.tokens = estimate_tokens("\n".join(loaded))
            if count > MEMORY_LINES or size > MEMORY_BYTES:
                self.find("high", "over-limit", index, min(count, len(loaded)), f"{count} lines / {size} bytes; Claude Code "
                          f"loads only the first {MEMORY_LINES} lines or 25KB, so entries past line {len(loaded)} are invisible")
            elif count > MEMORY_LINES * 0.8 or size > MEMORY_BYTES * 0.8:
                self.find("low", "over-limit", index, 1, f"{count} lines / {size} bytes; close to the 200-line / 25KB load limit")
            linked = {unquote(t.split("#")[0]) for t in re.findall(r"\]\(([^)\s]+\.md)", index.raw)} | set(
                re.findall(r"[\w./-]+\.md", index.raw))
            long = [u["line"] for u in index.units if len(u["text"]) > 250]
            if long:
                self.find("low", "memory-format", index, long[0],
                          f"{len(long)} index entries over 250 characters; detail belongs in the topic file")
        for doc in topics:
            rel = doc.path.relative_to(self.memory_dir).as_posix()
            if index and rel not in linked and doc.path.name not in linked:
                self.find("low", "memory-format", doc, 1, "not listed in MEMORY.md, so Claude is unlikely to find it")
            if (age_days(doc.meta.get("expires", "")) or 0) > 0:
                self.find("medium", "stale-memory", doc, 1, f"expired on {doc.meta['expires']}")
            else:
                age = age_days(doc.meta.get("modified") or doc.meta.get("date") or "")
                if age is not None and age > STALE_DAYS and doc.meta.get("type") == "project":
                    self.find("low", "stale-memory", doc, 1, f"project fact last touched {age} days ago; verify before use")
        for doc in ([index] if index else []) + topics:
            for u in doc.units:
                m = RELATIVE_DATE.search(u["text"])
                if m and u["line"] not in doc.keep and not re.search(r"\b20\d\d-\d\d", u["text"]):
                    self.find("low", "stale-memory", doc, u["line"],
                              f"relative date \"{m.group(0)}\" loses its meaning; write the date", u["text"])
        for i, a in enumerate(topics):
            for b in topics[i + 1:]:
                da, db = a.meta.get("description", ""), b.meta.get("description", "")
                if len(words(da)) >= 5 and similar(da, db) >= 0.75:
                    self.find("low", "duplicate", b, 1, f"describes the same thing as {self.show(a.path)}; merge or supersede")

    def check_pairs(self):
        units = []
        for doc in self.docs:
            if doc.scope == "memory" and doc.path.name != "MEMORY.md":
                continue
            for u in doc.units:
                if not u["table"]:
                    units.append((doc, u, words(u["text"]), polarity(u["text"])))
        pairs = {}
        by_word = {}
        for i, (doc, u, w, neg) in enumerate(units):
            if len(w) < 3:
                continue
            for j in {j for x in w for j in by_word.get(x, ())}:
                other, v, x, neg2 = units[j]
                if not together(doc, other) or u["line"] in doc.keep or v["line"] in other.keep:
                    continue
                score = len(w & x) / len(w | x)
                same_text = norm_text(u["text"]) == norm_text(v["text"])
                if same_text or score >= 0.8 and neg == neg2 and min(len(w), len(x)) >= 5 \
                        and specifics(u["text"]) == specifics(v["text"]):
                    pairs.setdefault((id(other), id(doc)), []).append((other, v, doc, u))
                elif score >= 0.75 and neg != neg2 and min(len(w), len(x)) >= 3 and max(len(u["text"]), len(v["text"])) < 200:
                    self.contradiction(other, v, doc, u, "similar wording, opposite direction")
            for x in w:
                by_word.setdefault(x, []).append(i)
        for group in pairs.values():
            first, v, doc, u = group[0]
            more = f" ({len(group)} lines repeated between these files)" if len(group) > 1 else ""
            self.find("medium", "duplicate", doc, u["line"], f"repeats {self.show(first.path)}:{v['line']}{more}", u["text"])
        for group, options in CHOICE_RES.items():
            claims = []
            for doc, u, _, _ in units:
                if u["line"] in doc.keep or len(u["text"]) > 220 or not ASSERTS.search(u["text"]):
                    continue
                picked = asserted(u["text"], options)
                if len(picked) == 1:
                    claims.append((picked.pop(), doc, u))
            reported = set()
            for i, (a, da, ua) in enumerate(claims):
                for b, db, ub in claims[i + 1:]:
                    key = frozenset((a, b))
                    if a != b and key not in reported and together(da, db) and qualifiers(ua) == qualifiers(ub):
                        reported.add(key)
                        self.contradiction(da, ua, db, ub, f"{group}: {a} vs {b}")

    def contradiction(self, a, ua, b, ub, why):
        self.find("medium", "contradiction", b, ub["line"], f"may contradict {self.show(a.path)}:{ua['line']} ({why})",
                  ub["text"] + "  <>  " + ua["text"], bool(PROTECTED.search(ua["text"] + ub["text"])))


def together(a, b):
    """True when both files are in context at once for certain; an on-demand file may be a deliberate override."""
    return a is b or a.load == b.load == "always"


def git_root(path):
    for folder in [path, *path.parents]:
        dot = folder / ".git"
        if os.path.isdir(dot):
            return folder
        if os.path.isfile(dot):       # worktree: memory belongs to the main checkout
            m = re.match(r"gitdir:\s*(.+?)[\\/]\.git[\\/]worktrees[\\/]", read_text(dot) or "")
            return Path(m.group(1)) if m else folder
    return None


def age_days(value):
    m = re.match(r"\s*(\d{4})-(\d\d)-(\d\d)", value)
    try:
        return (dt.date.today() - dt.date(*map(int, m.groups()))).days if m else None
    except ValueError:
        return None


def words(text):
    return {w for w in WORD.findall(text.lower().replace("’", "'")) if w not in STOP and len(w) > 1}


def similar(a, b):
    x, y = words(a), words(b)
    return len(x & y) / len(x | y) if x and y else 0.0


def norm_text(text):
    return re.sub(r"[^\w]+", " ", text.lower()).strip()


def specifics(text):
    """Numbers and code spans: two lines that differ here are different facts however alike they read."""
    return set(re.findall(r"`[^`]+`|\d+(?:\.\d+)*", text))


def polarity(text):
    return len(NEGATIVE.findall(text.replace("’", "'"))) % 2


def asserted(text, options):
    picked = set()
    for name, rx in options.items():
        for m in rx.finditer(text):
            if not REJECTS.search(text[:m.start()].replace("’", "'")):
                picked.add(name)
    return picked


def qualifiers(unit):
    return {q.lower() for q in QUALIFIER.findall(unit["heading"] + " " + unit["text"])}


def secret_in(line):
    for name, rx in SECRET_RES:
        for m in rx.finditer(line):
            value = m.group("v") if "v" in rx.groupindex else m.group(0)
            if PLACEHOLDER.search(value):
                continue
            if name == "credential assignment" and not (
                    re.search(r"\d", value) and re.search(r"[A-Za-z]", value)
                    and not re.search(r"^[A-Z][A-Z0-9_]+$|[/\\]|^[\w-]+\.\w+(?:\.|$)|^\d+\w{0,3}$", value)):
                continue
            return name
    return None


def redact(text):
    for name, rx in SECRET_RES:
        text = rx.sub(lambda m: "[redacted]" if secret_in(m.group(0)) else m.group(0), text)
    return text


def clip(text, limit=140):
    text = "".join(c if c.isprintable() else " " for c in text)
    return text if len(text) <= limit else text[:limit - 3] + "..."


TIPS = """New to lean-memory?
- Findings are questions, not verdicts. Read each line before cutting it.
- Trim a few lines at a time and take a snapshot first, so any cut can be undone.
- Audit again after a model upgrade, or when rules get ignored.
- Before /clear with work unfinished, ask Claude for a handoff.{extra}"""


def tips(audit):
    off = audit and audit.settings.get("autoMemoryEnabled") is False
    return TIPS.format(extra="\n- Auto memory is off here; /memory turns it on." if off else "")


def report(audit, show_all):
    out = []
    always = [d for d in audit.docs if d.load == "always"]
    later = [d for d in audit.docs if d.load != "always"]
    skill_tokens = sum(s["tokens"] for s in audit.skills)
    out.append("lean-memory audit (read-only; token counts are estimates, /context has the real ones)\n")
    out.append(f"Loaded every session: ~{sum(d.tokens for d in always) + skill_tokens} tokens")
    for d in sorted(always, key=lambda d: -d.tokens):
        out.append(f"  {'~' + str(d.tokens):>7}  {audit.show(d.path)}  [{d.scope}]")
    if audit.skills:
        out.append(f"  {'~' + str(skill_tokens):>7}  {len(audit.skills)} skill descriptions (Claude Code may trim this listing to its budget)")
        for s in sorted(audit.skills, key=lambda s: -s["tokens"])[:None if show_all else 5]:
            out.append(f"           ~{s['tokens']} {s['name']} [{s['source']}]")
    if later:
        out.append(f"Loaded on demand: {len(later)} files, ~{sum(d.tokens for d in later)} tokens if all were read")
    out += ["", f"{len(audit.findings)} candidate finding{'' if len(audit.findings) == 1 else 's'}" + (":" if audit.findings else ".")]
    shown = {}
    for f in audit.findings:
        shown[f["kind"]] = shown.get(f["kind"], 0) + 1
        if not show_all and shown[f["kind"]] > 8:
            continue
        out.append(f"  [{f['severity']}] {f['kind']}  {f['file']}:{f['line']}  {f['message']}"
                   + ("  (safety-related: do not prune, resolve with the user)" if f["protected"] else ""))
        if f["text"]:
            out.append(f"         | {f['text']}")
    hidden = sum(max(0, n - 8) for n in shown.values())
    if hidden and not show_all:
        out.append(f"  ... {hidden} more; use --all")
    if audit.notes:
        out += [""] + [f"note: {n}" for n in audit.notes]
    return "\n".join(out)


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("project", nargs="?", default=".", help="project folder (default: current)")
    ap.add_argument("--project-only", action="store_true", help="skip user-level files, memory and parent folders")
    ap.add_argument("--config-dir", help="Claude config folder (default: $CLAUDE_CONFIG_DIR or ~/.claude)")
    ap.add_argument("--memory-dir", help="auto memory folder, if not the default one")
    ap.add_argument("--all", action="store_true", help="list every finding and skill")
    ap.add_argument("--tips", action="store_true", help="show the getting-started tips and stop")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    args = ap.parse_args(argv)
    if args.tips:
        print(tips(None))
        return 0
    project = Path(args.project).resolve()
    if not os.path.isdir(project):
        ap.error(f"not a folder: {project}")
    config = Path(args.config_dir or os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude").expanduser().resolve()
    memory = Path(args.memory_dir).expanduser().resolve() if args.memory_dir else None
    audit = Audit(project, config, memory, not args.project_only).run()
    if args.json:
        print(json.dumps({
            "estimated_tokens_every_session": sum(d.tokens for d in audit.docs if d.load == "always")
            + sum(s["tokens"] for s in audit.skills),
            "files": [{"file": audit.show(d.path), "scope": d.scope, "load": d.load, "estimated_tokens": d.tokens}
                      for d in audit.docs],
            "skills": [{"name": s["name"], "source": s["source"], "estimated_tokens": s["tokens"]} for s in audit.skills],
            "findings": audit.findings, "notes": audit.notes}, indent=2, ensure_ascii=False))
    else:
        print(report(audit, args.all))
        # The audit writes nothing, so it keeps no "already shown" marker. The folder appears with the first snapshot or
        # hook install; until then the reader is treated as new.
        if not os.path.isdir(config / "lean-memory"):
            print("\n" + tips(audit), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
