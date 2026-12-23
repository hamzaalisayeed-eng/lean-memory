# Judging a line

| The line is | Usually |
| - | - |
| A trap in this codebase, or a convention that differs from the tool's default | Keep. This is what the file is for |
| A command Claude would guess wrong | Keep. If it is just the obvious script in `package.json`, drop |
| A stated user preference, or a safety, security, compliance or approval rule | Keep. Reword only for clarity |
| Needed only for some files or tasks | Move to a rule with `paths:` frontmatter, or to a skill |
| Must happen every time, with no judgement | Suggest a hook. Instructions are context, not enforcement |
| Directory tree, dependency list, architecture that the code shows | Drop, keeping any "why" |
| General good practice ("write clean code") | Drop, or replace with the specific thing that went wrong |
| Said twice | Keep the copy in the narrowest file that covers every use |
| In capitals | Lower the volume and add the reason. A reason lets the model handle the case the rule did not foresee |
| Stale | Fix it if the fact still matters, otherwise drop |

Notes that decide close calls:

- Splitting a file into `@imports` saves nothing; imports load at the same time.
- Block HTML comments in CLAUDE.md are stripped before loading, so `<!-- added 2026-11 after the bad deploy -->` records why a rule exists for free. `<!-- keep: reason -->` on the line above an instruction also tells `audit.py` to stop questioning it (secret checks still run).
- Shared files (checked-in CLAUDE.md, AGENTS.md) belong to the team: suggest a pull request. Do not edit managed policy files, or plugin skills, which the next update overwrites.
- A rule in a nested or path-scoped file may override a general one on purpose. Ask before calling it a conflict.
- Skill descriptions are standing cost as well. Unused skills can be turned off in `/skills` without uninstalling.
- `/doctor prompt-audit` (Claude Code 2.1.283+) is a built-in, model-driven review of the same files. It reads for meaning; `audit.py` checks existence, sizes, repeats and memory files the same way every time at no token cost beyond its report. Use either or both.

After the edit, run the audit again and report before and after estimates. Ask the user to watch for the return of any behaviour the dropped lines used to prevent, and restore those lines if it does.
