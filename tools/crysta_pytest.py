# SPDX-License-Identifier: BSD-3-Clause
"""A pytest plugin for crysta's tests in edi's CI: a part of the files, a record without messages.

    PYTHONPATH=<edi>/tools/ci PYTEST_ADDOPTS='-p crysta_pytest' ...

CRYSTA_PYTEST_GROUP=nightly keeps the files of that group of crysta's tests/test-groups.json (its
whole tiers, paths and slow paths) and !nightly the rest.
CRYSTA_PYTEST_PART=k/n then keeps every n-th test file of the sorted collection, starting at the
k-th, so the parts share no file and together hold all of it. CRYSTA_PYTEST_SHARD=k/n instead
splits by test, balanced by the seconds in crysta's committed tests/per-pr-runtimes.tsv: the
longest tests first, each to the shard with the least time so far, a test the table lacks counted
as its mean, so the shards take about equal time. CRYSTA_PYTEST_MARK=avx512 instead keeps every
test with that mark, whatever its group. CRYSTA_PYTEST_RECORD names a
file that gets one JSON line per test phase: node id, line, phase, outcome and seconds. Its
first line counts the tests collected and kept, and lists those marked `avx512`; a test skipped
because the machine has no AVX-512 says so (ADR-0147). It never holds a test's message or
traceback, which can quote crysta's source (ADR-0083), only the class of a failure's exception.
After the summary, a completed run records the pytest status if coverage has been saved. The
wrapper can use that receipt if finalization segfaults.
"""

from __future__ import annotations

import json
import os
import pathlib
import re
import sys
from collections.abc import Generator
from typing import Any

import known_reds
import pytest

AVX512 = 'avx512'  # the mark of crysta's tests that need it
AVX512_REASON = re.compile(r'avx-?512', re.IGNORECASE)
PART = re.compile(r'^([1-9][0-9]*)/([1-9][0-9]*)$')
HERE = pathlib.Path(__file__).resolve().parent
KNOWN_REDS = HERE / 'crysta-known-reds.toml'
# This folder and edi's shared tools: neither may be on the path of the tests crysta starts itself.
OURS = {HERE, pathlib.Path(known_reds.__file__).resolve().parent}
COMPLETED = pytest.StashKey[bool]()
ACTIVE_COVERAGE = pytest.StashKey[Any]()
SAVED_EXIT = pytest.StashKey[tuple[int, bool]]()


def _elsewhere(entry: str) -> bool:
    return bool(entry) and pathlib.Path(entry).resolve() not in OURS


# pytest has read its options when it loads this plugin. crysta's tests start pytest themselves,
# and such a run must not inherit this one's options, part or record, nor find edi's scripts first.
ASKED = {
    name: os.environ.pop(name, '')
    for name in (
        'CRYSTA_PYTEST_GROUP',
        'CRYSTA_PYTEST_MARK',
        'CRYSTA_PYTEST_PART',
        'CRYSTA_PYTEST_SHARD',
        'CRYSTA_PYTEST_RECORD',
    )
}
os.environ.pop('PYTEST_ADDOPTS', None)
if kept := os.pathsep.join(filter(_elsewhere, os.environ.pop('PYTHONPATH', '').split(os.pathsep))):
    os.environ['PYTHONPATH'] = kept
sys.path[:] = [entry for entry in sys.path if not entry or _elsewhere(entry)]
# crysta's tools take the repository they work on from GitHub's variable, which names edi here.
# The source's name is the organization variable CRYSTA_SOURCE, so a rename changes no file. The
# job's crysta-source step has already checked that GitHub answers for the private source by it.
if not os.environ.get('CRYSTA_SOURCE') or not os.environ.get('GITHUB_REPOSITORY_OWNER'):
    raise SystemExit(
        'crysta_pytest: CRYSTA_SOURCE and GITHUB_REPOSITORY_OWNER must name the source repository'
    )
os.environ['GITHUB_REPOSITORY'] = (
    f'{os.environ["GITHUB_REPOSITORY_OWNER"]}/{os.environ["CRYSTA_SOURCE"]}'
)
EDI_LINUX_TESTS = (os.environ.get('RUNNER_OS'), os.environ.get('GITHUB_WORKFLOW')) == (
    'Linux',
    'Build crysta',
)


