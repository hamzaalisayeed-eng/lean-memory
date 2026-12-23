# Optional handoff hooks

| Hook | What it does | Context cost |
| - | - | - |
| SessionStart (startup, clear, compact) | If `HANDOFF.md` exists and changed within 14 days, says so in two sentences. The note is not injected; Claude opens it if relevant | about 60 tokens, or none |
| PreCompact | Gives the summary a fixed list of what to keep. Silent if the user typed a focus after `/compact` | none in the running session |

On macOS and Linux, type `python3` for `python`.

```
python handoff.py install                  # shows the settings change
python handoff.py install --yes            # writes it
python handoff.py status
python handoff.py uninstall --yes
```

`--scope user` (default) covers every project through `~/.claude/settings.json`. `--scope project` uses `.claude/settings.local.json` in the current folder.

Install copies the script to `~/.claude/lean-memory/handoff.py`, so plugin updates do not break the path, and backs up the settings file first. Both hooks stay silent on any error and never block a session or compaction. No network, no background process, no transcript reading. Run install again after updating the skill, or if Python moves.

`HANDOFF.md` may show up in `git status`. To ignore it on one machine only, add it to `.git/info/exclude`.
