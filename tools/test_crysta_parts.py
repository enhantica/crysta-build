# SPDX-License-Identifier: BSD-3-Clause
"""Where the parts' plan is read, and that a failed gh call is tried again."""

import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))
import crysta_parts

DELAYS = list(crysta_parts.RETRY_DELAYS)


class Parts(unittest.TestCase):
    def ask(self, call, *answers):
        done = [subprocess.CompletedProcess(['gh'], *answer) for answer in answers]
        with (
            mock.patch.object(crysta_parts.subprocess, 'run', side_effect=done) as run,
            mock.patch.object(crysta_parts.time, 'sleep') as slept,
            mock.patch('builtins.print'),
        ):
            try:
                said = call()
            except subprocess.CalledProcessError:
                said = 'failed'
        return said, run.call_count, [each.args[0] for each in slept.call_args_list]

    def test_the_plan_is_the_one_of_the_edi_checkout_around_the_recipe(self):
        edi = Path(__file__).resolve().parents[2]
        self.assertEqual(crysta_parts.SHARDS, edi / 'tools/ci/ci-shards.json')

    def test_a_failed_list_call_is_tried_again(self):
        said = self.ask(
            lambda: crysta_parts.api('repos/o/r/actions/runs/7/jobs', 'jobs'),
            (1, '', 'HTTP 503'),
            (0, '{"id": 1}\n{"id": 2}\n', ''),
        )
        self.assertEqual(said, ([{'id': 1}, {'id': 2}], 2, DELAYS[:1]))

    def test_the_last_failure_stops(self):
        said = self.ask(lambda: crysta_parts.gh('api', 'x'), *[(1, '', 'HTTP 503')] * 4)
        self.assertEqual(said, ('failed', 4, DELAYS))

    def test_a_download_keeps_its_bytes(self):
        said = self.ask(lambda: crysta_parts.gh('api', 'x', text=False), (0, b'PK\x03', b''))
        self.assertEqual(said, (b'PK\x03', 1, []))


if __name__ == '__main__':
    unittest.main()
