# Public Evidence Audit: QuantumindSSI Ltd

**Date:** 30 August 2026
**Scope:** the company's public-facing evidence surface. The `Qweb` website
repository, the GitHub account topology, and the attribution state of the
company's published code.
**Status:** audit complete, remediation not started.

This document records what was examined, what was verified against primary
sources, what is defective, and what happens next. It contains company and
engineering facts only. Personal, financial and immigration material is held
outside version control and is not reproduced here.

---

## 1. What was done

| Activity | Outcome |
|---|---|
| Full content audit of the `Qweb` static site, 19 pages | Claim inventory with `file:line` provenance |
| Verification of company identity | Companies House record retrieved |
| Verification of GitHub account topology | Three accounts mapped, one third-party collision identified |
| Verification of repository provenance | Fork status established per repository |
| Verification of commit attribution | Defect found, see section 4 |
| Review of the draft business plan narrative | Regulatory claims checked against GOV.UK |
| Tooling | Three tested shell utilities written, see section 6 |

---

## 2. Verified company identity

Retrieved from Companies House, 30 August 2026:

> **QUANTUMINDSSI LTD**
> Company number **17054752**
> Incorporated **25 February 2026**
> Registered office: 25 Ardgowan Grove, Wolverhampton, England, WV4 6DZ

The company is real and correctly named. The canonical spelling for every asset
is **QuantumindSSI**, matching the register exactly.

**Defect:** the company number and registered office appear nowhere on
`quantumindssi.com`. UK trading disclosure rules generally require a limited
company's website to state its registered name, number, place of registration
and registered office. The site states only the trading name and "London ·
United Kingdom".

**Discrepancy:** the registered office is Wolverhampton. The site claims a
London corporate headquarters plus offices in Abuja, San Francisco and Shenzhen,
none with addresses.

---

## 3. GitHub account topology

| Account | Type | ID | Contents |
|---|---|---|---|
| `Thundastormgod` | User | 73486309 | 68 repos. Personal. Mix of originals and forks |
| `QuantumindSSI` | **User** | 277343853 | 7 repos. Correct name, wrong account type |
| `QuantmindSSI` | **Organization** | 297810579 | Correct type, wrong name. Holds `lummenna`, `QuantuML`, `hermes-agent`, `CTO-MCP`, `lumen`, `Partyhause`, `autogtm` |
| `quantmind` | Organization | 144099 | **Not ours.** Dynamic Quant Limited, Companies House 06746102, domain-verified for quantmind.com |

**Constraint:** GitHub has one global namespace shared by users and
organisations. A user account and an organisation cannot both be named
`QuantumindSSI`. Consolidation to a single account bearing that name is
required, and the surviving account should be the organisation.

**Defect:** the website links to the user account and the personal account. It
does not link the organisation, which holds the company's most relevant work.

---

## 4. Commit attribution defect

**Severity: high.** This is the most consequential technical finding.

Sampled from `QuantmindSSI/QuantuML` via the GitHub API:

```json
"commit": {
  "author": {
    "name":  "Oluwaferanmi",
    "email": "oluwaferanmi@Oluwaferanmis-MacBook-Air.local",
    "date":  "2026-08-12T14:25:56Z"
  }
},
"author": null,
"committer": null
```

Commits are authored under a `.local` machine hostname rather than a verifiable
email address. GitHub cannot resolve this to an account, therefore:

- `"author": null` and `"committer": null` on every commit
- the contributors API returns `[]` for `QuantuML` and `hermes-agent`
- commits render as an unlinked plain name, with no avatar or profile link
- no activity appears in the account's contribution graph

The published code is therefore **not attributable to its author by any third
party**. For a company whose principal demonstrable asset is its engineering
output, this removes the independent corroboration that made the output
evidential in the first place.

Remediation is low risk on these repositories specifically: every one has
`forks_count: 0`, `stargazers_count: 0` and no external contributors, so a
history rewrite breaks no downstream consumer. That will not stay true.

