# Reviewing a local branch — no pull request yet

Used when another skill (resolve-issues) or the user asks for a review of commits that were not
pushed. The yardstick, the checklist, and the research are the ones of the skill; only what
depends on GitHub changes. Nothing is posted, pushed, or committed.

## Contents

- What the review receives
- What replaces each step
- What counts as a finding
- The report

## What the review receives

The repository path, the base SHA, the head SHA, the issues the branch resolves with their
criteria, the decisions the user already made, and the ledger of the earlier rounds. If the base
or the head is missing, return and ask for it.

## What replaces each step

| Step of the skill | For a local branch |
|---|---|
| 0. Preconditions | `git worktree add --detach <new directory outside the repository> <head SHA>`; remove it with `git worktree remove --force` at the end. Never switch, edit, or commit in the checkout under review |
| 1. Yardstick | The same |
| 2. Read the pull request | `git log --format=fuller <base>..<head>`, `git diff --stat <base>...<head>`, and the issues with `issue_context.py`. `review_context.py` needs a pull request: skip it, and check by hand for code without tests and code files pushed past 1000 lines. The commit messages take the place of the description. An open-issue flag of `issue_context.py` was already handled by the author |
| 3. Nothing untrusted unread | When the commits were written in the user's own session, they are trusted like a `MEMBER`'s; commits by anyone else follow `references/safety.md` |
| 4. Review every line | The same, over `git diff <base>...<head>`, with the four research checks (`dependency_diff.py --repo <worktree> --base <base> --head <head>`) |
| 5. Run and probe | The same, plus the check of every acceptance criterion |
| 6. Draft | The report below, instead of a draft file |
| 7, 8. Post, re-review | Never post. Every round reads the whole branch again, not only what changed |

## What counts as a finding

Report every improvement worth making, blocking or not, with the labels of
`references/comments.md`. The author fixes or answers all of them, so each one costs a round:

- **It is about this branch** and rests on evidence: a repro, a rule with its source, the
  documentation, or a precedent in the code. A preference with none of these is not a finding.
- **Debt that was there before, or work outside the issues**, is a follow-up, not a finding.
- **Report everything in this round.** Do not hold smaller points back for a later one.
- **An answer in the ledger is judged on its evidence.** Accept it and do not raise the point
  again, or maintain the finding and say what the answer misses.
- **Do not invent a finding** to justify the review, and do not drop one to let the branch
  through. `praise` is not a finding.

## The report

Return this to whoever asked, and nothing else:

```markdown
**Verdict:** CLEAN | FINDINGS | INCOMPLETE
**Head:** <SHA reviewed> · **Base:** <SHA>

**Findings** (blocking first; "none" when there is none)
- **issue (blocking)** `path:line` — what is wrong, the evidence, the direction of a fix

**Ledger:** each declined, follow-up, or answered item: accepted or maintained, and why
**Follow-ups:** outside the scope of the branch
**Dependencies:** what the four research checks found
**Checked / Ran / Not run:** …
```

- `CLEAN`: no finding of any weight, no open question, no maintained item, every changed line read,
  and every check that can run here passed.
- `FINDINGS`: at least one finding, question, or maintained item.
- `INCOMPLETE`: no finding, but a part was not read or a check that can run here was not run. A
  criterion the author already reported as **not verified** for a reason that holds (no device, no
  production access) does not make the review incomplete.
