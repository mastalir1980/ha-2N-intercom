<CRITICAL_INSTRUCTION>

## Jira workflow

Tasks live in **Jira Cloud, project `HA2N`** (test project `HA2NTEST` for pipeline pilots). Read and change them only
through the Atlassian MCP server (search with JQL, read, create, edit, transition, comment, link). Backlog.md is
retired since 2026-12-13: `backlog/` is a read-only archive of finished tasks (removed in HA2N-36); never create or
change anything there and never run `backlog task create/edit`.

Every issue uses this description layout, because Hermes turns it into the coder's task snapshot
(`tools/coder/README.md`, section "Úkol z Jiry"):

```
## Description
## Acceptance Criteria      (one line per criterion: - [ ] #n text [unit|e2e|tester|jan])
## Implementation Plan
## References
```

Dependencies are Jira links of type **Blocks** ("is blocked by"), versions are **Fix versions**, readiness is a status
plus labels (see "Statuses and versions"). For every request that touches tasks, search HA2N first so you do not
create duplicates.

</CRITICAL_INSTRUCTION>

# ha-2n-intercom — guide for Claude (analyst)

Home Assistant custom integration (HACS, domain `2n_intercom`) for **2N IP intercoms**
(2N = Axis / 2N Telekomunikace). Python, no external runtime requirements, `iot_class: local_push`,
quality scale `platinum`. Current version: see `custom_components/2n_intercom/manifest.json` + `CHANGELOG.md`.
Repo: `github.com/mastalir1980/ha-2N-intercom` (fork co-maintained with `@savek-cc`).
Owner: Jan (`@mastalir1980`). Talk to Jan in Czech; write code, comments, tasks, commits and CHANGELOG in English.

GitHub Copilot has its own copy of these rules in `.github/copilot-instructions.md`.
**When you change project rules, update both files.**

## Roles: Claude analyses, Copilot codes

Work on this repo is split between two agents:

| | Claude (Cowork) | GitHub Copilot (VS Code agent mode on Jan's Mac, or headless Copilot CLI on the VM — `tools/coder/`) |
|---|---|---|
| Role | Analyst / tech lead | Programmer |
| Does | Analysis, investigation of bugs and 2N/HA behaviour, design decisions, writing and splitting Jira issues, implementation plans, E2E report triage, review of Copilot's diffs | Implements Jira issues, writes unit + E2E tests, runs validation and `e2e.sh wip`, updates docs |
| Writes code | **Only when Jan explicitly asks in the conversation** | Yes |

### What Claude does by default

- **Analyse before writing tasks.** Read the relevant code, `docs/*`, E2E reports and the 2N API docs;
  state findings with file/line pointers. Say what is fact (seen in code, logs, API response) and what is a hypothesis.
- **Public repo vs private plan repo.** Jira HA2N holds only approved tasks for the next open version, bugs
  and tooling tasks (status *Proposal* for issues that are not ready yet). Roadmap, task proposals, analyses, discussions, tester reports and security findings in the
  integration live in Jan's private plan repo (cloned next to this repo on his Mac, see `CLAUDE.local.md`) with its
  own `CLAUDE.md`; never copy them into tracked files or Jira issues. Issue summaries are public (PR titles, branch
  names), and the coder copies issue text into the public repo, so issues follow the public-repo rules too.
- **Prepare tasks so Copilot can execute them without guessing** — see "Definition of ready" below.
  A ready issue for the headless coder is in status *To Do* with the label `exec-koder`.
  Pipeline tooling tasks that touch the coder's protected paths (`.github/`, `e2e/ci/`, `e2e/scripts/`, `tools/coder/`,
  `CLAUDE.md` …) are implemented by Copilot in VS Code on Jan's Mac: label `manual-path`, never `exec-koder`.
  The headless coder, Hermes and the grooming agent only count issues with `exec-koder`.
- **Triage E2E failures** into Jira bugs in HA2N per `e2e/agent/triage.md` (until HA2N-34 is merged the triage script
  still writes Backlog.md tasks: move such a bug to Jira by hand and leave `backlog/` unchanged).
- **Review** Copilot's working-tree diff or branch when Jan asks: check it against the task's acceptance criteria,
  the architecture rules and the definition of done; report findings, do not fix them silently.