---

## 5. Findings by severity

### High

- **H1** Commit attribution defect across organisation repositories. Section 4.
- **H2** The website promotes forks of third-party projects under a "Founder"
  heading. One card is titled with the upstream project's own name while
  linking to a fork of it. Original company work is largely unlinked.
- **H3** Company number and registered office absent from the website.
- **H4** The website's stated scope, 13 pillars and 260 products, is not
  supported by any enumeration, and two pages publish mutually inconsistent
  definitions of the same 13 pillars.
- **H5** Several site claims cannot currently be evidenced: a security
  certification, sector partnerships, pilot deployments, four international
  offices, and performance figures published without method.

### Medium

- **M1** Account naming is inconsistent across three GitHub accounts and the
  company register.
- **M2** Licence terms are inconsistent across organisation repositories: MIT,
  GPL-3.0, Apache-2.0 and unspecified. One asset carrying GPL-3.0 warrants a
  deliberate decision before it reaches a shipped product.
- **M3** Three organisation repositories are described as "Backup of X from
  development machine". If pushed as bulk dumps they carry no development
  history, which materially reduces their evidential value. Commit depth needs
  checking per repository.
- **M4** The draft business plan narrative asserts a specific regulatory
  deadline that is not corroborated by the relevant GOV.UK guidance. The
  surrounding framework is accurate; the date is not supported. Detail in
  section 7.

### Low

- **L1** The site describes a GitHub user account as an "organisation".
- **L2** No domain verification on the GitHub organisation. It is free and it
  is the cheapest available third-party corroboration that the organisation and
  `quantumindssi.com` are the same party.

---

## 6. Tooling produced

Three shell utilities, each tested against constructed fixtures before use:

| Tool | Purpose | Verified behaviour |
|---|---|---|
| `contribution-report.sh` | Per-repository commit evidence: first commit, last commit, commit counts, lines changed | Correct counts and dates; handles non-matching authors, non-git directories and empty directories |
| `fork-delta.sh` | For forks only: commits reachable from HEAD that no upstream branch contains | Correctly excluded upstream commits, counted only local contributions |
| `fix-commit-identity.sh` | Rewrites author and committer identity across all branches and tags | 8 fields across 4 commits on 2 branches plus a tag; **all commit dates preserved exactly**; pre-rewrite history retained under `refs/original/` |

The tools live with the audit material outside this repository. See section 9.

---

## 7. Regulatory claim check

The draft business plan positions the first market as small and medium
subcontractors in the MOD supply chain, driven by cyber compliance obligations.
Checked against `https://www.gov.uk/guidance/cyber-security-model`, last updated
6 March 2026:

| Claim | Result |
|---|---|
| Def Stan 05-138 is the controls standard | Correct, Issue 4 current |
| Cyber Risk Profile "Level 0" exists | Correct, CSMv4 introduced Levels 0 to 3 |
| Defence Cyber Certification exists | Correct, delivered with IASME as certification authority |
| Requirement is increasing | Correct: "suppliers should expect to see increasing requirement" |
| DCC sits "under Def Stan 05-138" | Imprecise. DCC evidences compliance with the CSM; Def Stan 05-138 lists the controls |
| A 31 December 2026 deadline | **Not corroborated.** No such date on the page |

**A stronger and fully citable argument is already available.** GOV.UK
documents flow down under DEFCON 658: primes are contractually required to push
cyber requirements to subcontractors and onward through every tier, with a
worked example. That mechanism continuously produces the target customer, and
it does not depend on a deadline. Annual SAQ re-assessment on the contract
anniversary is a further documented, recurring compliance event.

One constraint to respect in any product claim: GOV.UK states that a valid DCC
certificate does **not yet** exempt a supplier from the Supplier Assurance
Questionnaire, and that completing the full SAQ "remains mandatory".

---

## 8. Lummenna's own position in this

