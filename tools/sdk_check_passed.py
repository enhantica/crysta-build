# SPDX-License-Identifier: BSD-3-Clause
"""Refuse a reused macOS SDK whose own build was not checked for the files left to it.

    python3 recipe/tools/sdk_check_passed.py RUN

Files that only macOS compiles are not compiled by the two compile jobs. The macOS build shows that
it read them (edi ADR-0153), and a reused archive leaves no such record: here the run that built it
must have passed that check.
"""

from __future__ import annotations

import json
import re
import sys

from crysta_recipe import gh

JOB = 'crysta-sdk / crysta SDK · osx-arm64'
STEP = 'Check the SDK build read the files left to it'


def passed(jobs: list[dict]) -> bool:
    """Whether the macOS job passed with the check in it, in any attempt of the run."""
    return any(
        job.get('name') == JOB
        and job.get('conclusion') == 'success'
        and any(
            step.get('name') == STEP and step.get('conclusion') == 'success'
            for step in job.get('steps') or []
        )
        for job in jobs
    )


def problem(run: str) -> str:
    """Why the archive this run built may not be reused, or nothing."""
    if not re.fullmatch(r'[1-9][0-9]*', run):
        return f'not a run id: {run!r}'
    path = f'repos/{{owner}}/{{repo}}/actions/runs/{run}/jobs?filter=all&per_page=100'
    lines = gh('api', '--paginate', path, '--jq', '.jobs[] | tojson').splitlines()
    if passed([json.loads(line) for line in lines if line.strip()]):
        return ''
    return f'run {run} built this SDK without passing the check of the files left to macOS'


if __name__ == '__main__':
    sys.exit(problem(*sys.argv[1:2] or ['']) or 0)  # an empty string would exit 1
