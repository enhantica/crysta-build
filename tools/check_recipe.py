# SPDX-License-Identifier: BSD-3-Clause
"""Check a change of the recipe before it reaches main.

    python3 tools/check_recipe.py --base origin/main [--change COMMIT]

The change is read from git as data, so judging it runs nothing of it.

Every commit must descend from this repository's first commit, so no other history can be merged
in, and may only hold the recipe's own files. The workflows must keep the app's key where it
belongs: it goes to one fixed commit of the action that turns it into a token for one repository
and one right, in a job open to main alone; the publishing job never fetches crysta's source, and a
job that holds the source saves no cache. Only judge.yml, in its one form, may start on
pull_request_target, which gives a pull request's run main's rights.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys

import yaml

RECIPE = re.compile(
    r'README\.md|LICENSE|\.gitignore|required-steps\.json'
    r'|\.github/workflows/[\w-]+\.yml|tools/[\w-]+\.(py|sh|toml)'
)
TOKENS = 'actions/create-github-app-token@'
# The one commit of that action that may receive the key: v2.2.2. A tag can be moved.
TOKEN = TOKENS + 'fee1f7d63c2ff003460e3d139729b119787bc349'
SOURCE = './.github/actions/crysta-source'
STORE = './.github/actions/store'
# The app's key, its environment, and the one job that may ask for a token that writes.
KEY = 'CRYSTA_SOURCE_KEY'
ENVIRONMENT = 'crysta-source'
PUBLISH = 'build.yml/publish'
# Not a key: GitHub's own token.
OTHER = {'GITHUB_TOKEN'}
SECRET = re.compile(r'\bsecrets\b(?:\s*\.\s*(\w+))?')
SAVES = re.compile(r'actions/cache(/save)?@')
# The workflow that judges a change by main's own copy of this file. To change its form, first let
# this check accept both forms, then change the workflow.
JUDGE = 'judge.yml'
JUDGE_FORM = {
    'name': 'Judge',
    'on': {'pull_request_target': {'branches': ['main']}},
    'permissions': {'contents': 'read'},
    'jobs': {
        'judge': {
            'name': 'judged by main',
            'runs-on': 'ubuntu-24.04',
            'timeout-minutes': 10,
            'steps': [
                {
                    'uses': 'actions/checkout@fbc6f3992d24b796d5a048ff273f7fcc4a7b6c09',
                    'with': {'ref': 'main', 'fetch-depth': 0},
                },
                {
                    'name': "The change, by main's own check",
                    'env': {'CHANGE': '${{ github.event.pull_request.head.sha }}'},
                    'run': 'git fetch --quiet --no-tags origin "$CHANGE"\n'
                    'python3 -I tools/check_recipe.py --base HEAD --change "$CHANGE"\n',
                },
            ],
        }
    },
}


def git(*args: str) -> str:
    return subprocess.run(['git', *args], check=True, capture_output=True, text=True).stdout


def history_problems(base: str, change: str = 'HEAD') -> list[str]:
    first = git('rev-list', '--max-parents=0', base).split()
    found = [
        f'{commit[:12]} starts another history'
        for commit in git('rev-list', '--max-parents=0', change).split()
        if commit not in first
    ]
    for commit in git('rev-list', change, f'^{base}').split():
        names = git('ls-tree', '-r', '-z', '--name-only', commit)
        found += [
            f'{commit[:12]} holds {name!r}, which is not a recipe file'
            for name in names.split('\0')
            if name and not RECIPE.fullmatch(name)
        ]
    return found


def strings(node: object, path: tuple = ()):
    if isinstance(node, dict):
        for key, value in node.items():
            yield from strings(value, (*path, key))
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from strings(value, (*path, index))
    elif isinstance(node, str):
        yield path, node


def key_problems(where: str, job: dict) -> list[str]:
    found, environment = [], job.get('environment')
    steps = job.get('steps') or []
    for path, text in strings(job):
        for match in SECRET.finditer(text) if '${{' in text else ():
            name = match.group(1)
            if name in OTHER:
                continue
            step = steps[path[1]] if path[0] == 'steps' else {}
            uses = str(step.get('uses', ''))
            if name != KEY:
                found.append(f'{where}: reads a secret this repository does not name')
            elif path[2:] != ('with', 'private-key') or not (
                uses == TOKEN or (uses == SOURCE and where != PUBLISH)
            ):
                found.append(
                    f'{where}: {name} goes to something other than the pinned token action'
                )
            elif environment != ENVIRONMENT:
                found.append(f'{where}: {name} is read outside the environment {ENVIRONMENT}')
    return found


def token_problems(where: str, job: dict) -> list[str]:
    found = []
    for step in job.get('steps') or []:
        if not str(step.get('uses', '')).startswith(TOKENS):
            continue
        given = step.get('with') or {}
        rights = {key: value for key, value in given.items() if key.startswith('permission-')}
        if where == PUBLISH:
            asked, right = '${{ github.event.repository.name }}', {'permission-contents': 'write'}
        else:
            asked, right = '${{ env.CRYSTA_SOURCE }}', {'permission-contents': 'read'}
        if given.get('repositories') != asked or rights != right:
            found.append(f'{where}: a token must ask for one repository and one right')
    return found


def judge_problems(name: str, workflow: dict) -> list[str]:
    # YAML reads the key `on` as true.
    form = {'on' if key is True else key: value for key, value in workflow.items()}
    if name == JUDGE:
        return [] if form == JUDGE_FORM else [f'{name}: differs from its one allowed form']
    if 'pull_request_target' in str(form.get('on')):
        return [f'{name}: only {JUDGE} may start on pull_request_target']
    return []


def workflow_problems(name: str, workflow: dict) -> list[str]:
    found = judge_problems(name, workflow)
    for key, job in (workflow.get('jobs') or {}).items():
        where = f'{name}/{key}'
        found += key_problems(where, job) + token_problems(where, job)
        # A called workflow of this repository gets its environments' keys only when passed on.
        if job.get('secrets') == 'inherit' and not str(job.get('uses', '')).startswith(
            './.github/workflows/'
        ):
            found.append(f'{where}: hands the keys to another repository')
        uses = [str(step.get('uses', '')) for step in job.get('steps') or []]
        keeps = [step for step in job.get('steps') or [] if (step.get('with') or {}).get('key')]
        if SOURCE in uses and (
            any(SAVES.match(use) for use in uses) or any(s.get('uses') == STORE for s in keeps)
        ):
            found.append(f"{where}: a job with crysta's source saves a cache")
        if name == 'lint.yml' and job.get('environment'):
            found.append(f'{where}: lint names an environment')
    for path, text in strings({k: v for k, v in workflow.items() if k != 'jobs'}):
        if '${{' in text and SECRET.search(text):
            found.append(f'{name}: {".".join(map(str, path))} reads a secret')
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', required=True)
    parser.add_argument('--change', default='HEAD')
    given = parser.parse_args()
    found = history_problems(given.base, given.change)
    names = git('ls-tree', '--name-only', given.change, '.github/workflows/').split()
    if f'.github/workflows/{JUDGE}' not in names:
        found.append(f'{JUDGE} is missing')
    for path in names:
        workflow = yaml.safe_load(git('show', f'{given.change}:{path}'))
        found += workflow_problems(path.rsplit('/', 1)[1], workflow)
    print('\n'.join(found) or 'the recipe is in order')
    return bool(found)


if __name__ == '__main__':
    sys.exit(main())
