# Reviewing a local branch — commits not pushed yet

Used when another skill (resolve-issues, resolve-pull-requests) or the user asks for a review of
commits that were not pushed. The yardstick, the checklist, and the research are the ones of the
skill; only what depends on GitHub changes. Nothing is posted, pushed, or committed.

## Contents

- What the review receives
- What replaces each step
- What counts as a finding
- The report

## What the review receives

The repository path, the base SHA, the head SHA, the issues the branch resolves with their
criteria, the decisions the user already made, and the ledger of the earlier rounds. If the base
or the head is missing, return and ask for it.

The resolve-pull-requests skill also gives the URL of the pull request and the triage table:
what each reviewer asked, and what was decided. The branch is then the pull request as the push
would leave it: the commits already on GitHub and the fixes that are not.

## What replaces each step

| Step of the skill | For a local branch |
|---|---|
| 0. Preconditions | `git -c core.hooksPath=/dev/null worktree add --detach <root of the clone>/.claude/worktrees/review-<short head SHA> <head SHA>`, with that folder ignored and git hooks off as in step 0, so none the branch brings runs before you read it; always remove it with `git worktree remove --force` at the end. The root is the one of the main clone (the first path of `git worktree list`), even when the checkout under review is itself a worktree. Never switch, edit, or commit in the checkout under review |
| 1. Yardstick | The same, as it is at the base SHA |
| 2. Read the pull request | `git log --format=fuller <base>..<head>`, `git diff --stat <base>...<head>`, and the issues with `issue_context.py`. With no pull request, skip `review_context.py`: the commit messages take the place of the description, and you check by hand for code without tests and code files pushed past 1000 lines. With one, run it for the description, the discussion, and the flags, but take the changed files from git: it reads the head that is on GitHub. An open-issue flag of `issue_context.py` was already handled by the author |
| 3. Nothing untrusted unread | Commits written in the user's own session are trusted like a `MEMBER`'s; commits by anyone else, such as the author of a pull request, follow `references/safety.md` |
| 4. Review every line | The same, over `git diff <base>...<head>`, with the four research checks (`dependency_diff.py --repo <worktree> --base <base> --head <head>`) |
| 5. Run and probe | The same, plus the check of every acceptance criterion |
| 6. Draft | The report below, instead of a draft file |
| 7, 8. Post, re-review | Never post. Every round reads the whole branch again, not only what changed |

## What counts as a finding

Report every improvement worth making, blocking or not, with the labels of
`references/comments.md`. The author fixes or answers all of them, so each one costs a round:

- **It is about this branch** — for a pull request, everything it changes, not only the fixes — and
  rests on evidence: a repro, a rule with its source, the documentation, or a precedent in the
  code. A preference with none of these is not a finding.
- **A decision of the triage table the code does not support is a finding:** a *Fix* or an *Already
  done* that does not address what the reviewer asked, an *Answer* or a *Disagree* whose reason is
  wrong. Each one becomes a public reply.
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
**Triage:** (pull request only) each item: confirmed at `path:line`, or the finding above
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
