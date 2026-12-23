# SPDX-License-Identifier: BSD-3-Clause
from __future__ import annotations

import hashlib
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import publish

SHA = 'a' * 40


class GitHub:
    """Answers the calls publish.py makes, and keeps what it was sent."""

    def __init__(self, releases=(), runs=None, immutable=True, spoil=None):
        self.releases, self.runs = list(releases), runs or {}
        self.immutable, self.spoil = immutable, spoil

    def __call__(self, *args):
        method = args[args.index('-X') + 1] if '-X' in args else 'GET'
        path = next(a for a in args[1:] if a.startswith(('repos/', 'https://')))
        given = dict(
            a.split('=', 1) for a in args if '=' in a and not a.startswith(('repos', 'http'))
        )
        if path.startswith('https://'):
            data = Path(args[-1]).read_bytes()
            name = path.split('name=')[1]
            data = b'' if name == self.spoil else data
            said = f'sha256:{hashlib.sha256(data).hexdigest()}'
            self.releases[-1]['assets'].append({'name': name, 'digest': said})
            return ''
        if '/actions/runs/' in path:
            return json.dumps({'status': self.runs[path.rsplit('/', 1)[1]]})
        if method == 'POST':
            made = {'id': 9, 'draft': True, 'assets': [], 'tag_name': given['tag_name']}
            made |= {
                'body': given['body'],
                'upload_url': 'https://up/9{?name}',
                'immutable': False,
            }
            made['target'] = given['target_commitish']
            self.releases.append(made)
            return json.dumps(made)
        if '?per_page' in path:
            return json.dumps([self.releases])
        if '/tags/' in path:
            return json.dumps(next(r for r in self.releases if not r['draft']))
        one = next(r for r in self.releases if str(r['id']) == path.rsplit('/', 1)[1])
        if method == 'DELETE':
            self.releases.remove(one)
        elif method == 'PATCH':
            one |= {'draft': False, 'immutable': self.immutable}
        return json.dumps(one)


def release(run=1, attempt=1, draft=True):
    body = f'x\n\nMade by run {run}, attempt {attempt}.' if run else 'by hand'
    return {'id': 1, 'draft': draft, 'assets': [], 'tag_name': f'build-{SHA}', 'body': body}


class Publish(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        for platform in publish.PLATFORMS:
            at = self.root / platform
            at.mkdir()
            name = f'crysta-sdk-{SHA}-{platform}.tar.gz'
            (at / name).write_text(platform)
            said = hashlib.sha256(platform.encode()).hexdigest()
            (at / f'{name}.sha256').write_text(f'{said}  {name}\n')
            (at / f'crysta-sdk-{platform}.json').write_text('{}')
        self.qualification = self.root / 'qualification.json'
        self.qualification.write_text(json.dumps({'commit': SHA, 'avx512': {'covered': True}}))

    def run_with(self, github):
        found = publish.files(SHA, self.root, self.qualification)
        with mock.patch.object(publish, 'gh', github):
            return publish.publish('o/r', SHA, found, 'recipe', '7', '2')

    def test_publishes_sixteen_files_at_the_recipe_commit(self):
        github = GitHub()
        self.assertIn('16 files', self.run_with(github))
        self.assertEqual([(r['draft'], r['target']) for r in github.releases], [(False, 'recipe')])

    def test_leaves_a_published_release_alone(self):
        github = GitHub([release(draft=False)])
        self.assertIn('already', self.run_with(github))
        self.assertEqual(len(github.releases), 1)

    def test_replaces_the_draft_of_an_ended_run_and_of_its_own_earlier_attempt(self):
        for github in (GitHub([release()], {'1': 'completed'}), GitHub([release(run=7)])):
            self.run_with(github)
            self.assertEqual([r['id'] for r in github.releases], [9])

    def test_refuses_a_running_publisher_and_an_unknown_draft(self):
        for github in (GitHub([release()], {'1': 'in_progress'}), GitHub([release(run=None)])):
            with self.assertRaises(SystemExit):
                self.run_with(github)
            self.assertEqual([r['id'] for r in github.releases], [1])

    def test_a_file_changed_on_the_way_is_never_published(self):
        github = GitHub(spoil='qualification.json')
        with self.assertRaises(SystemExit):
            self.run_with(github)
        self.assertTrue(github.releases[0]['draft'])

    def test_says_when_a_release_can_still_change(self):
        with self.assertRaises(SystemExit):
            self.run_with(GitHub(immutable=False))

    def test_refuses_an_uncovered_avx512_qualification(self):
        for avx in ({'covered': False}, {}, None):
            self.qualification.write_text(json.dumps({'commit': SHA, 'avx512': avx}))
            with self.assertRaisesRegex(SystemExit, 'AVX-512'):
                publish.files(SHA, self.root, self.qualification)

    def test_refuses_incomplete_or_wrong_files(self):
        def missing():
            next((self.root / 'win-64').glob('*.gz')).unlink()

        def altered():
            next((self.root / 'wasm32').glob('*.gz')).write_text('other')

        def another():
            self.qualification.write_text(json.dumps({'commit': 'b' * 40}))

        def uncovered():
            self.qualification.write_text(
                json.dumps({'commit': SHA, 'avx512': {'covered': False}})
            )

        for change in (uncovered, another, altered, missing):
            change()
            with self.assertRaises(SystemExit):
                publish.files(SHA, self.root, self.qualification)
            self.qualification.write_text(json.dumps({'commit': SHA, 'avx512': {'covered': True}}))


class Built(unittest.TestCase):
    """build.json carries what the pin job logged, so a reader needs no log."""

    def line(self, **change):
        flow = (Path(__file__).resolve().parents[1] / '.github/workflows/build.yml').read_text()
        parts = re.findall(r'line="(?:\$line )?([^"]*)"', flow)  # the pin job's two assignments
        env = {
            'SHA': SHA,
            'tree': 'e' * 40,
            'SET': 'full',
            'source': '5',
            'GITHUB_REPOSITORY_ID': '6',
        }
        env |= {'GITHUB_SHA': 'recipe', 'EDI_SHA': 'd' * 40, 'GITHUB_RUN_ID': '7'}
        env |= {'GITHUB_RUN_ATTEMPT': '1'} | change
        return re.sub(r'\$(\w+)', lambda m: env[m[1]], ' '.join(parts))

    def test_records_the_pin_jobs_line_and_the_publishing_attempt(self):
        with tempfile.TemporaryDirectory() as folder:
            out = publish.built(self.line(), SHA, 'recipe', '7', '2', Path(folder) / 'build.json')
            record = json.loads(out.read_text())
        self.assertEqual(
            record,
            {'crysta': SHA, 'tree': 'e' * 40, 'set': 'full', 'source': 5, 'producer': 6}
            | {'recipe': 'recipe', 'edi': 'd' * 40, 'run': 7, 'pin_attempt': 1, 'attempt': 2},
        )

    def test_refuses_another_commit_set_recipe_or_run(self):
        for change in (
            {'SHA': 'b' * 40},
            {'SET': 'linux'},
            {'GITHUB_SHA': 'x'},
            {'GITHUB_RUN_ID': '8'},
        ):
            with tempfile.TemporaryDirectory() as folder, self.assertRaises(SystemExit):
                publish.built(
                    self.line(**change), SHA, 'recipe', '7', '1', Path(folder) / 'b.json'
                )
        with tempfile.TemporaryDirectory() as folder, self.assertRaises(SystemExit):
            publish.built('', SHA, 'recipe', '7', '1', Path(folder) / 'b.json')


if __name__ == '__main__':
    unittest.main()
