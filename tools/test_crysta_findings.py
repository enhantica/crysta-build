# SPDX-License-Identifier: BSD-3-Clause
"""The lines of a build's output that name a finding, for each compiler."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import crysta_findings


class Build(unittest.TestCase):
    def test_each_compilers_error_names_its_file_line_and_flag(self):
        said = {
            'src/a.cpp:12:5: error: no match [-Werror=shadow]': 'src/a.cpp:12 error -Werror=shadow',
            'src/a.cpp(12): error C2065: undeclared': 'src/a.cpp:12 error C2065',
            'src/a.cpp(12,5): warning C4244: conversion': 'src/a.cpp:12 warning C4244',
            'src/a.cpp(1): fatal error C1083: no file': 'src/a.cpp:1 fatal error C1083',
        }
        for line, wanted in said.items():
            with self.subTest(line), tempfile.TemporaryDirectory() as folder:
                log = Path(folder) / 'build.log'
                log.write_text(line + '\n', encoding='utf-8')
                self.assertEqual(crysta_findings.output('build', log, None, 'x'), [wanted])


if __name__ == '__main__':
    unittest.main()
