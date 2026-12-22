# SPDX-License-Identifier: BSD-3-Clause
"""Publish a crysta commit's archives as the release `build-<commit>`, once and complete.

    python3 recipe/tools/publish.py --sha SHA --archives DIR --qualification FILE --subject LINE

DIR/<platform> holds each platform's archive, its checksum and its record. The files are attached
to a draft, read back from GitHub by digest, and only then published; from then on GitHub lets
nobody change them. A draft names the run that made it, and is removed only once that run ended.
build.json says what was built, from the pin job's line, so a reader needs no log, which expires.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

PLATFORMS = ('linux-64', 'osx-arm64', 'win-64', 'wasm32', 'linux-64-tsan')
SUBJECT = re.compile(
    r'crysta-ci pin sha=(\w+) tree=(\w+) set=(\S+) source=(\d+) producer=(\d+) recipe=(\w+) '
    r'edi=(\w+) run=(\d+)/(\d+)'
)
MADE = re.compile(r'^Made by run (\d+), attempt (\d+)\.$', re.MULTILINE)


def gh(*args: str) -> str:
    done = subprocess.run(['gh', *args], capture_output=True, text=True, check=False)
    if done.returncode:
        raise SystemExit(f'publish: gh {" ".join(args[:3])}: {done.stderr.strip()[:300]}')
    return done.stdout


def digest(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def files(sha: str, archives: Path, qualification: Path) -> dict[str, Path]:
    """The release's files by name, or a refusal: all five platforms, each as its checksum says."""
    found = {'qualification.json': qualification}
    record = json.loads(qualification.read_text(encoding='utf-8'))
    if record.get('commit') != sha:
        raise SystemExit("publish: the qualification is another commit's")
    if (record.get('avx512') or {}).get('covered') is not True:
        raise SystemExit('publish: the qualification does not cover the AVX-512 tests')
    for platform in PLATFORMS:
        name = f'crysta-sdk-{sha}-{platform}.tar.gz'
        three = (name, f'{name}.sha256', f'crysta-sdk-{platform}.json')
        for each in three:
            path = archives / platform / each
            if not path.is_file():
                raise SystemExit(f'publish: {platform} has no {each}')
            found[each] = path
        said = found[f'{name}.sha256'].read_text(encoding='ascii')
        if said != f'{digest(found[name])}  {name}\n':
            raise SystemExit(f'publish: the checksum of {platform} names another archive')
    return found


def built(line: str, sha: str, recipe: str, run: str, attempt: str, out: Path) -> Path:
    """build.json: the pin job's line as data, for this commit, recipe and run, and this attempt."""
    found = SUBJECT.fullmatch(line.strip())
    if not found:
        raise SystemExit('publish: the pin job named no build subject')
    keys = ('crysta', 'tree', 'set', 'source', 'producer', 'recipe', 'edi', 'run', 'pin_attempt')
    record = dict(zip(keys, found.groups(), strict=True))
    said = (record['crysta'], record['set'], record['recipe'], record['run'])
    if said != (sha, 'full', recipe, run):
        raise SystemExit('publish: the pin job built another commit, set, recipe or run')
    for key in ('source', 'producer', 'run', 'pin_attempt'):
        record[key] = int(record[key])
    record['attempt'] = int(attempt)  # the attempt that publishes
    out.write_text(json.dumps(record, sort_keys=True) + '\n', encoding='utf-8')
    return out


def releases(repo: str, tag: str) -> list[dict]:
    """Every release of this tag, drafts too, which GitHub does not find by their tag."""
    pages = gh('api', '--paginate', '--slurp', f'repos/{repo}/releases?per_page=100')
    return [each for page in json.loads(pages) for each in page if each['tag_name'] == tag]


def clear(repo: str, draft: dict, run: str) -> None:
    """Remove a draft whose run has ended, or refuse."""
    made = MADE.search(draft.get('body') or '')
    if not made:
        raise SystemExit(f'publish: draft {draft["id"]} names no run; look at it by hand')
    # An earlier attempt of this run ended before this one began.
    if made.group(1) != run:
        state = json.loads(gh('api', f'repos/{repo}/actions/runs/{made.group(1)}'))['status']
        if state != 'completed':
            raise SystemExit(f'publish: run {made.group(1)} is still publishing this commit')
    gh('api', '-X', 'DELETE', f'repos/{repo}/releases/{draft["id"]}')


def check(release: dict, wanted: dict[str, str]) -> None:
    """Refuse a release whose files, as GitHub recorded them, are not exactly these."""
    held = {each['name']: each.get('digest') for each in release['assets']}
    if held != wanted:
        wrong = sorted(n for n in held.keys() | wanted.keys() if held.get(n) != wanted.get(n))
        raise SystemExit(f'publish: GitHub holds other files than were sent: {", ".join(wrong)}')


def publish(
    repo: str, sha: str, found: dict[str, Path], recipe: str, run: str, attempt: str
) -> str:
    tag = f'build-{sha}'
    for each in releases(repo, tag):
        if not each['draft']:
            return f'{tag} is already published'
        clear(repo, each, run)
    draft = json.loads(
        gh(
            *('api', '-X', 'POST', f'repos/{repo}/releases', '-F', 'draft=true'),
            *('-f', f'tag_name={tag}', '-f', f'target_commitish={recipe}', '-f', f'name={tag}'),
            *(
                '-f',
                f'body=The archives of crysta {sha}.\n\nMade by run {run}, attempt {attempt}.',
            ),
        )
    )
    path = f'repos/{repo}/releases/{draft["id"]}'
    upload = draft['upload_url'].split('{')[0]
    for name, file in found.items():
        kind = 'Content-Type: application/octet-stream'
        gh('api', '-X', 'POST', '-H', kind, f'{upload}?name={name}', '--input', str(file))
    wanted = {name: f'sha256:{digest(file)}' for name, file in found.items()}
    check(json.loads(gh('api', path)), wanted)
    gh('api', '-X', 'PATCH', path, '-F', 'draft=false')
    sealed = json.loads(gh('api', f'repos/{repo}/releases/tags/{tag}'))
    check(sealed, wanted)
    if sealed.get('immutable') is not True:
        raise SystemExit(f'publish: {tag} is published but can still be changed')
    return f'{tag} is published with {len(wanted)} files'


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sha', required=True)
    parser.add_argument('--archives', required=True, type=Path)
    parser.add_argument('--qualification', required=True, type=Path)
    parser.add_argument('--subject', required=True)
    args = parser.parse_args()
    env = os.environ
    names = ('GITHUB_REPOSITORY', 'GITHUB_SHA', 'GITHUB_RUN_ID', 'GITHUB_RUN_ATTEMPT')
    repo, recipe, run, attempt = (env[name] for name in names)
    found = files(args.sha, args.archives, args.qualification)
    found['build.json'] = built(
        args.subject, args.sha, recipe, run, attempt, args.archives / 'build.json'
    )
    print(f'publish: {publish(repo, args.sha, found, recipe, run, attempt)}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