def pytest_configure(config) -> None:
    """Capture the coverage session and enable the registry on every recorded crysta test route."""
    if not EDI_LINUX_TESTS:
        return
    if (
        ASKED['CRYSTA_PYTEST_RECORD']
        and ASKED['CRYSTA_PYTEST_GROUP'] in {'nightly', '!nightly'}
        and os.environ.get('COVERAGE_RUN') == 'true'
    ):
        from coverage import Coverage  # noqa: PLC0415 - only the coverage task needs it

        if active := Coverage.current():
            config.stash[ACTIVE_COVERAGE] = active
    if not ASKED['CRYSTA_PYTEST_RECORD']:  # nightly, the other groups and the AVX-512 run alike
        return
    try:
        reporter = known_reds.for_runner(known_reds.read(KNOWN_REDS), adjust_exit=False)
    except (ValueError, OSError) as exc:
        raise pytest.UsageError(f'Crysta known reds: {exc}') from exc
    config.pluginmanager.register(reporter, 'crysta-known-reds')


def part(name: str = 'CRYSTA_PYTEST_PART') -> tuple[int, int] | None:
    """The part or shard asked for, or None for the whole collection."""
    text = ASKED[name]
    if not text:
        return None
    match = PART.match(text)
    if not match or int(match[1]) > int(match[2]):
        raise pytest.UsageError(f'{name} must be k/n with 1 <= k <= n, not {text!r}')
    return int(match[1]), int(match[2])


def runtimes(root: pathlib.Path) -> dict[str, float]:
    """The seconds per test node crysta commits: `seconds<TAB>node id` lines, `#` comments."""
    table = root / 'tests' / 'per-pr-runtimes.tsv'
    found: dict[str, float] = {}
    for line in table.read_text(encoding='utf-8').splitlines():
        if not line.strip() or line.startswith('#'):
            continue
        seconds, _, node = line.partition('\t')
        try:
            found[node.strip()] = float(seconds)
        except ValueError:
            continue
    return found


def shard(nodes: list[str], k: int, n: int, seconds: dict[str, float]) -> set[str]:
    """The nodes of shard k of n: longest first, each to the least loaded shard, ties lowest."""
    known = [seconds[node] for node in nodes if node in seconds]
    fallback = sum(known) / len(known) if known else 1.0
    load = [0.0] * n
    mine: set[str] = set()
    for node in sorted(nodes, key=lambda node: (-seconds.get(node, fallback), node)):
        target = min(range(n), key=lambda index: (load[index], index))
        load[target] += seconds.get(node, fallback)
        if target == k - 1:
            mine.add(node)
    return mine


def group(root: pathlib.Path) -> tuple[list[str], bool] | None:
    """The paths of the group asked for and whether to keep them, or None for every file."""
    text = ASKED['CRYSTA_PYTEST_GROUP']
    if not text:
        return None
    name = text.removeprefix('!')
    text_of_groups = (root / 'tests' / 'test-groups.json').read_text(encoding='utf-8')
    groups = json.loads(text_of_groups)['groups']
    if name not in groups:
        raise pytest.UsageError(f'CRYSTA_PYTEST_GROUP names no group of crysta: {text!r}')
    spec = groups[name]
    paths = [*spec.get('whole_tiers', []), *spec.get('paths', []), *spec.get('slow_paths', [])]
    return [path.rstrip('/') for path in paths], not text.startswith('!')


def in_group(file: str, asked: tuple[list[str], bool] | None) -> bool:
    """Whether a test file is kept by the group asked for."""
    if asked is None:
        return True
    paths, keep = asked
    return any(file == path or file.startswith(path + '/') for path in paths) == keep


