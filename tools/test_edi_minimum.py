# SPDX-License-Identifier: BSD-3-Clause
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import edi_minimum
import yaml

OLD, NEW = 'a' * 40, 'b' * 40
WORKFLOWS = Path(__file__).resolve().parents[1] / '.github/workflows'


class Minimum(unittest.TestCase):
    def answer(self, status, sha=NEW, minimum=OLD):
        with mock.patch.object(edi_minimum, 'gh', return_value=status + '\n') as asked:
            return edi_minimum.problem(sha, minimum), asked

    def test_accepts_the_minimum_and_what_contains_it(self):
        for status in ('identical', 'ahead'):
            said, asked = self.answer(status)
            self.assertEqual(said, '')
            self.assertIn(f'repos/enhantica/edi/compare/{OLD}...{NEW}', asked.call_args.args)

    def test_refuses_every_other_relation(self):
        for status in ('behind', 'diverged', '', 'null'):
            self.assertTrue(self.answer(status)[0], status)

    def test_refuses_a_branch_a_short_id_and_an_unrecorded_minimum_without_asking(self):
        for case in ({'sha': 'dev'}, {'sha': NEW[:12]}, {'sha': ''}, {'minimum': '0' * 40}):
            said, asked = self.answer('ahead', **case)
            self.assertTrue(said, case)
            asked.assert_not_called()

    def test_the_command_passes_only_an_accepted_commit(self):
        with tempfile.TemporaryDirectory() as folder:
            gh = Path(folder) / 'gh'
            for status, code in {'ahead': 0, 'identical': 0, 'behind': 1, 'diverged': 1}.items():
                gh.write_text(f'#!/bin/sh\necho {status}\n', encoding='utf-8')
                gh.chmod(0o755)
                env = {**os.environ, 'PATH': f'{folder}{os.pathsep}{os.environ["PATH"]}'}
                run = [sys.executable, edi_minimum.__file__, NEW]
                self.assertEqual(subprocess.run(run, env=env, check=False).returncode, code, status)

    def test_runs_before_anything_of_edi_and_before_any_key(self):
        jobs = {'build.yml': 'pin', 'isodistort.yml': 'live'}
        for name, job in jobs.items():
            steps = yaml.safe_load((WORKFLOWS / name).read_text(encoding='utf-8'))['jobs'][job][
                'steps'
            ]
            at = [i for i, s in enumerate(steps) if 'edi_minimum.py' in s.get('run', '')]
            self.assertEqual(len(at), 1, name)
            before, check = steps[: at[0]], steps[at[0]]
            self.assertNotIn('if', check)
            self.assertNotIn('continue-on-error', check)
            self.assertNotIn('secrets.', str(before))
            self.assertFalse([s for s in before if 'tools/ci/' in s.get('run', '')], name)
            self.assertFalse([s for s in before if s.get('uses', '').startswith('./')], name)

    def test_every_other_job_of_a_build_waits_for_it(self):
        jobs = yaml.safe_load((WORKFLOWS / 'build.yml').read_text(encoding='utf-8'))['jobs']
        self.assertEqual([k for k, j in jobs.items() if k != 'pin' and 'pin' not in j['needs']], [])


if __name__ == '__main__':
    unittest.main()
