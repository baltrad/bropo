# SPDX-License-Identifier: LGPL-3.0-or-later
"""Fixed expectations and build paths for the optional historical tests."""

import os
import sys
from ctypes import CDLL
from pathlib import Path

import numpy

import speck_fixtures
from odim_h5 import dbzh_paths, open_nodes

NATIVE_DIR = speck_fixtures.ROOT / "bench-build" / "native"
DETECTOR_LIBRARIES = {
    "recursive": NATIVE_DIR / "recursive" / "ropo",
    "iterative": speck_fixtures.ROOT / "ropo",
}
FIXTURES = {
    name: len(dbzh_paths(open_nodes(speck_fixtures.FIXTURE_DIR / name))) for name in speck_fixtures.HISTORICAL_FILES
}
OVERSIZED_SHAPE = (384, 1024)


def solid_scan(shape: tuple[int, int]):
    return speck_fixtures.dbzh_scan(numpy.full(shape, 200, dtype=numpy.uint8))


def detector_environment(libdir: Path) -> dict[str, str]:
    variable = "DYLD_LIBRARY_PATH" if sys.platform == "darwin" else "LD_LIBRARY_PATH"
    env = os.environ.copy()
    env[variable] = os.pathsep.join(filter(None, (str(libdir), env.get(variable))))
    pyropo = libdir.parent / "pyropo"
    env["PYTHONPATH"] = os.pathsep.join(filter(None, (str(pyropo), env.get("PYTHONPATH"))))
    env["BROPO_BENCH_LIBRARY"] = str(libdir / "libbropo.so")
    return env


def detector_library(detector: str) -> CDLL:
    library = CDLL("libbropo.so")
    path = os.environ.get("BROPO_BENCH_LIBRARY")
    if path and CDLL(path)._handle != library._handle:
        raise RuntimeError(f"{detector} loaded a libbropo other than {path}")
    return library
