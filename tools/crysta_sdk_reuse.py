# SPDX-License-Identifier: BSD-3-Clause
"""Find the run that built a crysta SDK for a commit and recipe, on any branch.

Each SDK build uploads a small index artifact named for the platform, commit and recipe, and any
run of any branch finds the newest unexpired one that this repository's own SDK job made.
build.yml asks here before it builds.

    python3 recipe/tools/crysta_sdk_reuse.py --repo OWNER/NAME --name ARTIFACT
        prints `run=<id>` and `producer=<id>`, the run named in its record (both empty when no
        run has one), for $GITHUB_OUTPUT
"""

from __future__ import annotations

import argparse
import io
import json
import subprocess
import sys
import zipfile
from collections.abc import Callable
from urllib.parse import quote

PREFIX = 'edi-crysta-sdk-index-'
# The one workflow that calls archives.yml.
CALLERS = frozenset({'.github/workflows/build.yml'})
JOB = 'crysta-sdk / crysta SDK · {platform}'
Reader = Callable[[str], bytes | None]


def index_name(platform: str, sha: str, recipe: str) -> str:
    """The small artifact a build uploads beside its archive, so that any run can find it."""
    return f'{PREFIX}{platform}-{sha}-{recipe}'


def own(artifact: dict) -> bool:
    """Whether a run of this repository's own branch made it, not a fork's."""
    run = artifact.get('workflow_run') or {}
    return run.get('head_repository_id') == run.get('repository_id')


def listed(artifacts: list[dict], name: str) -> list[dict]:
    """The unexpired artifacts with exactly this name, newest first."""
    found = [
        a
        for a in artifacts
        if a.get('name') == name
        and a.get('expired') is False
        and own(a)
        and isinstance((a.get('workflow_run') or {}).get('id'), int)
    ]
    return sorted(found, key=lambda a: a.get('created_at') or '', reverse=True)


def newest(artifacts: list[dict], name: str) -> dict | None:
    """The newest unexpired artifact with exactly this name."""
    found = listed(artifacts, name)
    return found[0] if found else None


def newest_run(artifacts: list[dict], name: str) -> str:
    """The run of the newest unexpired artifact with exactly this name, or ''."""
    found = newest(artifacts, name)
    return str(found['workflow_run']['id']) if found else ''


def api(path: str) -> bytes | None:
    """One GitHub API answer as bytes, or None when it cannot be read."""
    read = subprocess.run(['gh', 'api', path], capture_output=True, check=False)
    return None if read.returncode else read.stdout


def made_here(repo: str, run: int, platform: str, read: Reader = api) -> bool:
    """Whether this repository's own SDK workflow ran it, on its own branch, and the job passed."""
    found, jobs = read(f'repos/{repo}/actions/runs/{run}'), None
    if found is not None:
        jobs = read(f'repos/{repo}/actions/runs/{run}/jobs?filter=latest&per_page=100')
    if found is None or jobs is None:
        return False
    found = json.loads(found)
    if (
        (found.get('repository') or {}).get('full_name') != repo
        or (found.get('head_repository') or {}).get('full_name') != repo
        or found.get('path') not in CALLERS
        or found.get('head_branch') != 'main'
    ):
        return False
    job = JOB.format(platform=platform)
    return any(
        j.get('name') == job and j.get('conclusion') == 'success'
        for j in json.loads(jobs).get('jobs') or []
    )


def producer(repo: str, artifact: dict, read: Reader = api) -> int | None:
    """The run that the record in this index names, or None."""
    data = read(f'repos/{repo}/actions/artifacts/{artifact["id"]}/zip')
    if data is None:
        return None
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = archive.namelist()
            if len(names) != 1:
                return None
            run = json.loads(archive.read(names[0])).get('run')
    except (zipfile.BadZipFile, ValueError, AttributeError):
        return None
    return run if isinstance(run, int) and not isinstance(run, bool) else None


def trusted(repo: str, artifacts: list[dict], name: str, read: Reader = api) -> tuple[str, str]:
    """The newest run holding this index that this repository's SDK job made, and its producer.

    An index found by name alone could come from any run, a fork's included: its run, and the
    earlier run its record names when the archive was reused, must both be ours.
    """
    platform = name.removeprefix(PREFIX).rsplit('-', 2)[0]
    for artifact in listed(artifacts, name):
        run = artifact['workflow_run']['id']
        if not made_here(repo, run, platform, read):
            continue
        made = producer(repo, artifact, read)
        if made is not None and (made == run or made_here(repo, made, platform, read)):
            return str(run), str(made)
    return '', ''


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--repo', required=True)
    parser.add_argument('--name', required=True)
    args = parser.parse_args()
    path = f'repos/{args.repo}/actions/artifacts?name={quote(args.name)}&per_page=100'
    read = subprocess.run(['gh', 'api', path], capture_output=True, text=True, check=False)
    if read.returncode:
        # Not knowing is a build, never a failure: the SDK is then built as before.
        print(
            f'crysta-sdk-reuse: cannot list artifacts: {read.stderr.strip()[:200]}',
            file=sys.stderr,
        )
        print('run=\nproducer=')
        return 0
    run, made = trusted(args.repo, json.loads(read.stdout).get('artifacts') or [], args.name)
    print(f'crysta-sdk-reuse: {args.name}: {"run " + run if run else "none"}', file=sys.stderr)
    print(f'run={run}\nproducer={made}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
