# SPDX-License-Identifier: BSD-3-Clause
"""The names are written out here, as GitHub shows them, not taken from the code under test."""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest import mock

import sdk_check_passed
import yaml

ROOT = Path(__file__).resolve().parents[1]
MACOS = 'crysta-sdk / crysta SDK · osx-arm64'
LINUX = 'crysta-sdk / crysta SDK · linux-64'
CHECK = 'Check the SDK build read the files left to it'
RECORD = {'run': 17, 'attempt': 2, 'job': 'crysta-sdk / crysta SDK · osx-arm64'}


def job(name=MACOS, conclusion='success', step=CHECK, said='success', run=17, attempt=2):
    steps = [{'name': 'Set up job', 'conclusion': 'success'}, {'name': step, 'conclusion': said}]
    return {
        'name': name,
        'run_id': run,
        'run_attempt': attempt,
        'conclusion': conclusion,
        'steps': steps,
    }


class Passed(unittest.TestCase):
    def answer(self, *jobs, record=RECORD):
        text = '\n'.join(json.dumps(each) for each in jobs)
        with mock.patch.object(sdk_check_passed, 'gh', return_value=text) as asked:
            return sdk_check_passed.problem(record), asked

    def test_accepts_the_attempt_that_built_the_archive_and_passed_the_check(self):
        said, asked = self.answer(job(name=LINUX, step='Another check'), job())
        self.assertEqual(said, '')
        self.assertIn('/actions/runs/17/attempts/2/jobs?', asked.call_args.args[2])

    def test_another_attempt_or_run_never_counts(self):
        for wrong in (job(attempt=1), job(attempt=3), job(run=16)):
            self.assertTrue(self.answer(wrong)[0], wrong)
        # The first attempt passed the check; the second, which built this archive, did not.
        self.assertTrue(self.answer(job(attempt=1), job(said='skipped'))[0])

    def test_refuses_a_job_without_that_proof(self):
        for wrong in (
            job(step='Another check'),
            job(said='skipped'),
            job(said='failure'),
            job(conclusion='failure'),
            job(name=LINUX),
        ):
            self.assertTrue(self.answer(wrong)[0], wrong)
        self.assertTrue(self.answer()[0])
        self.assertTrue(self.answer(job(), job())[0])

    def test_refuses_a_record_that_names_no_producer_without_asking(self):
        for record in (
            [],
            {},
            {**RECORD, 'run': '17'},
            {**RECORD, 'attempt': 0},
            {**RECORD, 'attempt': True},
            {**RECORD, 'job': LINUX},
        ):
            said, asked = self.answer(job(), record=record)
            self.assertTrue(said, record)
            asked.assert_not_called()


class Workflow(unittest.TestCase):
    def test_every_macos_build_runs_the_check_before_it_hands_the_archive_on(self):
        text = (ROOT / '.github/workflows/archives.yml').read_text(encoding='utf-8')
        steps = yaml.safe_load(text)['jobs']['build']['steps']
        names = [step.get('name') for step in steps]
        at = names.index(CHECK)
        self.assertEqual(steps[at]['if'], "matrix.platform == 'osx-arm64'")
        self.assertNotIn('continue-on-error', steps[at])
        self.assertIn('crysta-sdk-archives/crysta-sdk-osx-arm64.json', steps[at]['run'])
        self.assertLess(names.index('Build, test and pack the SDK'), at)
        self.assertLess(at, names.index('Index the SDK by its commit and recipe'))

    def test_the_list_requires_the_check_of_the_macos_job_itself(self):
        listed = json.loads((ROOT / 'required-steps.json').read_text(encoding='utf-8'))
        jobs = listed['workflows']['build.yml']
        self.assertIn(MACOS, listed['routes']['full']['jobs'])
        self.assertEqual(jobs[MACOS]['steps'][CHECK], {'if': ["matrix.platform == 'osx-arm64'"]})
        # What every SDK job must do holds for the macOS one too.
        every = jobs['crysta-sdk / crysta SDK']['steps']
        self.assertNotIn(CHECK, every)
        self.assertEqual({k: v for k, v in jobs[MACOS]['steps'].items() if k != CHECK}, every)


if __name__ == '__main__':
    unittest.main()
