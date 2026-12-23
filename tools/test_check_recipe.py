# SPDX-License-Identifier: BSD-3-Clause
from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import check_recipe
import yaml

# Written out, not taken from the check, so a change of its pin shows here.
TOKEN = 'actions/create-github-app-token@fee1f7d63c2ff003460e3d139729b119787bc349'
TAG = 'actions/create-github-app-token@v2'
READ = {
    'uses': TOKEN,
    'with': {
        'private-key': '${{ secrets.CRYSTA_SOURCE_KEY }}',
        'repositories': '${{ env.CRYSTA_SOURCE }}',
        'permission-contents': 'read',
    },
}
FETCH = {
    'uses': './.github/actions/crysta-source',
    'with': {'private-key': '${{ secrets.CRYSTA_SOURCE_KEY }}'},
}
PUBLISH = {
    'uses': TOKEN,
    'with': {
        'private-key': '${{ secrets.CRYSTA_SOURCE_KEY }}',
        'repositories': '${{ github.event.repository.name }}',
        'permission-contents': 'write',
    },
}


def found(*steps, environment='crysta-source', name='build.yml', of='one', **job):
    job = {'environment': environment, 'steps': list(steps), **job}
    return check_recipe.workflow_problems(name, {'jobs': {of: job}})


def token(**changes):
    return {**READ, 'with': {**READ['with'], **changes}}


class Keys(unittest.TestCase):
    def test_accepts_the_two_ways_to_a_source_token(self):
        self.assertEqual(found(READ, FETCH), [])

    def test_accepts_the_publishing_token(self):
        self.assertEqual(found(PUBLISH, of='publish'), [])

    def test_refuses(self):
        key = '${{ secrets.CRYSTA_SOURCE_KEY }}'
        cases = {
            'a build step with the key': found({'run': 'make', 'env': {'KEY': key}}),
            'a job-wide key': found(env={'KEY': key}),
            'a tag of the token action': found({**READ, 'uses': TAG}),
            'another commit of the token action': found({**READ, 'uses': TAG[:-2] + '0' * 40}),
            'the pinned commit of another action': found(
                {**READ, 'uses': TOKEN.replace('actions/', 'someone/')}
            ),
            'a short commit of the token action': found({**READ, 'uses': TOKEN[:-33]}),
            'another environment': found(READ, environment='release'),
            'no environment': found(READ, environment=None),
            'the source in the publishing job': found(PUBLISH, FETCH, of='publish'),
            'a source token in the publishing job': found(PUBLISH, READ, of='publish'),
            'a publishing token for the source': found(
                token(**{'permission-contents': 'write'}), of='publish'
            ),
            'a publishing token in another job': found(PUBLISH),
            'a publishing job of another workflow': found(PUBLISH, of='publish', name='tests.yml'),
            'a publishing job in another environment': found(
                PUBLISH, of='publish', environment='release'
            ),
            'a write right': found(token(**{'permission-contents': 'write'})),
            'a second right': found(token(**{'permission-issues': 'read'})),
            'a second repository': found(token(repositories='${{ env.CRYSTA_SOURCE }},edi')),
            'every repository': found({**READ, 'with': {'private-key': key}}),
            'an unknown secret': found({'run': 'x', 'env': {'A': '${{ secrets.OTHER }}'}}),
            'all secrets': found({'run': 'x', 'env': {'A': '${{ toJSON(secrets) }}'}}),
            'a secret by index': found({'run': 'x', 'env': {'A': "${{ secrets['OTHER'] }}"}}),
            'a cache beside the source': found(FETCH, {'uses': 'actions/cache/save@v4'}),
            'a cache that saves by itself': found(FETCH, {'uses': 'actions/cache@v4'}),
            'a cache the store action saves': found(
                FETCH, {'uses': './.github/actions/store', 'with': {'key': 'a', 'path': 'b'}}
            ),
            'lint with an environment': found(name='lint.yml'),
            'the keys handed on': found(
                uses='someone/else/.github/workflows/a.yml@v1', secrets='inherit'
            ),
        }
        self.assertEqual([name for name, problems in cases.items() if not problems], [])

    def test_restoring_a_cache_beside_the_source_is_allowed(self):
        self.assertEqual(found(FETCH, {'uses': 'actions/cache/restore@v4'}), [])


