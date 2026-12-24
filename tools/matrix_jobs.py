# SPDX-License-Identifier: BSD-3-Clause
"""Matrix jobs that a run lists under two names.

GitHub lists a matrix job that is cancelled or skipped before it starts once, under its unexpanded
name, such as `test · Linux · ${{ matrix.shard }}`. A later attempt that runs the job lists
`test · Linux · 1/6` and so on, so comparing names alone keeps the old row as the job's latest.
"""

from __future__ import annotations

import re

EXPRESSION = re.compile(r'\$\{\{.*?\}\}')
SEPARATOR = ' · '


def expanded(name: str) -> re.Pattern[str] | None:
    """The form of a placeholder's expanded names, or None when it does not say whose it is."""
    fixed = EXPRESSION.split(name)
    if len(fixed) == 1 or not any(SEPARATOR in text for text in fixed):
        return None
    return re.compile('[^·]+'.join(re.escape(text) for text in fixed))


def without_replaced(jobs: list[dict]) -> list[dict]:
    """The executions without each placeholder whose job a later attempt ran."""

    def attempt(job: dict) -> int:
        return int(job.get('run_attempt') or 1)

    def replaced(job: dict) -> bool:
        names = expanded(job.get('name') or '')
        return names is not None and any(
            attempt(other) > attempt(job) and names.fullmatch(other.get('name') or '')
            for other in jobs
        )

    return [job for job in jobs if not replaced(job)]