- Do not edit files under `custom_components/`, `tests/` or `e2e/tests/` unless Jan asks.
  Editing `docs/*`, `CLAUDE.md`, `.github/copilot-instructions.md` and Jira issues (via the Atlassian MCP server) is fine.
- **Jira changes need no commit.** Claude creates and edits issues directly in Jira; nothing goes to the repo.
- **Analysis in `docs/*` ships through a PR.** Claude works on a `docs-<topic>` branch from `origin/main` and gives Jan
  the exact push and `gh pr create` commands (explicit `--title`/`--body`, not `--fill`); `docs/**/*.md`-only PRs skip
  HACS, hassfest and E2E. Until HA2N-36 removes it, Jan may still ship `docs/*` with `bship` (`tools/bship.zsh`).
  Changes outside `docs/` (e.g. this file, `.github/copilot-instructions.md`) go the same way on a branch from
  `origin/main`. `main` is protected (changes only via PR).
- **Task work runs in git worktrees**, one per issue (`git worktree add ../ha2n-<n> -b ha2n-<n>-slug origin/main`),
  never in Jan's main checkout, which stays on `main`. Code changes go through `ha2n-<n>-…` branches and PRs.

### Definition of ready (a task Claude hands to Copilot)

1. Created in Jira HA2N (issue type Task or Bug), in English, in the description layout from the Jira workflow above.
2. **Description:** the why, the current behaviour and the expected behaviour, with evidence
   (E2E report path, log excerpt without secrets, 2N API response).
   The task is **self-contained**: it never points to the private plan repo (roadmap, proposals, analyses),
   because the coder and the reviewer cannot read it.
3. **Acceptance criteria:** testable, one behaviour each; include the expected unit test(s) and,
   for features, the E2E check ("HA says X ⇄ 2N API says X"). Mark relay-switching checks as such.
   Every criterion ends with exactly one verifier tag that says who proves it:
   `[unit]` = a unit test or an objective check of the changed files in the PR diff;
   `[e2e]` = a test in `e2e/tests/` that runs in the PR check `e2e-pi`;
   `[tester]` = the tester agent on the Pi after the merge (read-only on staging: no relays, no calls; TASK-59);
   `[jan]` = only Jan can verify it (physical button, calls, relays, Control4, a real network change).
   The reviewer must prove `[unit]`/`[e2e]` before the merge; `[tester]`/`[jan]` keep the task in *To Test*.
4. **Implementation plan:** files and functions to touch, the approach, and what must not change
   (pointers to the architecture rules below that apply). Small enough for one branch / one PR.
5. `## References` lists the relevant code and docs; dependencies are Blocks links; labels, priority and (for
   user-facing work) the Fix version are set.
6. Open questions are resolved with Jan first — a task with open design questions stays in *Proposal*.
   Jan moves an issue from *Proposal* to *To Do* (or tells Claude to); Claude then adds `exec-koder` when the headless
   coder may take it.

## Where to find things

| What | Where |
|---|---|
| Integration code | `custom_components/2n_intercom/` (see map below) |
| Unit tests (no HA, no network) | `tests/test_*.py`, stubs in `tests/_stubs.py` |
| E2E tests (real HA + real intercom) | `e2e/tests/`, client to the 2N API in `e2e/e2elib/twon.py`, HA client in `e2e/e2elib/ha.py` |
| E2E pipeline docs / scripts | `e2e/README.md` (Czech), `e2e/e2e.sh`, `e2e/run.sh`, `e2e/scripts/` |
| E2E failure triage procedure | `e2e/agent/triage.md`; `/e2e` slash command source: `e2e/agent/claude-command-e2e.md` |
| E2E run reports | `e2e/reports/<timestamp>/` (`summary.json`, `context.json`, `pytest.log`, `ha_system_log.json`, `triage.md`), `e2e/reports/latest` |
| Tasks, bugs | Jira Cloud project `HA2N` (Atlassian MCP server); `backlog/` = read-only archive of the Backlog.md era |
| Architecture (Czech) | `docs/ARCHITECTURE.md` + `docs/architecture.excalidraw`, `docs/event-flow.excalidraw` |
| 2N API endpoints + firmware quirks (Czech) | `docs/API_REFERENCE.md`; user-facing list in `README.md` → "2N API Endpoints Used" |
| Roadmap, proposals, analyses, security reviews | Not in this repo: Jan's private plan repo, which the coder and the reviewer cannot read. Tasks here must be self-contained. |
| User docs | `README.md`, `INSTALLATION.md`, `HOMEKIT_INTEGRATION.md`; `blueprints/` (doorbell automation blueprint) |
| History | `CHANGELOG.md`; `IMPLEMENTATION_SUMMARY.md` is a historical snapshot (v1.3.x), not the source of truth |
| HACS / hassfest CI | `.github/workflows/hacs.yml`, `.github/workflows/hassfest.yml`, `hacs.json`, `validate.py` |
| Type checking | `mypy.ini`, `mypy-ha.ini`, `pyrightconfig.json` |

