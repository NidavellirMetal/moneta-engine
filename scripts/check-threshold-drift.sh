#!/bin/sh
# Fail when the project gates are below the pinned guardrails profile.
set -eu

cd "$(git rev-parse --show-toplevel)"
PROFILE=docs/guardrails/python/profile.thresholds.yml

expect() {
	if ! grep -F -q -- "$1" pyproject.toml; then
		echo "pinned gates drifted: pyproject.toml lacks $1" >&2
		exit 1
	fi
}

branches="$(python3 scripts/read-threshold.py "${PROFILE}" branch_coverage)"
docs="$(python3 scripts/read-threshold.py "${PROFILE}" doc_coverage)"
complexity="$(python3 scripts/read-threshold.py "${PROFILE}" max_cyclomatic_complexity)"
mutation="$(python3 scripts/read-threshold.py "${PROFILE}" mutation_score_min)"
copied="$(python3 scripts/read-threshold.py classify/mutation-profile.yml mutation_score_min)"
if [ "${mutation}" != "${copied}" ]; then
	echo "pinned gates drifted: classify/mutation-profile.yml has ${copied}, not ${mutation}" >&2
	exit 1
fi
expect "--cov-fail-under=${branches}"
expect "fail-under = ${docs}"
expect "max-complexity = ${complexity}"
echo "coverage ${branches}, docs ${docs}, complexity ${complexity}, mutation ${mutation}"
