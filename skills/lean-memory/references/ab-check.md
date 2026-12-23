# Testing whether a rule earns its place

`ab.py` runs one small task with and without a rule, each in a throwaway copy of the project, and applies a check command to the result.

On macOS and Linux, type `python3` for `python`.

```
python ab.py --project . --file CLAUDE.md --lines 12-14 \
  --task "Add a slugify helper and a test for it" \
  --check "python check_rule.py"
```

That prints the plan and the maximum cost and stops. Show the user the figure; add `--run` once they agree. The default is 2 runs per side with a $0.50 cap on each, so up to $2.00 at API prices, or the equivalent share of a subscription's limits. `--model` picks a cheaper model, but a result only speaks for the model it ran on.

- Choose a task where breaking the rule would be natural, and do not mention the rule in the task.
- The check must test the rule's aim, not general success. It has to fail on the untouched project, or the script stops before spending anything.
- Skipped when copying: `.git`, `node_modules`, virtualenvs, build output, `.env*`, key files. If the check needs dependencies, use a small sample project.
- Runs use `acceptEdits` in the copy: Claude can edit files there, and other tools follow the user's normal permissions. Absolute paths in the task could still reach outside it, so avoid them.
- User-level instructions, skills and plugins load equally on both sides. If the same rule also exists there, the test shows nothing.

Two runs per side can reveal a large effect and nothing subtler. Report the counts as they are. Rules about safety, security, data or approvals are refused: their value is in the rare case that a short test will not hit.