### Code map — `custom_components/2n_intercom/`

| File | Role |
|---|---|
| `__init__.py` | Entry setup/unload, `PLATFORMS`, services `answer_call` / `hangup_call`, aiohttp session with Digest middleware, start/stop of the log listener |
| `api.py` | `TwoNIntercomAPI` — stateless 2N HTTP/RTSP client, 2N error parsing, dual Basic/Digest auth, camera caps, snapshot, relays |
| `coordinator.py` | `TwoNIntercomCoordinator` — state cache, log-event handling (`/api/log/subscribe` + `/api/log/pull`), ring/motion detection, backoff, fallback polling |
| `config_flow.py` | User / reauth / reconfigure flows, options flow, protocol+port auto-detection (verified HTTPS → unverified HTTPS → HTTP) |
| `entity.py` | `TwoNIntercomEntity` base — `device_info`, `available`, `_attr_has_entity_name` |
| `camera.py` | `MjpegCamera`-based live view + snapshot |
| `media_player.py` / `backchannel.py` | Speaker media player; RTSP audio backchannel client (ONVIF backchannel, no HA imports) |
| `binary_sensor.py` | Doorbell, IO inputs, relay-active, motion |
| `switch.py` / `cover.py` | Door relays / gate relays — auto-detected from `/api/switch/caps`, added/removed dynamically |
| `sensor.py` | SIP registration, call state |
| `diagnostics.py` | Redacted diagnostics dump |
| `const.py` | Constants, config keys, defaults |
| `strings.json`, `translations/{en,de,cs}.json`, `icons.json`, `services.yaml`, `quality_scale.yaml` | Must stay in sync with code |

## Commands

```bash
python3 -m unittest discover -s tests -t tests   # unit tests, must stay green
python3 validate.py                              # manifest + HACS compliance
python3 -m py_compile custom_components/2n_intercom/*.py
python3 docs/_gen_excalidraw.py                  # regenerate diagrams after architecture changes

bash e2e/e2e.sh wip      # E2E on the working tree (read-only on the intercom) — required before "done"
bash e2e/e2e.sh run      # E2E on HEAD
bash e2e/e2e.sh report   # last result + triage
```

Never run `e2e/e2e.sh relays`, `--relays` or `reset-entry` unless Jan asks in this conversation.

## E2E environment

- Runs from Jan's Mac. Deploys over SSH to **staging** HA on a Raspberry Pi
  (`~/ha-staging`, container `ha-staging`, port **8124**). Production HA on the same Pi
  (port 8123) must never be touched.
- Ground truth device: a real 2N intercom on **firmware 3.x** over HTTPS (docs and code were
  originally validated on IP Verso fw 2.50 — differences between 2.50 and 3.x are a known source of bugs).
