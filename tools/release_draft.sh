#!/usr/bin/env bash
# Creates the DRAFT GitHub release for the version at HEAD. Run on main once the release
# PR is merged. Publishing the draft stays a manual click (-> publish.yml -> PyPI).
set -euo pipefail

# shellcheck source=tools/release_lib.sh
source "$(dirname "$0")/release_lib.sh"

REPO_URL="https://github.com/litestar-org/litestar.git"

if ! git diff --quiet || ! git diff --cached --quiet; then
	echo "✖ working tree is not clean — commit or stash first." >&2
	exit 1
fi

git fetch -q "${REPO_URL}" main
if ! git merge-base --is-ancestor HEAD FETCH_HEAD; then
	echo "✖ HEAD is not on litestar-org/litestar main — merge the release PR, then pull main." >&2
	exit 1
fi

VERSION="$(version_at FETCH_HEAD)"
TAG="v${VERSION}"
if ! is_release_version "${VERSION}"; then
	echo "✖ ${VERSION} is not a release version (expected X.Y.Z, optionally aN | bN | rcN | .postN | .devN)." >&2
	exit 1
fi

if git ls-remote --exit-code --tags "${REPO_URL}" "refs/tags/${TAG}" >/dev/null 2>&1; then
	echo "✖ tag ${TAG} already exists — ${VERSION} is already released." >&2
	exit 1
fi

# The release is the commit that set this version, not the tip of main: anything merged
# after the release PR must stay out of the tag.
if ! SHA="$(release_commit FETCH_HEAD)"; then
	echo "✖ could not find the commit that set the version to ${VERSION} on main." >&2
	exit 1
fi
if ! git merge-base --is-ancestor "${SHA}" HEAD; then
	echo "✖ your checkout does not contain the ${TAG} release commit yet — pull main." >&2
	exit 1
fi

echo "→ creating the draft release ${TAG} at $(git log -1 --format='%h %s' "${SHA}")"
LATER="$(git rev-list --count "${SHA}..FETCH_HEAD")"
if [ "${LATER}" -gt 0 ]; then
	echo "  ${LATER} commit(s) merged to main after it are not part of ${TAG}"
fi
uv run python tools/prepare_release.py "${VERSION}" --branch "${SHA}" --create-draft-release

warn_review_notes
