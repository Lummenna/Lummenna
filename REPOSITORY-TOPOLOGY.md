# Repository Topology & Relationships

**Status:** fact-based state of the union, captured 2026-12-27.
**Scope:** the three repositories under the `Lummenna` GitHub organization and
their relationships. Every fact below was verified against the live repos and
this working copy on that date. Section 7 (target topology) is a **proposal**
awaiting owner sign-off — it is not current state.

---

## 1. Inventory

| Repo | URL | Visibility | Default branch | HEAD (default) | Commits on default | Last push |
|---|---|---|---|---|---|---|
| Community | https://github.com/Lummenna/Lummenna.git | **PUBLIC** | `main` | `ea58dcb7` | 21 | 2026-12-21 |
| Enterprise | https://github.com/Lummenna/lummenna-enterprise.git | **PRIVATE** | `feat/enterprise` | `f0a97ce4` (local only) | 9 | 2026-12-21 |
| Master | https://github.com/Lummenna/Lummenna-master.git | **PRIVATE** | `main` | `a369ca92` | 6 | 2026-12-16 |

Notes:

- The Enterprise repo's default branch is `feat/enterprise`, not `main`.
- Local `feat/enterprise` is **2 commits ahead** of `origin/feat/enterprise`
  (`dc922e78` IdentArk partner docs, `f0a97ce4` Pro-gate removal); the remote
  default branch tip is `952a4b3b`.
- Master is the stalest snapshot: nothing has been pushed to it since
  2026-12-16.

## 2. Local remote configuration

This working copy (`/Users/oluwaferanmi/lummenna`) configures all three repos:

| Remote name | URL | Used for |
|---|---|---|
| `origin` | `Lummenna/lummenna-enterprise.git` | Enterprise repo (default for push/fetch) |
| `lummenna-community` | `Lummenna/Lummenna.git` | Community repo |
| `lummenna-master` | `Lummenna/Lummenna-master.git` | Master repo |

**Authentication gotcha (verified 2026-12-27):** git credentials resolve
through the active `gh` account. Accounts without org access (e.g.
`partyhause`) get `Repository not found` for the two private repos even though
they exist. Before fetching/pushing private repos, ensure
`gh auth status` shows **`Lummenna`** as the active account.

## 3. History reality: three parallel imports, no shared ancestry

Each repo begins with its own independent "import full application tree"
commit. The roots have **different hashes** and there is **no merge-base
between any pair** of repos (verified with `git merge-base`, which returns
nothing for all three combinations):

| Repo | Root commit | Root message |
|---|---|---|
| Master | `efb597ff` | `chore(repo): import full application tree for Lummenna/Lummenna origin` |
| Community | `8ddf4275` | `chore(repo): import full application tree for Lummenna/Lummenna origin` |
| Enterprise | `5a293909` | `chore(repo): import full application tree for Lummenna/Lummenna origin` |

Consequences:

1. `git merge`, `git cherry-pick`, and `git rebase` **cannot** move commits
   directly between repos — there is no common ancestor to reconcile against.
2. Several changes exist in two repos as *parallel re-commits* with different
   hashes (e.g. "feat: add AML Add/Search surface…" is `ad0e0ca4` in
   Enterprise and `3417c669` in Community; same for the `mcp<2` pin, the
   waitlist Function test, the session-continuity docs, and the suite-green
   fix). Git treats these as unrelated commits even though the content matches.
3. Sync between repos must be **patch-based** (section 6) or **tree-based**
   (section 6), never history-based.

## 4. Divergence matrix (what is unique where)

### Master (`Lummenna-master`, private)

- Oldest snapshot; `main` stops at the IdentArk collaboration brief
  (`a369ca92`, 2026-12-16 era).
- Holds long-running feature branches that exist **only** here:

| Branch | Unique commits vs `main` | Subject |
|---|---|---|
| `partner/identark-credential-broker` | 16 | Governed-credential broker work for IdentArk |
| `ep3-advanced-auth` | 4 | Advanced auth (EP3) + benchmark cost work |
| `fix/ci-green` | 4 | CI gate repair line |
| `ma1-agent-scope-ladder` | 1 | Agent principals / read scope ladder (MA-1) |
| `ci/wide-branches` | 1 | Run CI on every branch; ruff-format debt |

- Its `main` carries `docs/partners/IDENTARK-CTO-BRIEF.md` (512 lines,
  commits `4c7af483`/`a369ca92`) — a distinct document from Enterprise's
  `docs/partners/LUMMENNA-COLLABORATION-FEEDBACK.md` (267 lines) and
  `docs/specs/ARK-GOVERNED-MEMORY.md` (572 lines). The two IdentArk bodies
  of work are not identical and neither repo has the other's version.

### Community (`Lummenna`, public)

- Contributor history: PR #13 (explicit check in `value_model.py`) and PR #14
  (ROADMAP shipped items), both from `Nwachukwu1300`.
- Open-source preparation: "chore: prepare the repo for open-source
  contributions", repo-metadata/identity-hook updates, removal of the Azure
  deploy workflow until its infrastructure exists.
- CI hardening merged to `main`: guardrails base fetch, run-on-every-branch,
  self-hosted validation workflow.
