#!/usr/bin/env bash
# Shared allow-list of identities permitted to author/commit to this
# repository. Sourced by the pre-commit and pre-push hooks.
#
# Policy: all maintainer accounts are allowed to author commits. Contributors
# from forks can push to their own forks and open PRs to upstream. All commits
# must be signed (GPG or SSH) for verification.

# Canonical GitHub noreply identities for all maintainer accounts.
# GitHub attributes a commit to an account only when the author/committer email
# is one of the addresses verified on the account — in practice the
# GitHub-provided noreply address below (or the account's verified primary
# email, added here if used).
ALLOWED_NAME="Lummenna"
ALLOWED_EMAILS=(
  "367489562+Lummenna@users.noreply.github.com"
  "374279070+OluwaBurnha@users.noreply.github.com"
  "220732603+oyinekun@users.noreply.github.com"
  "188847240+Oluwaferanmiiii@users.noreply.github.com"
)

# Committer emails permitted IN ADDITION to the author allow-list. GitHub's
# web merge bot ("web-flow") commits merges as noreply@github.com while the
# author remains the original account — this is a trusted server-side
# identity, so it is allowed for the committer slot only, never the author.
ALLOWED_COMMITTER_EMAILS=(
  "367489562+Lummenna@users.noreply.github.com"
  "374279070+OluwaBurnha@users.noreply.github.com"
  "220732603+oyinekun@users.noreply.github.com"
  "188847240+Oluwaferanmiiii@users.noreply.github.com"
  "noreply@github.com"
)

# Return 0 if $1 (an email) is an allowed AUTHOR email, else 1.
identity_email_allowed() {
  local candidate="$1"
  local e
  for e in "${ALLOWED_EMAILS[@]}"; do
    [ "$candidate" = "$e" ] && return 0
  done
  return 1
}

# Return 0 if $1 (a name) is an allowed AUTHOR name, else 1.
identity_name_allowed() {
  local candidate="$1"
  case "$candidate" in
    "Lummenna"|"OluwaBurnha"|"oyinekun"|"Oluwaferanmiiii")
      return 0
      ;;
    *)
      return 1
      ;;
  esac
}

# Return 0 if $1 (an email) is an allowed COMMITTER email, else 1. This is a
# superset of the author list that also trusts GitHub's server-side merge bot.
identity_committer_email_allowed() {
  local candidate="$1"
  local e
  for e in "${ALLOWED_COMMITTER_EMAILS[@]}"; do
    [ "$candidate" = "$e" ] && return 0
  done
  return 1
}

# Check if a commit is signed (GPG or SSH). Returns 0 if signed, 1 otherwise.
# Usage: commit_is_signed <commit_sha>
commit_is_signed() {
  local sha="$1"
  local signature_type
  signature_type=$(git log -1 --format='%G?' "$sha" 2>/dev/null || echo "E")
  case "$signature_type" in
    G|X)  # Good signature, or Valid signature (expired/key expired but valid)
      return 0
      ;;
    *)
      # B = Bad signature (invalid), U = Unsigned (trusted), E = Error, N = None
      return 1
      ;;
  esac
}

# Print the allow-list for error messages.
print_allowed() {
  printf '  name : %s\n' "$ALLOWED_NAME"
  local e
  for e in "${ALLOWED_EMAILS[@]}"; do
    printf '  email: %s\n' "$e"
  done
}