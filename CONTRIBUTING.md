# Contributing to Lummenna

Thank you for considering contributing to Lummenna. Every contribution — code, documentation, design, testing, or community support — helps local AI agents develop minds of their own.

New here? Start with the [`good first issue`](https://github.com/Lummenna/Lummenna/labels/good%20first%20issue) label, or one of the [high-impact areas](#high-impact-areas) below.

---

## Code of Conduct

This project adheres to a standard of respect, inclusivity, and intellectual honesty. The full [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) applies to every project space; reports go to conduct@lummenna.ai and are reviewed promptly and fairly.

---

## Ways to Contribute

- **Code** — features, fixes, refactors (see [Contributing Code](#3-contributing-code))
- **Tests & benchmarks** — several modules lack dedicated tests; measured benchmark artifacts on real hardware are highly valued
- **Documentation** — README, SECURITY, INTEGRATIONS, docstrings, whitepapers
- **Community** — answer questions, review pull requests, report bugs with clean reproductions

### High-impact areas

- **Run the full BEIR harness** — generate leaderboard-scale retrieval benchmark results.
- **Run the perf suite on real hardware** — RAM/latency footprint claims need measured artifacts (RPi5, Jetson, x86_64).
- **Write tests** — several modules lack dedicated test files. Pick one and add coverage.

---

## Contributor License Agreement (CLA)

**Lummenna is dual-licensed** — the Community Edition under **AGPL-3.0-or-later**,
and a **commercial Pro Edition** under a proprietary license from QuantumindSSI.
To keep this model legally sound, **every contributor must agree to the Lummenna
Contributor License Agreement (CLA) before their contribution can be merged.**

By submitting a contribution (pull request, patch, or any other form) you
represent and agree that:

1. **Ownership.** You are the original author of the contribution, or you have
   the right to submit it, and it does not knowingly infringe any third party's
   rights.
2. **Grant of rights.** You grant QuantumindSSI a perpetual, worldwide,
   non-exclusive, royalty-free, irrevocable license — **including the right to
   sublicense and relicense** — to use, reproduce, modify, distribute, and
   commercially exploit your contribution, **under both the AGPL-3.0 Community
   license and the QuantumindSSI commercial license**, in current and future
   versions of Lummenna.
3. **You retain copyright** in your contribution; this CLA is a license grant,
   not an ownership transfer, but it gives QuantumindSSI everything required to
   dual-license Lummenna.
4. **No obligation.** QuantumindSSI is not obligated to use or include your
   contribution.

**How to sign:** for your first contribution, add your name to `AUTHORS` and
tick the CLA checkbox in the pull request template (it states: *I agree to the
Lummenna CLA (see CONTRIBUTING.md)*). For significant contributions, a signed
CLA may be requested and stored privately outside the public repository.

> Without an agreed CLA, contributions **cannot be merged**, because they could
> not lawfully be offered under the commercial license.

---

## Development Setup

```bash
git clone https://github.com/<your-fork>/Lummenna.git
cd Lummenna
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev,mcp,langchain]"   # CI-parity extras; "[dev]" alone covers most work
pre-commit install                       # optional: local lint/format/secrets hooks
```

Python 3.10–3.14 (CI's canonical cell is 3.12). Run the same gates CI runs:

```bash
ruff check lummenna/ tests/ scripts/
ruff format --check lummenna/ tests/ scripts/
mypy lummenna/ scripts/ --ignore-missing-imports
pytest -q                                  # coverage floor 50%; canonical cell ratchets at 75%
python -m lummenna.dev <changed-files>     # guardrail scan (AGENTS.md Rules 1–3)
```

---

## How to Contribute

### 1. Reporting Bugs

Before opening an issue:

1. Search existing issues to avoid duplicates
2. Test against the latest `main` branch

When reporting, use the bug report template — it asks for device, versions,
reproduction steps, and logs (with `[LUMMENNA:*]` prefix lines).

### 2. Suggesting Features

Feature requests should align with Lummenna's core philosophy:

> Sovereign-first. Edge-native. Biologically-grounded. Palace-structured.

Open a GitHub Discussion first for major features. For small enhancements, an issue is fine.

### 3. Contributing Code

#### Code Standards

- **Lint & format:** `ruff check` + `ruff format --check` over `lummenna/`,
  `tests/`, and `scripts/` — ruff 0.17.7, the version CI pins; `pre-commit`
  runs the same tools on the same scopes
- **Types:** `mypy lummenna/ scripts/ --ignore-missing-imports` must pass;
  add type hints for new public APIs
- **Tests:** `pytest tests/` must pass. Coverage floor is 50%; the canonical
  CI cell (ubuntu / 3.12) ratchets at 75% — raise the floor after each release,
  never lower it in the same change
- **Guardrails:** generated code is scanned by `python -m lummenna.dev`
  (AGENTS.md Rules 1–3: no vaporware, no false claims, roadmap ≠ present
  capability) — keep it passing on changed files
- **Docstrings:** Google-style for all public modules/classes/functions
- **Naming:** follow the twin-force lexicon (room, locus, dim, illuminate —
  not delete, slot, fetch)

#### Branch Naming

```
feat/<short-description>       # New feature
fix/<short-description>        # Bug fix
docs/<short-description>       # Documentation
refactor/<short-description>   # Code restructuring
test/<short-description>       # Test-only changes
```

#### Commit Messages

Use conventional commits:

```
feat: add optical forgetting scheduler for RPi5
fix: resolve race condition in consolidation pipeline
docs: update deployment guide with Nginx example
test: add BEIR benchmark for retrieval_dense
refactor: simplify TFC state machine transitions
```

#### Pull Request Process

1. Fork the repository
2. Create a feature branch (see naming above)
3. Make your changes with tests
4. Run the gates above (`ruff`, `mypy`, `pytest`, guardrails)
5. Update `CHANGELOG.md` under `[Unreleased]`
6. Open a PR against `main`: clear description, linked issues (`Fixes #…`),
   and the CLA checkbox ticked
7. Address review feedback; a maintainer merges when CI passes and review
   is approved

---

## Architecture Guidelines

### The Twin-Force Rule

Every change should respect the duality:

- **Memory (Force A)** = substantive, concrete, archival
- **Context (Force B)** = active, verbal, ephemeral
- **Lummenna (Unification)** = light, balance, the intersection

### Adding a New Room

Rooms are top-level categories in the palace. To add one:

1. Define in `lummenna/data/schema.sql` (if schema change needed)
2. Add retrieval path in `lummenna/force/mnemonic/retrieval_*.py`
3. Register in `lummenna/search.py` pipeline
4. Add test in `tests/test_retrieval_*.py`
5. Update the relevant official root document when public behavior changes

### Adding a Forgetting Level

The forgetting stack is L1-L4. If you need L5:

1. Create `lummenna/force/mnemonic/forgetting_l5_*.py`
2. Hook into `lummenna/sleep.py` consolidation scheduler
3. Add compliance audit logging
4. Write test in `tests/test_forgetting_*.py`

---

## Documentation Contributions

Docs live in:

- `README.md` — project overview and quickstart
- `SECURITY.md` — security model and disclosure policy
- `INTEGRATIONS.md` — supported integration setup
- `docs/design/` — architecture decision records (ADRs)
- `docs/whitepaper/` — research papers and whitepapers
- Inline docstrings — API reference

When documenting:

- Use the Lummenna lexicon (Memory Palace, Context Window, Dimming, Consolidation, etc.)
- Provide working code examples
- Include expected output where helpful
- Keep line length <= 100 characters

---

## Testing Guidelines

### Unit Tests

```python
def test_consolidation_creates_summary_chunk(db_conn, mock_embedder):
    """Consolidation should produce a summary chunk with V(m) > 0.5."""
    from lummenna.force.mnemonic.consolidation import consolidate_room

    result = consolidate_room(db_conn, room_name="test_room")
    assert result > 0
```

### Integration Tests

Use `tests/conftest.py` fixtures:

- `db_conn` — in-memory SQLite with full schema
- `mock_embedder` — deterministic embedding generator
- `test_config` — generic device profile

### Benchmarks

Performance-critical changes should include benchmarks:

```bash
cd benchmarks
python benchmark_retrieval.py --backend sqlite-vec --dataset beir/scifact
```

---

## Recognition

Contributors are recognized as **Luminary** members. Significant contributions receive:

- Attribution in `CHANGELOG.md` and release notes
- Luminary badge in GitHub profile
- Optional: enamel pin for major architectural contributions

---

## For Maintainers

### Commit identity policy (enforced locally)

Every commit and push that lands on `main` is made by the `Lummenna` account.
Versioned git hooks in `.githooks/` block commits and pushes made with any
other identity before they leave a maintainer's machine. Enable them once
after cloning:

```bash
./scripts/setup-identity.sh
```

This sets `core.hooksPath=.githooks` and your local commit identity to the
`Lummenna` account. Pushing also requires a token with write access on the
`Lummenna` account (and the `workflow` scope when changing
`.github/workflows/`).

> **Contributors do not run `setup-identity.sh`.** Commit from your own fork
> with your own identity — the CLA (above) is what makes your contribution
> mergeable.

Server-side branch protection on `main` (required status checks, PR-only
merges) is planned once the CI gates are green there; until then the hooks
are the enforcement layer.

---

## Questions?

- GitHub Discussions: https://github.com/Lummenna/Lummenna/discussions
- Matrix: #lummenna:matrix.org
- Security: security@lummenna.ai

---

*Thank you for helping local AI agents remember what matters and forget what doesn't.*