- Does **not** contain: the `website/` static site, the IdentArk ARK spec
  docs, or the 2026-12-26 Pro-gate removal.

### Enterprise (`lummenna-enterprise`, private)

- `website/` static site and release artifacts (downloads, Dockerfile,
  SHA256SUMS) plus the waitlist Function and Cloudflare config.
- `docs/partners/LUMMENNA-COLLABORATION-FEEDBACK.md` and
  `docs/specs/ARK-GOVERNED-MEMORY.md` (IdentArk-side feedback + ARK spec,
  commit `dc922e78`, unpushed).
- Pro-gate history: added in `952a4b3b`, removed in `f0a97ce4`
  ("Community edition is now fully functional"); the licensing framework and
  `PLANNED_PRO_FEATURES` remain. Both commits are **unpushed**.
- Does **not** contain: community's contributor PRs or its merged CI
  hardening (the enterprise CI work lives on separate `ci/*` branches that
  were never merged into `feat/enterprise`).

## 5. Working-copy branches of note

- `refactor/community-pure-open-source` — local branch at `ea58dcb7`, equal
  to community `main`. Its OpenCode worktree (in the system temp directory)
  was pruned on 2026-12-27; the branch itself remains and can be re-used or
  deleted.
- `main` (local) — an old line ending at `95f9badf` (brand rename); it is
  **not** the enterprise default branch and lags `feat/enterprise` badly.

## 6. Sync procedures (no shared history)

Because no two repos share ancestry (section 3), use one of these two
mechanisms.

### 6.1 Move single commits (patch-based)

```bash
# From the source repo's ref, produce a patch and apply it in the target repo:
git format-patch -1 <source-sha> --stdout > /tmp/change.patch
# in the target repo, on the target branch:
git am /tmp/change.patch        # or: git apply /tmp/change.patch
```

Use this for individual fixes/features. Parallel re-commits of the same change
(section 3.2) will usually conflict or duplicate — check the target tree first
(`git log --oneline --all --grep="<subject>"` works across unrelated
histories).

### 6.2 Align whole trees (tree-sync commit)

To make a target branch's *tree* exactly match another repo's ref while
keeping the target's own history:

```bash
git fetch lummenna-community main          # or lummenna-master main
git switch -c sync/from-community          # target branch
git rm -rq .                               # empty index + worktree
git checkout lummenna-community/main -- .  # lay down the source tree
git commit -m "chore: sync tree to lummenna-community/main"
```

The resulting commit's tree is byte-identical to the source ref; history stays
on the target's line. This is the recommended way to reconcile the repos
without rewriting anyone's history.

### 6.3 Guardrails before any sync

- Per `AGENTS.md`, run `python -m lummenna.dev` on changed `.py` files and
  keep `ruff`/`mypy`/tests green in the *target* repo — a sync that imports
  code whose dependencies or tests differ will fail the target's gates.
- Community is public: never sync Enterprise-only content (partner docs,
  unreleased website artifacts, anything license-gated) into it. The
  guardrail gate and the community repo's own CI do **not** catch policy
  leaks — the sync author owns that check.

## 7. Proposed target topology (PROPOSAL — not current state)

> Awaiting owner decision. Nothing in this section is implemented; it exists
> so the decision has a concrete shape.

**Option A — Master as single source of truth (recommended):**

- `Lummenna-master` (private) becomes the development repo: tree-sync it to
  the newest complete tree (Enterprise `feat/enterprise` @ `f0a97ce4` plus
  community's contributor fixes), and re-attach its feature branches.
- `Lummenna` (public) receives periodic tree-syncs of the open-source-safe
  subset (everything except partner docs and unreleased artifacts), following
  its existing contributor workflow.
- `lummenna-enterprise` is retired or demoted to a release channel once
  master holds the canonical tree — its differentiators (website/, IdentArk
  docs) move to master; its unpushed commits (`dc922e78`, `f0a97ce4`) are
  pushed or migrated first.

**Option B — Keep two repos, document the flow:**

- Enterprise stays the private development repo (it already is the most
  current); Community stays the public release. Master is archived or kept
  as a branch museum. The relationship is: Enterprise → (filter) → Community,
  one-directional, tree-sync only.

**Decisions needed from the owner:**

1. Which option (A or B), or a different topology.
2. Whether to tree-sync master `main` to the current full tree now (section
   6.2 recipe), and whether to push the two unpushed Enterprise commits.
3. What to do with master's five feature branches (re-attach to master,
   migrate the still-relevant ones, or archive).
4. Whether `refactor/community-pure-open-source` (local) and the stale local
   `main` should be deleted.

## 8. Verification commands

Anyone can re-verify every claim in this document:

```bash
gh repo view Lummenna/Lummenna         --json visibility,defaultBranchRef
gh repo view Lummenna/lummenna-enterprise --json visibility,defaultBranchRef
gh repo view Lummenna/Lummenna-master  --json visibility,defaultBranchRef

git fetch --all
git merge-base lummenna-master/main lummenna-community/main   # empty
git merge-base lummenna-master/main feat/enterprise           # empty
git merge-base lummenna-community/main feat/enterprise        # empty

git rev-list --count lummenna-master/main       # 6
git rev-list --count lummenna-community/main    # 21
git rev-list --count feat/enterprise            # 9
```