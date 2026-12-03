# Review loop — an independent review until nothing is left to improve

Whoever wrote the change reads what they meant, not what is there. So a unit is finished only when
a reviewer that did not write it, reading the exact commit the user will receive, returns no
finding at all: none blocking and none non-blocking.

## Contents

- A round
- The reviewer's brief
- Answering the findings
- Committing the fixes
- When to stop without a clean review
- Without subagents

## A round

1. Commit everything (step 9) and note the branch's head SHA.
2. Start a **new** subagent with the brief below. Never reuse the agent that implemented the unit,
   nor the reviewer of the previous round: each round is a fresh reading of the whole branch.
3. Read its report:
   - **Clean, on the current head:** the unit is finished.
   - **Findings:** answer each one, run step 8 again in full, commit, and start the next round.
   - **A check it could not run**, or lines it did not cover: not clean. Give it what is missing,
     or stop and tell the user.

A clean report is valid only for the SHA it names. Any later change to the branch, even a comment,
needs a new round.

## The reviewer's brief

Give it these and nothing about how you arrived at the solution:

- the instruction to load the review-pull-requests skill and follow its
  `references/local-branch.md`;
- the repository path, the branch, the base SHA, and the head SHA;
- the issues the unit resolves, and the criteria table of step 5 with its results;
- the decisions the user made at the plan gate, so they are not reopened;
- the ledger: every finding of the earlier rounds with its answer.

## Answering the findings

Every finding gets one answer in the ledger, whatever its weight:

| Answer | When |
|---|---|
| **Fixed** | The finding is right. Fix the cause, with a test when it is a defect |
| **Declined** | It is wrong, or contradicts the repository's rules or the user's decision. Say why, with `file:line` or the documentation. The next reviewer judges the answer |
| **Follow-up** | It is real, but outside the issue's scope. It goes to the final report, and the next reviewer judges whether it is outside |
| **Answered** | A `question`: the answer, with its evidence |

Never decline a finding because it is small, and never apply one you believe is wrong just to end
the loop. A fix that meets a plan-gate condition of step 6 goes to the user first.

```markdown
| Round | Head | Finding | Weight | Answer |
|---|---|---|---|---|
| 1 | `a1b2c3d` | `export.ts:42` stream not destroyed on abort | blocking | Fixed: `pipeline` with the request's signal; test "aborted" |
| 1 | `a1b2c3d` | `export.ts:10` rename `rows` | non-blocking | Declined: the sibling export uses `rows` (`audit/stream.ts:15`) |
| 2 | `d4e5f6a` | none | — | Clean |
```

## Committing the fixes

The branch is local and was created by this skill, so a fix goes into the commit it corrects and
the history stays one commit per issue:

```bash
git commit --fixup=<commit it corrects>
git -c sequence.editor=: rebase -i --autosquash <base SHA>
```

If the rebase conflicts, run `git rebase --abort`, then `git reset --soft HEAD~1` to take back the
fixup commit, and commit the fix with a normal message and `Refs #N`. If the branch was already
pushed, never rewrite it: add new commits.

## When to stop without a clean review

Stop the loop, leave the branch as it is, and ask the user when:

- two reviewers in a row maintain a finding you declined;
- a finding needs a decision that is the user's (scope, product behavior, a public API);
- the round limit ended without a clean review. The limit is five rounds per unit.

At the round limit, show the ledger and the findings still open, and ask two things: **whether to
continue, and for how many more rounds**. Wait for the answer. Run up to that many more rounds; if
they end without a clean review, ask again. Never extend the limit on your own.

If the user chooses not to continue, the unit is **not finished**: the report says so and lists the
open findings. The commits stay on the branch.

## Without subagents

When the environment cannot start a subagent, follow the same `references/local-branch.md`
yourself, reading the diff from the start, and fix until nothing is left. The report then says
**reviewed by the author, not independently**, and does not call the unit finished.
