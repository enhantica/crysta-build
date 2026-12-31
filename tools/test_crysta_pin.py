# SPDX-License-Identifier: BSD-3-Clause
"""What `state` answers. edi's tools are not here when the recipe is checked, so they are stood in for."""

import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))


def stand_in(name: str, **values: object) -> types.ModuleType:
    module = types.ModuleType(name)
    vars(module).update(values)
    return module


NOTHING = mock.Mock()
EDI = {
    'crysta_sdk': stand_in('crysta_sdk', COMPILED=('wasm32',), NATIVE=('linux-64',)),
    'crysta_recipe': stand_in('crysta_recipe', gh=NOTHING, recipe=lambda: 'made'),
    'crysta_sdk_reuse': stand_in(
        'crysta_sdk_reuse', index_name=lambda *a: '-'.join(a), newest=NOTHING, trusted=NOTHING
    ),
}
with mock.patch.dict(sys.modules, EDI):
    import crysta_pin

SHA = 'a' * 40
SEALED = [{'draft': False, 'immutable': True}]


class State(unittest.TestCase):
    def ask(self, asked, *, out=((),), done=None, other=(None,), stored=True):
        """`out` and `other` are what GitHub says at each look."""
        with (
            mock.patch.dict(os.environ, {'GITHUB_RUN_ID': '7'}),
            mock.patch.object(crysta_pin, 'releases', side_effect=[list(o) for o in out]),
            mock.patch.object(crysta_pin, 'testing', side_effect=list(other)),
            mock.patch.object(crysta_pin, 'of', return_value=done),
            mock.patch.object(crysta_pin, 'artifacts', return_value=[]),
            mock.patch.object(crysta_pin, 'trusted', return_value=(stored, None)),
            mock.patch.object(crysta_pin.time, 'sleep') as slept,
        ):
            return crysta_pin.state('o/r', SHA, asked), slept.call_count

    def test_a_new_commit_is_built(self):
        for asked in ('linux', 'full'):
            self.assertEqual(self.ask(asked), ('true', 0))

    def test_a_published_commit_is_not_built_again(self):
        for asked in ('linux', 'full'):
            self.assertEqual(self.ask(asked, out=(SEALED,)), ('false', 0))

    def test_a_draft_is_not_a_release(self):
        self.assertEqual(self.ask('full', out=([{'draft': True}],)), ('true', 0))

    def test_a_release_that_can_change_is_refused(self):
        with self.assertRaisesRegex(SystemExit, 'can still be changed'):
            self.ask('full', out=([{'draft': False, 'immutable': False}],))

    def test_full_ends_when_another_full_is_at_work(self):
        self.assertEqual(self.ask('full', other=(5,)), ('false', 0))

    def test_linux_waits_for_the_run_at_work(self):
        self.assertEqual(self.ask('linux', other=(5, None)), ('true', 1))

    def test_linux_takes_a_passed_run(self):
        self.assertEqual(self.ask('linux', done=(5, 1)), ('false', 0))

    def test_a_passed_run_without_its_archives_is_built_again(self):
        self.assertEqual(self.ask('full', done=(5, 1), stored=False), ('true', 0))

    def test_full_refuses_a_passed_run_that_published_nothing(self):
        with self.assertRaisesRegex(SystemExit, 'run 5 passed but published nothing'):
            self.ask('full', out=((), ()), done=(5, 1))

    def test_full_sees_a_release_that_came_out_meanwhile(self):
        self.assertEqual(self.ask('full', out=((), SEALED), done=(5, 1)), ('false', 0))


class Machine(unittest.TestCase):
    def ask(self, *later, flags='avx512f', kept=True):
        """The first of the six jobs stored a record and failed; `later` is its next execution."""
        name = f'crysta-avx512-{SHA}'
        first = {
            'name': 'crysta / avx512 · Linux · 1/6',
            'id': 1,
            'run_attempt': 1,
            'status': 'completed',
            'conclusion': 'failure',
        }
        record = {'id': 9, 'name': name, 'workflow_run': {'id': 7}}
        with (
            tempfile.TemporaryDirectory() as folder,
            mock.patch.dict(os.environ, {'GITHUB_RUN_ID': '7'}),
            mock.patch.object(crysta_pin, 'artifacts', return_value=[record] if kept else []),
            mock.patch.object(
                crysta_pin, 'api', return_value=[first, *(first | j for j in later)]
            ),
            mock.patch.object(
                crysta_pin,
                'uploads',
                side_effect=lambda _, job: {9: name} if job['id'] == 1 else {},
            ),
        ):
            cpuinfo = Path(folder) / 'cpuinfo'
            cpuinfo.write_text(f'flags : {flags}\n', encoding='utf-8')
            return crysta_pin.machine('o/r', SHA, cpuinfo)

    def test_the_first_machine_that_has_it_runs_the_tests(self):
        self.assertTrue(self.ask(kept=False))
        self.assertFalse(self.ask(kept=False, flags='avx2'))

    def test_an_earlier_jobs_result_stands_even_when_red(self):
        self.assertFalse(self.ask())

    def test_a_failed_job_run_again_tests_again(self):
        again = {'id': 2, 'run_attempt': 2, 'status': 'in_progress', 'conclusion': None}
        self.assertTrue(self.ask(again))


if __name__ == '__main__':
    unittest.main()
