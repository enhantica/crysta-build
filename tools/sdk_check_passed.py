# SPDX-License-Identifier: BSD-3-Clause
"""Refuse a reused macOS SDK whose own build was not checked for the files left to it.

    python3 recipe/tools/sdk_check_passed.py RECORD

Files that only macOS compiles are not compiled by the two compile jobs. The macOS build shows that
it read them (edi ADR-0153), and a reused archive leaves no such record. RECORD is the archive's
producer record, which names the run, attempt and job that built it: that very job must have passed
the check. Another attempt of the run says nothing about this archive.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from crysta_recipe import gh

JOB = 'crysta-sdk / crysta SDK · osx-arm64'
STEP = 'Check the SDK build read the files left to it'


def passed(jobs: list[dict], run: int, attempt: int) -> bool:
    """Whether this attempt's one macOS job passed, with the check in it."""
    made = [
        job
        for job in jobs
        if (job.get('name'), job.get('run_id'), job.get('run_attempt')) == (JOB, run, attempt)
    ]
    return (
        len(made) == 1
        and made[0].get('conclusion') == 'success'
        and any(
            step.get('name') == STEP and step.get('conclusion') == 'success'
            for step in made[0].get('steps') or []
        )
    )


def problem(record: object) -> str:
    """Why the archive with this producer record may not be reused, or nothing."""
    said = record if isinstance(record, dict) else {}
    run, attempt = said.get('run'), said.get('attempt')
    if said.get('job') != JOB or any(type(n) is not int or n < 1 for n in (run, attempt)):
        return 'the record names no macOS job, run and attempt'
    path = f'repos/{{owner}}/{{repo}}/actions/runs/{run}/attempts/{attempt}/jobs?per_page=100'
    lines = gh('api', '--paginate', path, '--jq', '.jobs[] | tojson').splitlines()
    if passed([json.loads(line) for line in lines if line.strip()], run, attempt):
        return ''
    return (
        f'attempt {attempt} of run {run} built this SDK without passing the check of the files '
        'left to macOS'
    )


if __name__ == '__main__':
    sys.exit(problem(json.loads(Path(sys.argv[1]).read_bytes())) or 0)  # '' would exit 1