def pytest_collection_modifyitems(config, items) -> None:
    """Keep this group's and this part's files only, or the tests of one mark."""
    marked = [item.nodeid for item in items if item.get_closest_marker(AVX512)]
    collected = len(items)
    asked = part()
    kept_group = group(config.rootpath)
    files = sorted({item.nodeid.split('::', 1)[0] for item in items})
    files = [file for file in files if in_group(file, kept_group)]
    k, n = asked or (1, 1)
    mine = set(files[k - 1 :: n])
    kept = [item for item in items if item.nodeid.split('::', 1)[0] in mine]
    if sharded := part('CRYSTA_PYTEST_SHARD'):
        chosen = shard([item.nodeid for item in kept], *sharded, runtimes(config.rootpath))
        kept = [item for item in kept if item.nodeid in chosen]
    if mark := ASKED['CRYSTA_PYTEST_MARK']:
        kept = [item for item in items if item.get_closest_marker(mark)]
    chosen_ids = {id(item) for item in kept}
    gone = [item for item in items if id(item) not in chosen_ids]
    if gone:
        config.hook.pytest_deselected(items=gone)
    items[:] = kept
    append_record({
        'session': 'collected',
        'collected': collected,
        'kept': len(kept),
        AVX512: sorted(marked),
    })


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtestloop(session) -> Generator[None, Any, None]:
    """Remember whether the selected tests completed without an early stop."""
    selected = len(session.items)
    outcome = yield
    reporter = session.config.pluginmanager.get_plugin('crysta-known-reds')
    session.config.stash[COMPLETED] = (
        outcome.excinfo is None
        and selected > 0
        and not session.config.option.collectonly
        and (reporter is None or reporter.finished == selected)
    )


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_sessionfinish(session, exitstatus) -> Generator[None, Any, Any]:
    """Save coverage after the summary, before pytest tears down its configuration."""
    result = yield
    config = session.config
    status = session.exitstatus
    if (
        exitstatus != status
        or status not in {pytest.ExitCode.OK, pytest.ExitCode.TESTS_FAILED}
        or not config.stash.get(COMPLETED, False)
    ):
        return result

    reporter = config.pluginmanager.get_plugin('crysta-known-reds')
    known_only = (
        status == pytest.ExitCode.TESTS_FAILED and reporter is not None and reporter.known_only()
    )
    if active := config.stash.get(ACTIVE_COVERAGE, None):
        # Persist the completed test coverage before unconfigure or collector shutdown can fault.
        active.save()
        data_file = active.get_data().data_filename()
        sys.stdout.flush()
        sys.stderr.flush()
        append_record({
            'session': 'coverage-saved',
            'status': status,
            'known_only': known_only,
            'data_file': data_file,
        })
        config.stash[SAVED_EXIT] = status, known_only
    elif known_only:
        append_record({'session': 'complete-known-reds'})
    return result


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_cmdline_main(config) -> Generator[None, Any, int]:
    """Keep normal pytest cleanup, then exit without interpreter finalization."""
    status = yield
    saved = config.stash.get(SAVED_EXIT, None)
    if saved is not None and status == saved[0]:
        active = config.stash[ACTIVE_COVERAGE]
        active.stop()
        active.save()
        sys.stdout.flush()
        sys.stderr.flush()
        if saved[1]:
            append_record({'session': 'complete-known-reds'})
        os._exit(status)
    return status


def append_record(row: dict) -> None:
    if path := ASKED['CRYSTA_PYTEST_RECORD']:
        with pathlib.Path(path).open('a', encoding='utf-8') as sink:
            sink.write(json.dumps(row) + '\n')


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call) -> Generator[None, Any, None]:
    """Keep a failure's exception class and the file and line it failed at, as known reds name it.

    Its message can quote crysta's source, so it is left out. A missing file also keeps its path,
    which names the file and quotes nothing.
    """
    outcome = yield
    report = outcome.get_result()
    reporter = item.config.pluginmanager.get_plugin('crysta-known-reds')
    report.crysta_error = known_reds.call_identity(call.excinfo, item) if call.excinfo else None
    report.crysta_known_red = reporter is not None and reporter.matches(report)
    error = call.excinfo.value if call.excinfo else None
    report.crysta_missing = str(error.filename) if isinstance(error, FileNotFoundError) else None


def pytest_runtest_logreport(report) -> None:
    """One line per phase; a passed setup or teardown is left out."""
    if not ASKED['CRYSTA_PYTEST_RECORD'] or (report.when != 'call' and report.passed):
        return
    # No separate file: crysta lists some test files by path, so a path alone can match its source.
    line = report.location[1]
    row = {
        'nodeid': report.nodeid,
        'line': None if line is None else line + 1,
        'when': report.when,
        'outcome': 'known-red' if getattr(report, 'crysta_known_red', False) else report.outcome,
        'seconds': round(report.duration, 3),
        'error': getattr(report, 'crysta_error', None) if report.failed else None,
        'missing': getattr(report, 'crysta_missing', None) if report.failed else None,
    }
    # A skip's reason is (file, line, text); the text can quote crysta, so only this one is named.
    if report.skipped and AVX512_REASON.search(str(report.longrepr)):
        row['reason'] = AVX512
    append_record(row)