Lummenna is not currently referenced in any company-facing material, and it is
the most substantial engineering asset the company holds. Relevant properties,
from this repository:

- Offline commercial licensing: signing-key custody, seat enforcement as
  maximum concurrent tenants, offline revocation via an embedded identifier
  denylist, and fail-closed handling of adversarial licence payloads.
- Separation of `PRO_FEATURES` from `PLANNED_PRO_FEATURES`, with a CI-enforced
  guardrail preventing undelivered features from being advertised.
- Deployment substrate: Helm charts, container build, infrastructure and a
  unified deploy pipeline.
- Security posture: API key middleware, rate limiting, request size limits,
  security headers, documented encryption position, enforced store permissions.
- A test suite that fails any test opening a non-local socket.

**Offline licensing with revocation is precisely the commercial mechanism a
sealed, air-gapped on-premises appliance requires**, and it is the part most
teams have not solved. It is shipped code, in a repository with genuine commit
history and pull request workflow, and it directly supports the product thesis
the company is preparing to present. It should be cited.

The same applies to `QuantuML`, which describes itself as a sovereign AI edge
model suite with fine-tuned small language models for post-quantum cryptography
and crypto vulnerability analysis, including a data pipeline over NVD CVE
records. That is the security and edge-inference thesis in code.

---

## 9. Next actions

Ordered by leverage. Items 1 to 3 are prerequisites for everything downstream.

- [ ] **N1** Register and verify a real email address on the GitHub account.
      Nothing else in this list works until this is done.
- [ ] **N2** Set `git config --global user.email` and `user.name` to the
      verified identity, stopping further unattributed commits.
- [ ] **N3** Repair attribution on `QuantuML`, `hermes-agent` and `lummenna`
      using `fix-commit-identity.sh`. Confirm dates unchanged, then
      force-push with lease.
- [ ] **N4** Check commit depth on the three "Backup of X" repositories with
      `contribution-report.sh`. Do not cite any repository with no history.
- [ ] **N5** Consolidate GitHub accounts: transfer the 7 repositories from the
      `QuantumindSSI` user account into the organisation, rename the emptied
      user account, then immediately rename the organisation to
      `QuantumindSSI`. Steps must run back to back; the name is unclaimed
      between them.
- [ ] **N6** Enable domain verification on the organisation.
- [ ] **N7** Remove fork cards from the website, in particular the card titled
      with an upstream project's name. Replace with original work.
- [ ] **N8** Add company number 17054752 and the registered office to the site
      footer and contact page.
- [ ] **N9** Delete or evidence every unsupported site claim: certification,
      partnerships, pilots, offices, performance figures.
- [ ] **N10** Reconcile the two conflicting pillar taxonomies and remove the
      unsupported product count.
- [ ] **N11** Replace the uncorroborated regulatory deadline in the plan
      narrative with the DEFCON 658 flow-down and annual SAQ arguments.
- [ ] **N12** Decide the licence position across organisation repositories,
      resolving the unspecified terms and the GPL-3.0 asset.
- [ ] **N13** Cite Lummenna and QuantuML in company-facing material.

---

## 10. Where material lives

| Material | Location | Version controlled |
|---|---|---|
| Website source and claim inventory | `Qweb/` | Yes |
| Full audit pack, risk register, tooling | `Qweb/visa/` | **No, deliberately ignored** |
| This summary | `lummenna/docs/status/` | Yes |
| Personal, financial and immigration material | outside all repositories | No |

The audit pack is excluded from version control because Azure Static Web Apps
serves every committed path in the `Qweb` repository, and because the pack
contains personal data that does not belong in a code repository.

---

## 11. Note on the CLA ownership attestation

`docs/cla/ownership-attestation-oluwaferanmi-alias.md` was staged for removal
from tracking during this session and has been restored. It should be retained.
An attestation linking an alias account's contributions to a named individual is
directly relevant to the attribution problem in section 4, and is a document a
reviewer may ask for.