- Exact environment details (device model, firmware build, host names) are kept out of the repo in
  `CLAUDE.local.md` (gitignored, on Jan's Mac). Read it when present; never copy its contents into tracked files.
- **This repo is public.** Never write into tracked files, Jira issues, commits or PRs: host names, user names,
  LAN IPs, home paths, serial numbers or MACs, the exact device model/firmware build of the E2E intercom,
  or anything about Jan's home and private life. Use neutral terms ("the Pi", "the E2E intercom", "fw 3.x", `<lan-ip>`).
- Secrets live in `e2e/.env` (gitignored, never print or copy its values). Template: `e2e/.env.example`.
- The E2E 2N client (`e2elib/twon.py`) is deliberately independent of `api.py` — do not make it import the integration.
- **PR E2E on the Pi (self-hosted runner, TASK-22):** `.github/workflows/e2e-pi.yml` runs `e2e/ci/pr-e2e.sh` on the Pi
  for same-repo PRs by actors in `E2E_PI_ACTORS`; check name `e2e-pi`. Staging is reached only via the root-owned helper
  `e2e/ci/ha2n-staging`; all runs share one staging lock (`e2e/scripts/lock.sh`). Runbook: `e2e/ci/README.md`.
  Changes to `.github/` and `e2e/ci/` always need Jan's review — never weaken the guards, never add `--relays`.
- **E2E path filter (TASK-32):** `pull_request_target` skips PRs changing only `backlog/**`
  (except `backlog/config.yml`) or `docs/**/*.md`. GitHub evaluates the whole PR diff, not just the last commit;
  any other changed file keeps E2E enabled. `workflow_dispatch` is unaffected. Keep `e2e-pi` optional in
  required checks: a path-filtered workflow stays pending and would block docs-only PRs. The `backlog/**` rules go away
  with HA2N-36.
  `hacs.yml` and `hassfest.yml` use the same `pull_request` path filter and run on push only for `main` (TASK-40).

## Architecture rules you must not break

- **Event-driven first.** State comes from the log channel; polling (default 60 s) is only a safety net.
  Ring detection is **exclusively** event-driven. Unsupported log events must degrade gracefully
  (pattern: `MotionDetected` in `coordinator.py`) — one bad event must never break the subscription.
- **Dual auth in `api.py` is intentional.** 2N configures Basic/Digest per service group:
  Digest via `aiohttp.DigestAuthMiddleware(preemptive=False)`, Basic retry on `401 + Basic`.
  Never simplify to one scheme. Basic over plaintext HTTP is refused unless `allow_insecure` is on.
- **Config split:** `entry.data` = connection identity, `entry.options` = behaviour.
- **Secrets:** never in URLs, logs, diagnostics, Jira issues or commits. Only known exception: the RTSP URL.
- **New entity** → extend `TwoNIntercomEntity`, use `_attr_*` for static properties.
- **New platform** → `<platform>.py`, add to `PLATFORMS` in `__init__.py`, update `strings.json`,
  all three `translations/*.json` and `icons.json` together.
- **New service** → follow `answer_call`/`hangup_call`: target a config entry, declare in `services.yaml`, translate.
- Timestamps tz-aware via `homeassistant.util.dt` — no new naive `datetime.now()`.
- Broad `except Exception` only for intentional, logged degradation.
- 2N quirks (see `docs/API_REFERENCE.md`): call control is **GET**, code 14 is overloaded (check `description`),
  snapshot resolution must come from `camera/caps`, MJPEG fps 1–15, RTSP has its own user DB, firmware < 2.40 out of scope.

## Statuses and versions

- **Statuses (board columns):** *Proposal* (not ready, open questions) → To Do → In Progress → **To Test** → Done. *To Test* = merged on `main`, automated
  checks green, but some criteria still need evidence or manual verification (or no review-model is configured).
  Hermes sets this status in Jira from the coder's `close.json`; Done requires every criterion to be proven and no `manual-close` label.
  `manual-close` remains an explicit marker requiring Jan's verification even when all criteria are proven.
  A task moves from To Test to Done only after the outstanding evidence/verification is recorded and Jan confirms
  any manual checks (he does it, or tells Claude the result).
- **Versions are Jira Fix versions** (`v1.6.1`, `v1.7.0`, …). Every user-facing issue gets the next unreleased version
  when it is created; pipeline/tooling issues (`manual-path`, `ci`, `infra`) get none. Only the next open versions get
  issues; later versions stay in the private plan repo.
- **Order of work for the headless coder:** ready issues of the earliest unreleased Fix version first (by version
  number), then later versions, issues without a Fix version last; inside a group by priority, then key.
  Today Jan starts an issue through Hermes ("vezmi HA2N-N"); HA2N-33 lets Hermes pick the next one on its own once
  `/etc/ha2n-coder/autostart` exists. The label `on-hold` keeps an issue off automatic starts.
- **PRs merge to `main` continuously.** HACS users install GitHub releases, not `main`, so `main` is the next version
  in preparation. Do not hold PRs back for a release.
- **Closing a version:** all tasks of the milestone are Done (Jan tests the To Test items and runs `e2e.sh relays` once)
  → the issue `Release vX.Y.Z` (`exec-koder`) bumps `manifest.json` and writes the user-facing `CHANGELOG.md` section from
  the Fix version → Jan merges it, creates the GitHub release/tag and releases the Fix version in Jira.

## Definition of done for a task

Copilot executes this list; Claude checks it during review. A task is not done without a green `e2e.sh wip`.
For headless runs on the VM (`tools/coder/`, TASK-23) the E2E gate is the PR check `e2e-pi` instead of `e2e.sh wip`;
once the PR checks (incl. `e2e-pi`) are green the coder runs one independent review by a second model (Copilot CLI with
`/etc/ha2n-coder/review-model`, a different model than the coder; TASK-33): blocking findings go back to the coder for one
fix round, then checks and one more review. Only after verdict `approve` (or when no review-model is configured) the coder
writes `close.json` in its run directory (`--task-stdin` mode, HA2N-29): the target status, every criterion with
`proven|manual|unproven` and evidence, the summary and the PR. It makes no commit for this; Hermes ticks only the
`proven` criteria in the Jira issue, moves it and comments the evidence (`AC #n: evidence`) once the PR is merged. The reviewer returns `proven|manual|unproven` and evidence for every
criterion, including checked ones. Trailing `[unit]`/`[e2e]` tags require automated proof; missing proof blocks
the review. `[tester]`/`[jan]` tags are always manual. Invalid or incomplete output fails the review.
The task becomes *Done* only when every criterion is proven and there is no `manual-close` label; otherwise
*To Test*. Without a configured review-model nothing is ticked and the task goes to *To Test*. Tasks already
Done or To Test are left unchanged.
Without approval the run ends in state `review` and the task stays *In Progress*. `manual-close` remains an
explicit marker requiring Jan's verification; parent tasks are closed by hand. Claude reviews the diff against
the criteria on request (without auto-merge the second-model review does not replace Jan's merge decision).
For PRs not made by the coder the author records the same per-criterion evidence as a Jira comment and moves the
issue once the checks and the full definition of done are green and the PR is merged.
An issue is ready for the headless coder when it is *To Do*, has the label `exec-koder`, every issue that blocks it is
Done, it has neither the label `on-hold` nor `manual-path`, and it meets the definition of ready above. Its PRs carry the label `agent`. Changes to `tools/coder/` need
Jan's review like `.github/` and `e2e/ci/`.
Auto-merge (TASK-46) is opt-in with the root-owned file `/etc/ha2n-coder/automerge` (`install-vm.sh` never creates it):
when all PR checks incl. `e2e-pi` are green on the head commit and the second-model review verdict is `approve`, the coder
merges its own PR (`gh pr merge --merge --match-head-commit <the head the checks ran on> --delete-branch`), records state
`merged` and `merged: true` in `close.json` and starts nothing itself: Hermes closes the issue in Jira and picks the next
one (HA2N-33). The Backlog mode (`TASK-<n>`, `--next`, the systemd timer) still exists until HA2N-35 and is not used.
Never auto-merged: runs without a configured review-model, tasks labelled `release`
or `manual-path`, PRs whose diff touches a protected path, PRs not opened by that run. `manual-close` tasks are merged but
not set Done. A refused merge (conflict, protection, changed head, red checks) leaves state `green` with the reason in a PR
comment and is not retried. Without the file the coder never merges and Jan merges.

1. Jira workflow above: issue *In Progress* while working, evidence per criterion as a comment, then *To Test* or *Done*.
2. Unit tests added in the style of `tests/test_*.py`; full suite + `validate.py` green.
3. New feature has an E2E test in `e2e/tests/` ("HA says X ⇄ 2N API says X"); relay-switching tests marked `@pytest.mark.relay`.
4. `bash e2e/e2e.sh wip` green. Failures are triaged into Jira bugs (type Bug, label `e2e`) per `e2e/agent/triage.md`.
5. Docs touched by the change updated (`README.md`, `docs/*`). Version bump + `CHANGELOG.md` only in release tasks.
6. One issue per branch: `ha2n-<n>-short-slug`, commits `HA2N-<n>: …`.
