# SPDX-License-Identifier: BSD-3-Clause
"""What build.yml still has to build and test for a crysta commit (edi ADR-0147).

python3 recipe/tools/crysta_pin.py state --sha SHA --set linux|full
    prints `run=` for $GITHUB_OUTPUT. A commit is tested once: a run that finds
    its qualification names the run that made it, and one that finds another run testing the
    commit waits for that run. A published release answers for both sets, and `full` ends at once
    when another `full` run is at work on the commit. Nothing skips these checks.
python3 recipe/tools/crysta_pin.py machine --sha SHA
    prints `run=true` when this machine has AVX-512 and no earlier job of the run tested it

Archives that are gone or were made by another recipe count as not tested, so the results always
belong to the archives edi takes.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from crysta_parts import CAPABLE, api, latest, stored_by, uploads
from crysta_recipe import gh, recipe
from crysta_sdk import COMPILED, NATIVE
from crysta_sdk_reuse import index_name, newest, trusted
from publish import releases

QUALIFIED = 'crysta-qualification-{set}-{sha}'
TESTING = 'crysta-testing-{set}-{sha}'
MACHINE = 'crysta-avx512-{sha}'
DEADLINE = 4 * 3600  # an archive's own build and its queue
PAUSE = 30
FLAG = 'avx512f'  # what crysta's own dispatcher asks the CPU for


def artifacts(repo: str, name: str) -> list[dict]:
    listed = gh('api', f'repos/{repo}/actions/artifacts?name={name}&per_page=100')
    return json.loads(listed).get('artifacts') or []


def of(repo: str, pattern: str, sha: str, asked: str) -> tuple[int, int] | None:
    """The run and attempt that stored this for the commit; the full set holds the Linux one."""
    for name in dict.fromkeys((asked, 'full')):
        title = pattern.format(set=name, sha=sha)
        if artifact := newest(artifacts(repo, title), title):
            run = artifact['workflow_run']['id']
            record = json.loads(gh('api', f'repos/{repo}/actions/runs/{run}'))
            return run, record['run_attempt']
    return None


def testing(repo: str, sha: str, asked: str, own: int) -> int | None:
    """Another run that is testing this commit now."""
    for name in dict.fromkeys((asked, 'full')):
        title = TESTING.format(set=name, sha=sha)
        for artifact in artifacts(repo, title):
            run = (artifact.get('workflow_run') or {}).get('id')
            if not run or run == own or artifact.get('expired'):
                continue
            if json.loads(gh('api', f'repos/{repo}/actions/runs/{run}'))['status'] != 'completed':
                return run
    return None


def published(repo: str, sha: str) -> bool:
    """Whether the commit's release is out. One that can still be changed is refused."""
    for release in releases(repo, f'build-{sha}'):
        if release['draft']:
            continue
        if release.get('immutable') is not True:
            raise SystemExit(f'crysta-pin: build-{sha} is published but can still be changed')
        print(f'crysta-pin: build-{sha} is published', file=sys.stderr)
        return True
    return False


def state(repo: str, sha: str, asked: str) -> str:
    """Whether this run builds and tests the commit: `true` or `false`."""
    if published(repo, sha):
        return 'false'
    platforms = ('linux-64',) if asked == 'linux' else (*NATIVE, *COMPILED)
    own, started = int(os.environ['GITHUB_RUN_ID']), time.monotonic()
    while True:
        # Another run is read first: one that ends between the two reads has stored its result.
        other = testing(repo, sha, asked, own)
        done = of(repo, QUALIFIED, sha, asked)
        if done or not other or time.monotonic() - started > DEADLINE:
            break
        print(f'crysta-pin: run {other} is testing crysta {sha}', file=sys.stderr)
        if asked == 'full':
            return 'false'  # that run publishes the commit
        time.sleep(PAUSE)
    made = recipe()
    names = [index_name(platform, sha, made) for platform in platforms]
    missing = [name for name in names if not trusted(repo, artifacts(repo, name), name)[0]]
    if done and not missing:
        # Whoever asks for the jobs' results finds their run here.
        run = f'run={done[0]}/{done[1]}'
        print(f'crysta-ci qualified sha={sha} set={asked} {run}', file=sys.stderr)
        # The run may have published it since the first look.
        if asked == 'full' and not published(repo, sha):
            raise SystemExit(
                f'crysta-pin: run {done[0]} passed but published nothing; rerun its failed jobs'
            )
    return str(bool(missing) or not done).lower()


def machine(repo: str, sha: str, cpuinfo: Path = Path('/proc/cpuinfo')) -> bool:
    """Whether this job is the one that runs the tests that need AVX-512.

    An earlier job's record counts by the job's latest execution: a failed job that is run again
    must not take its own old record for a result and pass without a test.
    """
    name, own = MACHINE.format(sha=sha), int(os.environ['GITHUB_RUN_ID'])
    kept = [a for a in artifacts(repo, name) if (a.get('workflow_run') or {}).get('id') == own]
    listed = f'repos/{repo}/actions/runs/{own}/jobs?filter=all&per_page=100'
    earlier = [
        job
        for title, job in latest(api(listed, 'jobs') if kept else []).items()
        if title.startswith(CAPABLE[0]) and job.get('status') == 'completed'
    ]
    if any(stored_by(uploads(repo, job), kept, name) for job in earlier):
        print('crysta-pin: an earlier job of this run has tested it', file=sys.stderr)
        return False
    lines = cpuinfo.read_text(encoding='utf-8').splitlines()
    flags = next((line.split(':')[1].split() for line in lines if line.startswith('flags')), [])
    print(f'crysta-pin: this machine has{"" if FLAG in flags else " no"} AVX-512', file=sys.stderr)
    return FLAG in flags


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    asked = sub.add_parser('state')
    asked.add_argument('--set', choices=('linux', 'full'), required=True)
    for command in (asked, sub.add_parser('machine')):
        command.add_argument('--sha', required=True)
    args = parser.parse_args()
    repo = os.environ['GITHUB_REPOSITORY']
    if args.command == 'machine':
        print(f'run={str(machine(repo, args.sha)).lower()}')
        return 0
    print(f'run={state(repo, args.sha, args.set)}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