class Judge(unittest.TestCase):
    def setUp(self):
        folder = Path(__file__).resolve().parents[1] / '.github/workflows'
        self.judge = yaml.safe_load((folder / 'judge.yml').read_text(encoding='utf-8'))

    def refused(self, name, **changes):
        return check_recipe.workflow_problems(name, {**self.judge, **changes})

    def test_accepts_the_workflow_as_it_is(self):
        self.assertEqual(check_recipe.workflow_problems('judge.yml', self.judge), [])

    def test_refuses_the_same_workflow_under_another_name(self):
        self.assertTrue(self.refused('other.yml'))

    def test_refuses_the_trigger_in_every_spelling_elsewhere(self):
        for on in (
            'pull_request_target',
            ['push', 'pull_request_target'],
            {'pull_request_target': None},
        ):
            self.assertTrue(check_recipe.workflow_problems('build.yml', {True: on, 'jobs': {}}), on)

    def test_refuses_another_form(self):
        job = self.judge['jobs']['judge']
        checkout, check = job['steps']
        read = {**checkout, 'with': {'ref': '${{ github.event.pull_request.head.sha }}'}}
        jobs = {
            'an environment': {**job, 'environment': 'crysta-source'},
            'the change checked out': {**job, 'steps': [read, check]},
            'a step more': {**job, 'steps': [checkout, check, {'run': 'make'}]},
            'no check': {**job, 'steps': [checkout]},
            'a check that may fail': {**job, 'continue-on-error': True},
        }
        for name, changed in jobs.items():
            self.assertTrue(self.refused('judge.yml', jobs={'judge': changed}), name)
        self.assertTrue(self.refused('judge.yml', permissions={'contents': 'write'}))
        self.assertTrue(self.refused('judge.yml', **{'env': {'A': 'b'}}))
        self.assertTrue(check_recipe.workflow_problems('judge.yml', {**self.judge, True: 'push'}))


class History(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(folder.name)
        self.git('init', '-q', '-b', 'main')
        self.commit('README.md')
        self.git('checkout', '-q', '-b', 'recipe/one')

    def git(self, *args):
        name = (
            '-c',
            'user.name=a',
            '-c',
            'user.email=a@example.org',
            '-c',
            'commit.gpgsign=false',
        )
        subprocess.run(['git', *name, *args], check=True, capture_output=True)

    def commit(self, name):
        Path(name).parent.mkdir(parents=True, exist_ok=True)
        Path(name).write_text(name, encoding='utf-8')
        self.git('add', '-A')
        self.git('commit', '-q', '-m', name)

    def test_accepts_a_recipe_change(self):
        self.commit('tools/publish.py')
        self.assertEqual(check_recipe.history_problems('main'), [])

    def test_reads_the_change_and_not_the_checkout(self):
        self.commit('src/engine.cpp')
        self.git('checkout', '-q', 'main')
        self.assertEqual(check_recipe.history_problems('HEAD'), [])
        self.assertEqual(len(check_recipe.history_problems('HEAD', 'recipe/one')), 1)

    def test_refuses_a_file_outside_the_recipe_even_when_a_later_commit_removes_it(self):
        self.commit('src/engine.cpp')
        self.git('rm', '-q', 'src/engine.cpp')
        self.git('commit', '-q', '-m', 'gone')
        self.assertEqual(len(check_recipe.history_problems('main')), 1)

    def test_refuses_a_name_with_unusual_characters(self):
        self.commit('src/é\nx.py')
        self.assertEqual(len(check_recipe.history_problems('main')), 1)

    def test_refuses_another_history_alone_or_merged(self):
        self.git('checkout', '-q', '--orphan', 'other')
        self.commit('LICENSE')
        self.assertEqual(len(check_recipe.history_problems('main')), 1)
        self.git('checkout', '-q', 'recipe/one')
        self.git('merge', '-q', '--allow-unrelated-histories', '-m', 'both', 'other')
        self.assertEqual(len(check_recipe.history_problems('main')), 1)


if __name__ == '__main__':
    unittest.main()
