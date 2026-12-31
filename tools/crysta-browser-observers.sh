#!/usr/bin/env bash
# SPDX-License-Identifier: BSD-3-Clause
# crysta's thread and vector witnesses in the browser (edi ADR-0147): observer builds of crysta's source for wasm, run in
# wasm-toolchain's Chrome by crysta's own drivers. Only crysta.yml runs it in CI. At a desk, with CRYSTA_SRC a clean
# crysta checkout:
#
#   pixi run -e app crysta-browser-observers threads|simd <out dir>
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"
# shellcheck source=tools/ci/wasm-env.sh
. "$ROOT/tools/ci/wasm-env.sh"

phase="${1:-}"
if [ "$#" -ne 2 ] || { [ "$phase" != threads ] && [ "$phase" != simd ]; }; then
  echo "usage: crysta-browser-observers.sh threads|simd <out dir>" >&2
  exit 2
fi
: "${CRYSTA_SRC:?name a crysta checkout}"
SRC="$(cd "$CRYSTA_SRC" && pwd)"
OUT="$(mkdir -p "$2" && cd "$2" && pwd)"
EMSDK="$EDI_WASM_TOOLCHAIN/emsdk-$EDI_WASM_EMSDK"
CHROME="$EDI_WASM_TOOLCHAIN/chrome-$EDI_WASM_CHROME/chrome-headless-shell/linux-$EDI_WASM_CHROME/chrome-headless-shell-linux64/chrome-headless-shell"
if [ ! -e "$CHROME" ]; then
  echo "crysta-browser-observers: $CHROME is missing — run pixi run -e app wasm-toolchain first" >&2
  exit 1
fi
wasm_check_driver_node crysta-browser-observers
hosted_advisory=false
if [ "${GITHUB_ACTIONS:-}" = true ] && [ "${RUNNER_ENVIRONMENT:-}" = github-hosted ]; then
  hosted_advisory=true
fi

# The observer builds copy crysta's source, so they go to a scratch folder.
SCRATCH="$(mktemp -d)"
trap 'rm -rf "$SCRATCH"' EXIT
status=0
# An empty list is written as ${list[@]+...}: the bash 3.2 of a Mac takes it for an unset name.
failures=()
# Each failure is named again at the end: the builds after it print hundreds of lines.
failed() {
  status=1
  failures+=("$1")
}
# The observer builds are crysta builds for wasm, configured as wasm-build.sh configures them: Emscripten's own
# toolchain, not the environment's compilers or its Eigen.
if [ "$phase" = threads ]; then
  for mode in threaded serial-dispatch serial; do
    case "$mode" in
      threaded) control=() ;;
      serial-dispatch) control=(serial-dispatch) ;;
      serial) control=(backend-off) ;;
    esac
    echo "crysta-browser-observers: the witness, $mode"
    rm -rf "$SCRATCH/observer-$mode"
    if (unset CC CXX CFLAGS CXXFLAGS CPPFLAGS LDFLAGS CONDA_PREFIX CMAKE_CXX_COMPILER_LAUNCHER CMAKE_C_COMPILER_LAUNCHER
      python "$SRC/tests/fixtures/web_parallel/build.py" "$mode" --emsdk "$EMSDK" --output "$SCRATCH/observer-$mode"); then
      (cd "$SRC" && node --experimental-websocket tests/system/manual/web_parallel_witness.mjs "$SCRATCH/observer-$mode" \
        tests/fitting/ncaf-wish-3bank-s5/project "$OUT/witness-$mode" "$CHROME" ${control[@]+"${control[@]}"}) || failed "$mode: the witness, see its own lines above"
    else
      failed "$mode: the build"
    fi
    rm -rf "$SCRATCH/observer-$mode/build"
  done
fi

# The SIMD layer's witness in the browser (crysta tests/fixtures/web_simd): the maths layer as the multithread kit
# builds it must be consumed by every vectorised kernel, and the two controls (maths layer disabled, silent scalar
# fallback) must agree numerically and be refused as consumption.
if [ "$phase" = simd ]; then
  for mode in enabled scalar fallback; do
    echo "crysta-browser-observers: the SIMD witness, $mode"
    rm -rf "$SCRATCH/simd-$mode"
    if (cd "$SRC" && unset CC CXX CFLAGS CXXFLAGS CPPFLAGS LDFLAGS CONDA_PREFIX CMAKE_CXX_COMPILER_LAUNCHER CMAKE_C_COMPILER_LAUNCHER &&
      python -m tests.fixtures.web_simd.build "$mode" --emsdk "$EMSDK" --output "$SCRATCH/simd-$mode"); then
      i6_follow_up=
      if [ "$hosted_advisory" = true ] && [ "$mode" = scalar ]; then
        i6_follow_up=876
      fi
      # A failed witness stays red unless it exited 1 on one assertion listed for this mode in crysta-known-reds.toml;
      # a timeout, a signal or any other exit stays red whatever it printed first.
      witness=0
      (cd "$SRC" && CRYSTA_WASM_I6_FOLLOW_UP="$i6_follow_up" \
        node --experimental-websocket tests/system/manual/web_simd_witness.mjs wasm "$SCRATCH/simd-$mode" "$mode" \
        "$OUT/simd-witness-$mode" "$CHROME") 2>&1 | tee "$SCRATCH/simd-$mode.log" || witness=${PIPESTATUS[0]}
      if [ "$witness" != 0 ]; then
        said=$(sed -n 's/^AssertionError \[ERR_ASSERTION\]: //p' "$SCRATCH/simd-$mode.log")
        if [ "$witness" != 1 ] || [ "$(printf '%s\n' "$said" | grep -c .)" != 1 ] ||
          ! python "$ROOT/tools/ci/known_reds.py" finding "$ROOT/recipe/tools/crysta-known-reds.toml" browser-simd "$mode: $said"; then
          failed "$mode: exit $witness, ${said:-no assertion}"
        fi
      fi
    else
      failed "$mode: the build"
    fi
    rm -rf "$SCRATCH/simd-$mode/build"
  done
fi
for failure in ${failures[@]+"${failures[@]}"}; do
  echo "crysta-browser-observers: FAILED $failure" >&2
done
exit "$status"
