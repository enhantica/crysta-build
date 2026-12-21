# SPDX-License-Identifier: BSD-3-Clause
"""The digest of the files that decide how an archive is built.

    python3 recipe/tools/crysta_recipe.py

An archive of a commit is built again only when one of these files changes.
"""

from __future__ import annotations

import hashlib
import re
import subprocess
import time
from pathlib import Path

# This repository is checked out in a folder of edi's checkout.
RECIPE = Path(__file__).resolve().parents[1]
EDI = RECIPE.parent
# The scripts that compile, pack and record an archive, and the pixi version that installs its
# locked environment. Fetching the source (crysta_fetch.py, its action), setting pixi up and naming
# the run change no byte of an archive, so editing them builds nothing again.
PRODUCER = (
    'tools/ci/pixi-launcher.sh',
    'tools/ci/crysta-compile.sh',
    'tools/ci/crysta_sdk.py',
    'tools/ci/crysta_sdk_record.py',
    'tools/ci/wasm-env.sh',
    'tools/ci/wasm-toolchain.sh',
)
# wasm32 and linux-64-tsan compile in edi's own app environment, so its locked Linux packages
# decide their bytes as crysta's lock decides the native archives'.
LOCK = 'pixi.lock'
LOCK_ENVIRONMENT = 'app'
# The workflow counts without its comments and without the steps that only fetch, set up, cache or
# hand files on; what stays is what runs: the jobs' runners, matrix and settings, and each command.
WORKFLOW_FILE = 'recipe/.github/workflows/archives.yml'
# Every file the recipe reads: a job that computes it must check each of them out.
INPUTS = (WORKFLOW_FILE, LOCK, *PRODUCER)
PASSIVE = re.compile(
    rb'uses: (?:\./\.github/actions/(?:setup-pixi|crysta-source|store)'
    rb'|actions/(?:checkout|cache|cache/restore|cache/save|upload-artifact|download-artifact|setup-python)'
    rb')(?:@\S+)?\s*$'
)
QUIET_KEY = re.compile(rb'^\s*(?:- )?(?:name|timeout-minutes):')


def locked_packages(
    text: str, environment: str = LOCK_ENVIRONMENT, subdir: str = 'linux-64'
) -> bytes:
    """The package entries the lock holds for one environment on one platform, or a refusal."""
    lines = text.splitlines()
    name = subdir
    for at, line in enumerate(lines):
        if (
            line.startswith('- name: ')
            and at + 1 < len(lines)
            and lines[at + 1].strip() == f'subdir: {subdir}'
        ):
            name = line.removeprefix('- name: ').strip()
    found: list[str] = []
    where = ''
    for line in lines:
        if line in {'environments:', 'packages:'} or not line.startswith(' '):
            where = line if line == 'environments:' else ''
            continue
        if where.startswith('environments:') and line == f'  {environment}:':
            where = 'environment'
        elif where == 'environment' and line.startswith('  ') and not line.startswith('   '):
            where = 'environments:'
        elif where == 'environment' and line == f'      {name}:':
            where = 'platform'
        elif where == 'platform' and line.startswith('      - '):
            found.append(line.strip())
        elif where == 'platform':
            where = 'environment'
    if not found:
        raise SystemExit(f'crysta-recipe: {LOCK} holds no {environment} packages for {subdir}')
    return '\n'.join(found).encode()


def workflow_recipe(text: bytes) -> bytes:
    """The workflow's lines that decide an archive's bytes."""
    kept: list[bytes] = []
    block: list[bytes] = []
    dash = -1
    for raw in [*text.split(b'\n'), b'']:
        line, bare = raw, raw.strip()
        indent = len(line) - len(line.lstrip())
        if block and (not bare or indent <= dash) and not bare.startswith(b'#'):
            if not any(PASSIVE.search(entry.strip()) for entry in block):
                kept += block
            block, dash = [], -1
        if not bare or bare.startswith(b'#'):
            continue
        if bare.startswith(b'- ') and dash < 0:
            block, dash = [b'-'], indent
            line = line[:indent] + b'  ' + line[indent + 2 :]
        if QUIET_KEY.match(line):
            continue
        if block:
            block.append(line)
        else:
            kept.append(line)
    return b'\n'.join(kept)


def recipe() -> str:
    """What built the archives, the same for every run of one tree."""
    if missing := [name for name in INPUTS if not (EDI / name).is_file()]:
        raise SystemExit(
            f'crysta-recipe: the checkout lacks {", ".join(missing)}, which the recipe reads'
        )
    digest = hashlib.sha256()
    workflow = workflow_recipe((EDI / WORKFLOW_FILE).read_bytes())
    digest.update(WORKFLOW_FILE.encode() + b'\0' + workflow + b'\0')
    packages = locked_packages((EDI / LOCK).read_text(encoding='utf-8'))
    digest.update(LOCK.encode() + b'\0' + packages + b'\0')
    for name in PRODUCER:
        digest.update(name.encode() + b'\0' + (EDI / name).read_bytes() + b'\0')
    return digest.hexdigest()


def gh(*args: str) -> str:
    """One call of the GitHub CLI, tried three times."""
    for left in (2, 1, 0):
        run = subprocess.run(['gh', *args], capture_output=True, text=True, check=False)
        if run.returncode == 0:
            return run.stdout
        if left:
            time.sleep(10)
    raise SystemExit(f'crysta-recipe: gh {args[0]} failed: {run.stderr.strip()[:200]}')


if __name__ == '__main__':
    print(recipe())
