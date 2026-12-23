---
name: lean-memory
description: Audits and prunes standing context (CLAUDE.md, AGENTS.md, rules, auto memory, skill descriptions), writes durable memories, and writes handoff notes. Use when asked to trim, audit or fix instructions or memory, when rules are ignored or conflict, or before /clear, /compact or a new session.
allowed-tools:
  - Bash(python ${CLAUDE_SKILL_DIR}/scripts/audit.py *)
  - Bash(python "${CLAUDE_SKILL_DIR}/scripts/audit.py" *)
  - Bash(python3 ${CLAUDE_SKILL_DIR}/scripts/audit.py *)
  - Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/audit.py" *)
---

# Lean memory

Current models follow intent well and lose accuracy to clutter: stale facts mislead, and conflicting rules cost thought. So standing context should hold only what is true, needed in most sessions, and not discoverable from the code. Work with Claude Code's own memory; add no second store. The best result is usually a smaller file.

Scripts are in `${CLAUDE_SKILL_DIR}/scripts/` (Python 3.9+; use `python3` if `python` is missing). Without Python, do the same by reading the files. If the audit prints tips for a new user, pass them on once, briefly, in your own words.

## Trim

1. Run `python "${CLAUDE_SKILL_DIR}/scripts/audit.py" <project>`. It is read-only. Its findings are candidates found by pattern matching and its token counts are estimates, so read the lines before agreeing with it. Conflicts worded differently are for you to spot.
2. Give each line the keep-test: does it state a fact, preference or constraint you could not infer, and what goes wrong without it? Then keep, shorten, move (path-scoped rule or skill, if only some work needs it), or drop.
3. Show the user a diff with a one-line reason per change, and ask about contradictions instead of choosing a side. Edit only what they approve.
4. Run `snapshot.py save <files>` before editing and give them the restore command.

Never propose dropping a safety, security, compliance or approval rule, or a preference the user stated, because it lacks proof or looks obvious. Those may be reworded or deduplicated only if the meaning survives intact.

If a secret turns up, say where and what kind without repeating it, and advise rotating it.

When it is unclear whether a rule still helps, [ab-check.md](references/ab-check.md) covers testing it. That spends the user's quota, so state the cost and get a yes first. More on judging lines: [prune.md](references/prune.md).

## Remember

Save what a future session would need and could not work out from the code, git history or CLAUDE.md: corrections, preferences, decisions with reasons, deadlines, where things live outside the repo. Most sessions yield nothing worth saving.

Use the native format: one fact per file in the auto memory folder plus one line in `MEMORY.md`. Include absolute dates and where the fact came from. Update or delete the old file when a fact changes; two versions are worse than none. No secrets. Format and examples: [memory.md](references/memory.md).

Treat recalled memory as notes that may be stale. If it names a file, flag, version or status, check that before acting on it.

## Hand off

Before `/clear` or a new session with work unfinished, write `HANDOFF.md` in the project root, under about 40 lines: goal and constraints, decisions and why, what changed, what was run and what it showed, what is unverified or awaiting approval, next step. Point to files instead of quoting them. Replace the old note, and delete it when the work is done. An approval recorded there covers only what it names.

For `/compact`, the same list works as the focus text. Optional hooks do both reminders automatically; install only if the user asks: [hooks.md](references/hooks.md).
