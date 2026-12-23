# lean-memory

A Claude Code skill that keeps what Claude loads every session small and true, and carries the right state from one session to the next.

Most memory tools add things: a database, a background worker, more text in every prompt. Current models tend to need the opposite. Anthropic [removed over 80% of Claude Code's system prompt](https://claude.com/blog/the-new-rules-of-context-engineering-for-claude-5-generation-models) for its newer models and reported no measurable loss on its coding evaluations. This skill applies the same idea to your files, and uses the auto memory Claude Code already has.

It does two jobs:

- **Trim.** Find what is stale, repeated, contradictory or pointless in CLAUDE.md, AGENTS.md, rules, auto memory and skill descriptions. You approve a diff, it takes a backup, and you can undo it.
- **Carry over.** Write memories worth keeping, and a short `HANDOFF.md` when you stop in the middle of something.

## Install

```
npx skills add hamzaalisayeed-eng/lean-memory
```

As a plugin, inside Claude Code:

```
/plugin marketplace add hamzaalisayeed-eng/lean-memory
/plugin install lean-memory@lean-memory
```

By hand: copy `skills/lean-memory` into `~/.claude/skills/`.

The scripts need Python 3.9 or later and nothing else. No keys, accounts, MCP servers or background processes. Without Python the skill still works; Claude reads the files itself.

## Use

Ask for it in plain words:

- "Trim my CLAUDE.md"
- "Why does Claude keep ignoring my rules?"
- "Clean up your memory of this project"
- "Write a handoff, I'm about to /clear"
- "Test whether the rule on line 12 still does anything"

Or run the audit yourself. It only reads, and never edits. Commands in this README start from a copy of this repository; if you installed the skill for all projects, the scripts are in `~/.claude/skills/lean-memory/scripts`. On macOS and Linux, type `python3` for `python`.

```
python skills/lean-memory/scripts/audit.py path/to/project
```

```
Loaded every session: ~72 tokens
      ~72  ./CLAUDE.md  [project]

4 candidate findings:
  [medium] contradiction  ./CLAUDE.md:7  may contradict ./CLAUDE.md:6 (indent character: tabs vs spaces)
         | Indent with 2 spaces.  <>  Use tabs for indentation.
  [medium] stale-reference  ./CLAUDE.md:4  no package.json script named `verify`
         | Run `npm run verify` before pushing.
  ...
```

| Option | Effect |
| - | - |
| `--project-only` | Skip your user-level files, auto memory and parent folders |
| `--all` | List every finding and skill |
| `--json` | Machine-readable output |
| `--memory-dir`, `--config-dir` | For non-default locations |

## Best practices

**When to audit**

- After moving to a newer model. Rules written to stop an older model's mistakes are often dead weight.
- When Claude ignores or misreads your rules. The cause is often two rules that disagree, or one that is out of date.
- Otherwise every month or two. More often finds little.

Skip it if your CLAUDE.md is a dozen lines you wrote last week.

**Prompts that work well**

- "Audit this project's CLAUDE.md and memory. Show me the five changes that matter most, and don't edit yet."
- "Claude keeps using npm here even though I said pnpm. Find out why."
- "We agreed to keep the old API until March. Remember that, and why."
- "Write a handoff. Tomorrow I'll carry on with the failing import test."

**What goes where**

| You have | Put it in |
| - | - |
| A fact or trap that matters in most sessions, for anyone on the project | `CLAUDE.md` |
| The same, but only for some files | `.claude/rules/name.md` with `paths:` at the top, so it loads only with those files |
| A procedure with several steps, such as a release | A skill, which loads when it is used |
| Your own preferences, decisions, dates, corrections | Auto memory: say "remember that..." |
| Where today's unfinished work stands | `HANDOFF.md`, deleted when the work is done |
| Something that must happen every time | A [hook](https://code.claude.com/docs/en/hooks-guide). Written rules are advice; hooks run |

**Habits that pay off**

- Treat findings as questions. The audit matches patterns, and [some findings will be wrong](#how-well-does-the-audit-work).
- Cut about five lines at a time, then work normally for a few days. If something goes wrong you will know which cut did it, and [the snapshot](#undo) puts it back.
- Give the reason with each rule. "Amounts are integer cents, because the bank rejects decimals" also covers cases you did not think of.
- Ask for a handoff before `/clear`, while Claude still remembers the work. Afterwards is too late.

**Never cut**

- Rules on security, safety, legal or compliance matters, and anything that says to ask first. They may look unused because they are working.
- A preference you still hold, however small.
- A rule you do not understand, until you have asked whoever wrote it.

**Common mistakes**

- Splitting a long CLAUDE.md into `@imports`. They all load anyway, so nothing is saved.
- Pasting in directory trees and dependency lists. Claude can look those up, and they go stale.
- Adding capitals when a rule is ignored. Check for a conflicting rule first.
- Saving passwords or keys in memory. Save where they are kept instead.

**Optional extras**

| Extra | What you gain | How |
| - | - | - |
| Python 3.9+ | The audit, snapshots and rule tests. Without it Claude reads the files by eye | Windows: `winget install Python.Python.3.13`. macOS: `brew install python`. Debian/Ubuntu: `sudo apt install python3` |
| Handoff hooks | New sessions are told when a handoff is waiting | [Optional hooks](#optional-hooks) |

The audit repeats a short version of this until you take your first snapshot or install the hooks. `audit.py --tips` shows it at any time.

### What it checks

| Finding | Meaning |
| - | - |
| `secret` | Looks like a key, token or password. Shows the place and kind, never the value |
| `over-limit` | `MEMORY.md` past the 200 lines / 25KB that load, CLAUDE.md over 200 lines, a skill description that gets cut |
| `contradiction` | Two always-loaded lines that seem to disagree |
| `duplicate` | The same instruction, skill or memory twice |
| `stale-reference` | A path, link, import, npm script or make target that does not exist |
| `stale-memory` | Expired, old, or dated "next week" |
| `default-behaviour` | "Follow best practices" and similar lines that say nothing specific |
| `shouting` | Files where a fifth or more of the lines use MUST/NEVER capitals |
| `derivable` | Directory trees |
| `memory-format` | Memories missing from the index, or index lines that are too long |

Safety, security, compliance and approval rules, and your stated preferences, are never proposed for removal because they look unnecessary. To stop questions about any other line, put `<!-- keep: reason -->` above it. Claude Code strips such comments before loading, so the note costs no context.

## Undo

```
python skills/lean-memory/scripts/snapshot.py list
python skills/lean-memory/scripts/snapshot.py restore ID          # shows the diff
python skills/lean-memory/scripts/snapshot.py restore ID --yes
```

Backups are plain copies in `~/.claude/lean-memory/backups`. If a file held a secret, so does its backup; delete that backup once you have rotated the key.

## Optional hooks

Off unless you install them. One mentions a recent `HANDOFF.md` at session start (about 60 tokens; the note itself is not injected). The other tells compaction what to keep.

```
python skills/lean-memory/scripts/handoff.py install          # shows the change
python skills/lean-memory/scripts/handoff.py install --yes
```

## Compared with

| | Approach | Choose it when |
| - | - | - |
| [claude-mem](https://github.com/thedotmack/claude-mem) | A second agent records sessions into a database and adds an index to new ones | You want searchable history of everything, across many agents, without deciding what to save |
| [agentmemory](https://github.com/rohitg00/agentmemory) | Memory server with hooks, search, graph and viewer | You want one store shared by several tools or a team |
| [Agent-Skills-for-Context-Engineering](https://github.com/muratcankoylan/Agent-Skills-for-Context-Engineering) | A library of skills about designing agent context | You are building an agent, not only using one |
| [agent-skills: context-engineering](https://github.com/addyosmani/agent-skills) | A guide to setting up and packing context | You are starting from nothing and want a structure |
| Claude Code `/doctor` and `/doctor prompt-audit` | Built in; Claude reviews your instruction files | Always worth running. It understands meaning better than pattern matching does |
| lean-memory | Removes, repairs, and uses the native memory | You want less standing context and repeatable checks, with no service to run |

What it adds to `/doctor`: the same mechanical checks every time, auto memory hygiene, secret detection, backups, testing a rule, and handoffs. What it does not do: record sessions, search history, or sync between machines.

## How well does the audit work?

It matches patterns, so treat findings as questions. It was tuned on the public instruction files of 32 open-source repositories, then tried on 12 more that had not been used (10 had instruction files):

- A referenced file was removed and the audit rerun, 22 times. It noticed 13. Four misses came from a file-count cap, which was then raised, and after final fixes it noticed 17.
- It reported 9 missing paths in the untouched files. At least 7 were not mistakes: runtime output, git-ignored files, or files in a sibling repository.

Contradictions are found only for a short list of common choices (package manager, indentation, quotes and so on) and for near-identical sentences with opposite meaning. Claude has to spot the rest by reading.

## Testing a rule

`ab.py` runs a small task with and without a rule in throwaway copies of your project, then compares. It prints the maximum cost and stops unless you add `--run`. A few runs can show a large effect and prove nothing about a small one. Details: [ab-check.md](skills/lean-memory/references/ab-check.md).

## Troubleshooting

- **"No auto memory found".** Claude Code has not saved any for this project, or it lives elsewhere. `/memory` opens the folder; pass it with `--memory-dir`.
- **Token counts differ from `/context`.** The audit estimates at 4 characters per token. `/context` has the real numbers.
- **`python` or `python3` not found.** Use `python3` on macOS and Linux, or `py` on Windows.
- **A path is reported but it is fine.** Generated files and other repositories cause this. Add a `<!-- keep: ... -->` comment.
- **Hooks do nothing.** Start a new session, then run `handoff.py status`. Install again if Python has moved.
- **"is not valid JSON" on install.** Your settings file has a syntax error or comments. Nothing was changed.

## Limits

- The tests have passed on Windows only so far. They are set up for macOS and Linux too, with Python 3.9 and 3.14, but those runs are pending.
- Token counts are estimates. Built-in, claude.ai and MCP content is not counted, nor are agents and slash commands.
- `.gitignore` support is basic: root file, simple patterns, no negation.
- It cannot tell whether a rule is right, only that something about it looks off.

## Uninstall

```
python skills/lean-memory/scripts/handoff.py uninstall --yes      # only if you installed the hooks
npx skills remove lean-memory                                     # or: /plugin uninstall lean-memory@lean-memory
```

Then delete `~/.claude/lean-memory` if you no longer want the backups. Your memories and CLAUDE.md files are ordinary Claude Code files and stay as they are.

## Development

`python -m unittest discover -s tests` runs everything against temporary folders. No model is called.

## Credits

Ideas from the projects above: selective loading and session boundaries (agent-skills), a small index with details on demand (claude-mem), memory lifecycles (agentmemory), and compaction notes with fixed sections (Agent-Skills-for-Context-Engineering). No code or text was copied. The native memory format and limits are from the [Claude Code docs](https://code.claude.com/docs/en/memory).

MIT licence.
