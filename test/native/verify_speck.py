# SPDX-License-Identifier: LGPL-3.0-or-later
"""Verify the current native build or reproduce the historical stack failure."""

import argparse
import os
import re
import resource
import shutil
import signal
import subprocess
import tempfile
from collections import Counter
from pathlib import Path

from speck_fixtures import ROOT

NATIVE = ROOT / "bench-build" / "native"
SHAPES = ("clear", "solid", "sparse", "snake")
TIMEOUT_SUBPROCESS: int = 30


def warning_counts(source: Path, work: Path, log: Path) -> Counter[tuple[str, str]]:
    work.mkdir(parents=True, exist_ok=True)
    for module in ("ropo", "pyropo"):
        shutil.copytree(
            source / module,
            work / module,
            ignore=shutil.ignore_patterns(".dep", "*.o", "*.so", "__pycache__"),
        )
    (work / "def.mk").write_text((ROOT / "def.mk").read_text() + "\nCCOPTS += -Wall -Wextra\n")
    with log.open("w") as stream:
        for directory in ("ropo", "pyropo"):
            subprocess.run(
                ["make", "-j4", "--no-print-directory", "-C", directory],
                cwd=work,
                stdout=stream,
                stderr=subprocess.STDOUT,
                check=True,
                env={**os.environ, "LC_ALL": "C"},
            )
    diagnostics = re.findall(r"^([^\n]+?):\d+:\d+: warning: (.+)$", log.read_text(), re.M)
    return Counter((Path(filename).name, diagnostic) for filename, diagnostic in diagnostics)


def verify_warnings(output: Path, reference: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="warnings-", dir=output) as temp:
        before = warning_counts(reference, Path(temp) / "pinned", output / "warnings-pinned.log")
        after = warning_counts(ROOT, Path(temp) / "candidate", output / "warnings-candidate.log")
    if added := after - before:
        raise RuntimeError(f"{added.total()} new compiler warnings. See {output / 'warnings-candidate.log'}")
    print(f"-Wall -Wextra: zero new warnings ({after.total()} candidate, {before.total()} pinned).")


def limited_stack() -> None:
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    _, hard = resource.getrlimit(resource.RLIMIT_STACK)
    resource.setrlimit(resource.RLIMIT_STACK, (1024 * 1024, hard))


def verify_native(output: Path, candidate_env: dict[str, str]) -> None:
    for mode in ("test", "local-state", "wide", "stress-detector", "large-scan-concurrent"):
        with (output / f"asan-{mode}.log").open("w") as log:
            subprocess.run(
                [NATIVE / "speck_sanitized", mode],
                env=candidate_env,
                check=True,
                stdout=log,
                stderr=subprocess.STDOUT,
                timeout=TIMEOUT_SUBPROCESS,
            )
    print("ASan/UBSan: 5 runs passed, including 42 grid cases, 2 nested calls and 2 concurrent large scans.")
    for shape in SHAPES:
        with (output / f"stack-iterative-{shape}.log").open("w") as log:
            subprocess.run(
                [NATIVE / "speck_iterative", "large-scan", shape],
                env=candidate_env,
                check=True,
                stdout=log,
                stderr=subprocess.STDOUT,
                preexec_fn=limited_stack,
                timeout=TIMEOUT_SUBPROCESS,
            )
    print("8274 x 360 gates at 1 MiB stack: 4/4 candidate shapes passed.")


def verify_recursive_stack(output: Path, candidate_env: dict[str, str]) -> None:
    recursive_env = {
        **candidate_env,
        "LD_LIBRARY_PATH": f"{NATIVE / 'recursive' / 'ropo'}:{candidate_env['LD_LIBRARY_PATH']}",
    }
    status = []
    for shape in SHAPES:
        with (output / f"stack-recursive-{shape}.log").open("w") as log:
            result = subprocess.run(
                [NATIVE / "speck_recursive", "large-scan", shape],
                env=recursive_env,
                check=False,
                stdout=log,
                stderr=subprocess.STDOUT,
                preexec_fn=limited_stack,
                timeout=TIMEOUT_SUBPROCESS,
            )
            status.append(result.returncode)
    diagnosis = ""
    if status[1] in {-signal.SIGSEGV, -signal.SIGBUS}:
        result = subprocess.run(
            [NATIVE / "speck_recursive_sanitized", "large-scan", "solid"],
            env=candidate_env,
            check=False,
            capture_output=True,
            text=True,
            preexec_fn=limited_stack,
            timeout=TIMEOUT_SUBPROCESS,
        )
        (output / "stack-recursive-asan.log").write_text(result.stderr)
        if "stack-overflow" in result.stderr and "probe_speck" in result.stderr:
            diagnosis = " ASan identified stack overflow in probe_speck."
    print(f"8274 x 360 gates at 1 MiB stack: Recursive exits {status}.{diagnosis}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "mode",
        choices=("current", "parity"),
        nargs="?",
        default="current",
        help="current-build sanitizers or the Recursive stack diagnostic (default: %(default)s)",
    )
    parser.add_argument("--reference", type=Path, help="pinned upstream tree for a clean -Wall -Wextra comparison")
    args = parser.parse_args()
    if args.reference and args.mode != "parity":
        parser.error("--reference requires parity mode (make verify-parity)")
    output = ROOT / "bench-out" / "native-verification"
    output.mkdir(parents=True, exist_ok=True)
    candidate_env = {
        **os.environ,
        "LD_LIBRARY_PATH": f"{ROOT / 'ropo'}:{os.environ.get('LD_LIBRARY_PATH', '')}",
        "ASAN_OPTIONS": "detect_leaks=1:halt_on_error=1",
        "UBSAN_OPTIONS": "halt_on_error=1:print_stacktrace=1",
    }
    if args.mode == "parity":
        verify_recursive_stack(output, candidate_env)
    else:
        verify_native(output, candidate_env)
    if args.reference:
        verify_warnings(output, args.reference.resolve())


if __name__ == "__main__":
    main()
