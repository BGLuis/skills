# Anti-patterns

Never produce these. Each one comes with what it costs and the fix. The "Detected by" column shows which tool catches it, so a review can cite the tool output.

| # | Anti-pattern | Cost | Fix | Detected by |
|---|---|---|---|---|
| 1 | `run: echo "${{ github.event.pull_request.title }}"` | command injection | pass it through `env:`, reference `"$TITLE"` | zizmor `template-injection` |
| 2 | `pull_request_target` + checkout of `github.event.pull_request.head.sha` | repo takeover (secrets, write token) | `pull_request` + `workflow_run` split (`pr-privileged-split.md`) | zizmor `dangerous-triggers`, Scorecard |
| 3 | No `permissions:` block | default token may be read/write on everything | `permissions: {}` + per-job grants | zizmor `excessive-permissions` |
| 4 | `uses: some/action@v2` | mutable tag, supply chain (tj-actions, 2025) | full SHA + `# vX.Y.Z` + Dependabot cooldown, and a workflow lockfile where available | zizmor `unpinned-uses` |
| 5 | Checkout with default `persist-credentials` + `upload-artifact` of the workspace | token leaks in the artifact | `persist-credentials: false`, upload only build outputs | zizmor `artipacked` |
| 6 | `secrets: inherit` / `${{ toJSON(secrets) }}` | every secret exposed to the callee or logs | pass named secrets | zizmor `secrets-inherit`, `overprovisioned-secrets` |
| 7 | `AWS_SECRET_ACCESS_KEY` in repo secrets | long-lived key, broad blast radius | OIDC role + `id-token: write` on one job | manual |
| 8 | Cache restore in a release job | cache poisoning into published artifacts | no cache in release/publish jobs | zizmor `cache-poisoning` |
| 9 | `on: pull_request: paths: [...]` on a **required** check | PRs that don't touch those paths can never merge (check stays pending) | job-level `paths-filter` + always-run aggregate job | manual |
| 10 | `cancel-in-progress: true` with `group: ${{ github.workflow }}` only | a push to any branch cancels the others; main deploys get cancelled | group on the PR number, or `github.run_id` outside PRs (`references/performance-cost.md` §3) | zizmor `concurrency-limits` (partial) |
| 11 | lint / typecheck / test / build as 4 jobs, each re-running checkout + setup + install | 4× setup time and 4 billable minutes for ~1 minute of work | one job; `parallel:` for the independent checks | measure |
| 12 | Test matrix `[22, 24, 26] × [ubuntu, windows, macos]` on every PR | 9 VMs, macOS at 10× price | ship version on Linux for PRs, full matrix on main/nightly | manual |
| 13 | No `timeout-minutes` | a hang burns 6 h | 2–3× the normal duration | manual |
| 14 | `fetch-depth: 0` "just in case" | downloads all history, slow on old repos | default depth; `filter: blob:none` when history is needed | step time |
| 15 | Project in a subdirectory, `setup-go` / `setup-node` without `cache-dependency-path` | cache silently never hits (warning only) | `cache-dependency-path: <dir>/go.sum` | step log |
| 16 | `pip install uv` + `setup-python` in every job | redundant downloads, no cache | `astral-sh/setup-uv` (installs Python, caches) | zizmor `superfluous-actions` (partial) |
| 17 | `actions/cache` saving on every PR | PR-scoped caches nobody can reuse, evicting main's | save only on the default branch | `gh cache list` |
| 18 | `actions/checkout@v4`, `actions/cache@v4`, `setup-node@v4` | Node 20 runtime deprecated. The runner forces them onto Node 24 with a warning, an untested combination | current majors (`references/versions.md`) | run log: `being forced to run on Node.js 24` |
| 19 | QEMU (`setup-qemu-action`) for multi-arch when the language cross-compiles | every `RUN` emulated, several times slower | `FROM --platform=$BUILDPLATFORM` + `GOOS/GOARCH`, or native `ubuntu-24.04-arm` | measure (`docker-build-push.md`) |
| 20 | `runs-on: ubuntu-latest` for toolchain-sensitive builds | image changes under you (24.04 → 26.04, rolled out 2026-10-19 to 2026-11-19) | a versioned label (`references/versions.md`) | manual |
| 21 | `if: github.actor == 'dependabot[bot]'` to grant privileges | spoofable in some flows | check `github.event.pull_request.user.login` and the event | zizmor `bot-conditions` |
| 22 | Self-hosted runner on a public repo | any fork PR runs code on your machine | GitHub-hosted runners; self-hosted only for private repos with ephemeral runners | zizmor `self-hosted-runner` |
| 23 | Release build / signing / installers for every OS in a workflow triggered by `pull_request` or by every push to `main` | the most expensive job × the most frequent event: a 12-min macOS build on 100 PR pushes ≈ 12,000 Linux-equivalent minutes/month, and it holds 1 of the 5 concurrent macOS slots (Free plan) | cheap debug build on PRs, release matrix on tags/dispatch, opt-in label preview (`binary-app.md`) | trigger × job table (`references/triggers.md` §5) |
| 24 | `on: [push, pull_request]` without branch filters | every same-repo PR commit runs twice | `push: branches: [main]` + `pull_request:` | manual |
| 25 | `id-token: write` on the job that runs `cargo build` / `uv build` / `npm run build` | build scripts and plugins of dependencies can mint the token that signs provenance or assumes the cloud role | build with `contents: read`, sign or deploy in a second job that downloads the artifact (`release-oidc.md`) | manual |
| 26 | Workflow-level `cancel-in-progress: true` on a workflow whose jobs are gated by `if:` on a label or comment | a run that will skip every job still cancels the one doing the work | make `cancel-in-progress` an expression with the same condition (`binary-app.md`) | manual |
| 27 | One job with `packages: write` / `id-token: write` for both `pull_request` and `push` | every same-repo PR runs with publishing rights | one read-only job for PRs, one publishing job for the other events (`docker-build-push.md`) | zizmor `excessive-permissions` (partial) |
| 28 | `group: ${{ github.workflow }}-${{ github.ref }}` + `cancel-in-progress: false` on pushes to `main` | a group keeps one pending run: each new push cancels the waiting one, so some commits on `main` never run CI | `github.event.pull_request.number \|\| github.run_id` as the group key | `gh run list --branch main --status cancelled` |

## The naive workflow the bench started from

Each of the `*-naive.yml` workflows measured in `examples/*-ci.md` uses #4, #3, #11, #13 and #20 together, and most also have #14 or #15. That's the typical shape of a first CI file, and of what an LLM produces without this skill:

```yaml
name: ci
on: [push, pull_request]
jobs:
  lint:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
        with: { fetch-depth: 0 }
      - uses: actions/setup-node@v7
        with: { node-version: 24 }
      - run: npm install
      - run: npm run lint
  test:
    runs-on: ubuntu-latest
    strategy:
      matrix:
        node: [22, 24, 26]
    steps:
      - uses: actions/checkout@v7
        with: { fetch-depth: 0 }
      - uses: actions/setup-node@v7
        with: { node-version: "${{ matrix.node }}" }
      - run: npm install
      - run: npm test
```

zizmor 1.32.0 (`--offline`, regular persona) on this file: 9 findings. `unpinned-uses` ×4 (high), `excessive-permissions` ×3 (medium), `artipacked` ×2 (low). The concurrency, timeout, job-count and matrix problems are invisible to linters, so they need a review and a measurement. `on: [push, pull_request]` also runs every PR commit twice for branches in the same repo.
