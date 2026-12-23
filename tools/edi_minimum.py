# SPDX-License-Identifier: BSD-3-Clause
"""Refuse an edi commit from before its actions kept crysta's key to fixed commits.

    python3 recipe/tools/edi_minimum.py SHA

A job reads nothing of the checkout and gets no key before this has passed.
"""

from __future__ import annotations

import re
import sys

from crysta_recipe import gh

# The merge into edi's dev that repaired the Windows compile check; every action the key goes to was pinned before
# it. All zeros accepts no commit.
MINIMUM = '2c8b3d8685b075ab2812caf39d6314bd45c4a6a9'


def problem(sha: str, minimum: str = MINIMUM) -> str:
    """Why this edi commit may not be used, or nothing."""
    if not re.fullmatch('[0-9a-f]{40}', sha):
        return f'not a full commit id (40 lowercase hex): {sha}'
    if minimum == '0' * 40:
        return 'no minimum edi commit is recorded yet'
    status = gh('api', f'repos/enhantica/edi/compare/{minimum}...{sha}', '--jq', '.status').strip()
    if status in {'ahead', 'identical'}:
        return ''
    return f'edi {sha} does not contain {minimum}, which pins the actions the key goes to'


if __name__ == '__main__':
    sys.exit(problem(*sys.argv[1:2] or ['']) or 0)  # an empty string would exit 1
