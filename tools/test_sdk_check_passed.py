# SPDX-License-Identifier: BSD-3-Clause
from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest import mock

import sdk_check_passed as check
import yaml

ROOT = Path(__file__).resolve().parents[1]


def job(name=check.JOB, conclusion='success', step=check.STEP, said='success'):
    steps = [{'name': 'Set up job', 'conclusion': 'success'}, {'name': step, 'conclusion': said}]
    return {'name': name, 'conclusion': conclusion, 'steps': steps}


class Passed(unittest.TestCase):
    def answer(self, *jobs, run='17'):
        text = '\n'.join(json.dumps(each) for each in jobs)
        with mock.patch.object(check, 'gh', return_value=text) as asked:
            return check.problem(run), asked

    def test_accepts_a_run_whose_macos_job_passed_the_check_in_any_attempt(self):
        said, asked = self.answer(job(conclusion='failure', said='failure'), job())
        self.assertEqual(said, '')
        self.assertIn('/actions/runs/17/jobs?filter=all', asked.call_args.args[2])

    def test_refuses_a_run_without_that_proof(self):
        for wrong in (
            job(step='Another check'),
            job(said='skipped'),
            job(said='failure'),
            job(conclusion='failure'),
            job(name='crysta-sdk / crysta SDK · linux-64'),
        ):
            self.assertTrue(self.answer(wrong)[0], wrong)
        self.assertTrue(self.answer()[0])

    def test_refuses_what_is_no_run_id_without_asking(self):
        for run in ('', '0', '17/jobs', 'main'):
            said, asked = self.answer(job(), run=run)
            self.assertTrue(said, run)
            asked.assert_not_called()


class Workflow(unittest.TestCase):
    def test_every_macos_build_runs_the_check_and_the_list_requires_it(self):
        text = (ROOT / '.github/workflows/archives.yml').read_text(encoding='utf-8')
        steps = yaml.safe_load(text)['jobs']['build']['steps']
        names = [step.get('name') for step in steps]
        at = names.index(check.STEP)
        step = steps[at]
        self.assertEqual(step['if'], "matrix.platform == 'osx-arm64'")
        self.assertNotIn('continue-on-error', step)
        self.assertLess(names.index('Build, test and pack the SDK'), at)
        self.assertLess(at, names.index('Index the SDK by its commit and recipe'))
        listed = json.loads((ROOT / 'required-steps.json').read_text(encoding='utf-8'))
        wanted = listed['workflows']['build.yml']['crysta-sdk / crysta SDK']['steps']
        self.assertEqual(wanted[check.STEP], {'if': [step['if']]})


if __name__ == '__main__':
    unittest.main()
