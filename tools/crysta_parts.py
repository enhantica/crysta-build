#!/usr/bin/env python3
"""Choose the records crysta's qualification reads, from this run's jobs.

    python3 tools/ci/crysta_parts.py --set linux|full --out DIR

Each crysta job counts by its latest execution across the run's attempts. The Python suite's
parts are the ones tools/ci/ci-shards.json plans; each must have its latest execution and the
outcome record whose upload that execution's own log names by ID, never an earlier attempt's.
On the Linux set a red part of the nightly group is set aside by its job, with or without a
record: the long-test rule (owner, 2026-12-20). Every other red crysta job, a missing part or a
missing record fails.

DIR receives records/<artifact>/ for each part, capable/ with the AVX-512 job's record when its
latest execution logged one, and parts.json naming the parts set aside, with their conclusions,
and the parts whose record is required.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path

SHARDS = Path(__file__).resolve().parent / 'ci-shards.json'
PART = 'crysta / python full · Linux · {group} {k}/{n}'
RECORD = 'crysta-python-outcomes-{group}-{k}-{n}'
CAPABLE = ('crysta / avx512 · Linux · ', 'crysta-avx512-')
LONG = 'nightly'  # the group the long-test rule sets aside on the Linux set
# What upload-artifact logs for each upload: the producer execution's own word for its artifact.
UPLOADED = re.compile(r'Artifact (\S+) has been successfully uploaded!.* Artifact ID is (\d+)')


def api(path: str, key: str) -> list[dict]:
    """Every page of a GitHub list, as one list of its items."""
    out = subprocess.run(
        ['gh', 'api', '--paginate', path, '--jq', f'.{key}[] | tojson'],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return [json.loads(line) for line in out.splitlines() if line.strip()]


def uploads(repo: str, job: dict) -> dict[int, str]:
    """The artifacts a job execution's log says it uploaded, by ID."""
    text = subprocess.run(
        ['gh', 'api', '--allow-escape-sequences', f'repos/{repo}/actions/jobs/{job["id"]}/logs'],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return {int(i): name for name, i in UPLOADED.findall(text)}


def latest(jobs: list[dict]) -> dict[str, dict]:
    """Each job name's latest execution: the highest attempt, then the newest job."""
    found: dict[str, dict] = {}
    for job in jobs:
        key = (job.get('run_attempt') or 0, job.get('id') or 0)
        name = job.get('name', '')
        if name not in found or key > (found[name].get('run_attempt') or 0, found[name]['id']):
            found[name] = job
    return found


def stored_by(logged: dict[int, str], artifacts: list[dict], name: str) -> list[dict]:
    """The artifacts of this name whose upload the job execution's own log names by ID."""
    return [
        a
        for a in artifacts
        if a.get('name') == name and not a.get('expired') and logged.get(a.get('id')) == name
    ]


def unpack(repo: str, artifact: dict, into: Path) -> None:
    data = subprocess.run(
        ['gh', 'api', f'repos/{repo}/actions/artifacts/{artifact["id"]}/zip'],
        check=True,
        capture_output=True,
    ).stdout
    into.mkdir(parents=True, exist_ok=True)
    zipfile.ZipFile(io.BytesIO(data)).extractall(into)


def choose(
    jobs: dict[str, dict],
    artifacts: list[dict],
    counts: dict[str, int],
    logged,
    *,
    linux_set: bool,
) -> tuple[dict, dict, list[str]]:
    """The record of each part, the parts set aside, and every problem."""
    problems, records, aside = [], {}, {}
    roster = {
        PART.format(group=g, k=k, n=n): RECORD.format(group=g, k=k, n=n)
        for g, n in counts.items()
        for k in range(1, n + 1)
    }
    long = {
        PART.format(group=LONG, k=k, n=counts.get(LONG, 0))
        for k in range(1, 1 + counts.get(LONG, 0))
    }
    for name, job in jobs.items():
        passed = job.get('conclusion') in {'success', 'skipped'}
        if name.startswith('crysta / ') and not passed and not (linux_set and name in long):
            problems.append(f'{name} is {job.get("status")}/{job.get("conclusion")}')
    for name, record in roster.items():
        job = jobs.get(name)
        if job is None:
            problems.append(f'{name} did not run')
            continue
        mine = stored_by(logged(job), artifacts, record)
        held = linux_set and name in long and job.get('conclusion') != 'success'
        if held:
            aside[record] = {
                'job': name,
                'conclusion': job.get('conclusion'),
                'attempt': job.get('run_attempt'),
                'record': len(mine) == 1,
            }
        if len(mine) == 1:
            records[record] = mine[0]
        elif mine or not held:
            problems.append(
                f'{name} (attempt {job.get("run_attempt")}) stored {len(mine)} {record}'
            )
    return records, aside, problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--set', required=True, choices=('linux', 'full'))
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args()
    repo, run = os.environ['GITHUB_REPOSITORY'], os.environ['GITHUB_RUN_ID']
    jobs = latest(api(f'repos/{repo}/actions/runs/{run}/jobs?filter=all&per_page=100', 'jobs'))
    artifacts = api(f'repos/{repo}/actions/runs/{run}/artifacts?per_page=100', 'artifacts')
    counts = json.loads(SHARDS.read_text(encoding='utf-8'))['crysta_python_full']['Linux']
    logs = {}

    def logged(job: dict) -> dict[int, str]:
        if job['id'] not in logs:
            logs[job['id']] = uploads(repo, job)
        return logs[job['id']]

    records, aside, problems = choose(
        jobs, artifacts, counts, logged, linux_set=args.set == 'linux'
    )
    for line in problems:
        print(f'crysta-parts: {line}', file=sys.stderr)
    if problems:
        return 1
    for name, artifact in records.items():
        unpack(repo, artifact, args.out / 'records' / name)
        if (
            files := len(list((args.out / 'records' / name).rglob('*.jsonl')))
        ) != 1 and name not in aside:
            print(f'crysta-parts: {name} holds {files} record files, not one', file=sys.stderr)
            return 1
    (args.out / 'capable').mkdir(parents=True, exist_ok=True)
    for name, job in jobs.items():  # the AVX-512 record joins only its own job's latest execution
        if name.startswith(CAPABLE[0]):
            for artifact in stored_by(logged(job), artifacts, f'{CAPABLE[1]}{os.environ["SHA"]}'):
                unpack(repo, artifact, args.out / 'capable')
    required = sorted(name for name in records if name not in aside)
    record = {'set_aside': aside, 'required': required}
    (args.out / 'parts.json').write_text(json.dumps(record, indent=1) + '\n')
    for why in aside.values():
        kept = 'kept' if why['record'] else 'absent'
        print(
            f'crysta-parts: set aside by the long-test rule: {why["job"]}'
            f' ({why["conclusion"]}, attempt {why["attempt"]}, record {kept})'
        )
    absent = sum(not why['record'] for why in aside.values())
    print(f'crysta-parts: {len(records)} records of {len(records) + absent} parts')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
