# SPDX-License-Identifier: LGPL-3.0-or-later
"""Shared Speck fixture definitions and RAVE I/O for the tests and tools."""

from __future__ import annotations

import re
from argparse import ArgumentTypeError
from collections.abc import Iterable, Iterator
from math import isfinite
from pathlib import Path
from typing import Any

import numpy

ROOT = Path(__file__).resolve().parents[1]
FIXTURE_DIR = ROOT / "test" / "pytest" / "fixtures"
REALTIME_OUTPUT = ROOT / "bench-out" / "realtime"
HISTORICAL_FILES = (
    "KNMI-PVOL-Den_Helder.h5",
    "pvol_rix.h5",
    "pvol_seang_20090501T120000Z.h5",
    "scan_sevil_20100702T113200Z.h5",
    "sebaa-scan_0_5_20190613.h5",
)
DETECTORS = ("recursive", "iterative")
PRODUCT_INDEX_COLUMNS = ("source", "datasets", "variant", "compression", "path")


def radar_files(directory: Path) -> list[Path]:
    return sorted(path for path in directory.iterdir() if path.is_file() and path.suffix.lower() in {".h5", ".hdf5"})


def latest_products(root: Path, filenames: Iterable[str]) -> Path:
    filenames = tuple(filenames)
    matches = []
    for recursive in root.rglob("recursive"):
        if any(part.startswith(".") for part in recursive.relative_to(root).parts):
            continue
        files = [recursive.parent / detector / name for detector in DETECTORS for name in filenames]
        if all(path.is_file() for path in files):
            matches.append((min(path.stat().st_mtime_ns for path in files), recursive.parent))
    if not matches:
        raise ValueError(
            f"No complete comparison set in {root}. Use make verify-parity VERIFY_PRODUCTS=bench-out/realtime "
            "to keep fixture products, or select comparison files explicitly."
        )
    return max(matches)[1]


def open_polar(filename: Path) -> Any:
    import _raveio

    return _raveio.open(str(filename)).object


def scan_count(polar: Any) -> int:
    return polar.getNumberOfScans() if hasattr(polar, "getNumberOfScans") else 1


def get_scan(polar: Any, sweep: int) -> Any:
    return polar.getScan(sweep - 1) if hasattr(polar, "getScan") else polar


def dataset_number(value: str) -> int:
    try:
        number = int(value.removeprefix("dataset"))
        if number > 0:
            return number
    except ValueError:
        pass
    raise ArgumentTypeError("expected a positive sweep number, e.g. 2 or dataset2")


def select_sweeps(available: Iterable[int], requested: Iterable[int], source: Path) -> tuple[int, ...]:
    available = tuple(sorted(available))
    if not available:
        raise ValueError(f"{source}: no polar sweeps available")
    selected = tuple(sorted(set(requested))) or available
    if missing := set(selected).difference(available):
        labels = ", ".join(f"dataset{index}" for index in sorted(missing))
        existing = ", ".join(f"dataset{index}" for index in available)
        raise ValueError(f"{source}: unavailable {labels}. Available sweeps: {existing}")
    return selected


def iter_scans(polar: Any) -> Iterator[Any]:
    for sweep in range(1, scan_count(polar) + 1):
        yield get_scan(polar, sweep)


def dbzh_scan(data: numpy.ndarray) -> Any:
    import _polarscan
    import _polarscanparam

    parameter = _polarscanparam.new()
    parameter.quantity = "DBZH"
    parameter.gain = 0.5
    parameter.offset = -32.0
    parameter.undetect = 0.0
    parameter.nodata = 255.0
    parameter.setData(data)
    scan = _polarscan.new()
    scan.date = "20200101"
    scan.time = "000000"
    scan.source = "NOD:setst"
    scan.rscale = 1000.0
    scan.addParameter(parameter)
    return scan


def output_io(polar: Any, filename: Path, compression: int | None = None) -> Any:
    import _raveio

    io = _raveio.new()
    io.object = polar
    io.filename = str(filename)
    if compression is not None:
        io.compression_level = compression
    return io


def normalize_realtime_source(polar: Any) -> Any:
    """Prepare legacy ODIM source text before RAVE's normal identifier lookup."""
    if not polar.source:
        return polar
    raw = polar.source.encode("utf-8")
    # Older headers can separate identifiers with semicolons or expose
    # Latin-1 bytes through the RAVE string binding.
    separated = re.sub(rb";(?=[A-Za-z]+:)", b",", raw)
    try:
        decoded = separated.decode("utf-8")
    except UnicodeDecodeError:
        polar.source = separated.decode("latin-1")
    else:
        if separated != raw:
            polar.source = decoded
    return polar


def select_product(polar: Any, indices: tuple[int, ...]) -> Any:
    if hasattr(polar, "removeScan"):
        for index in range(scan_count(polar), 0, -1):
            if index not in indices:
                polar.removeScan(index - 1)
    return polar


def write_realtime(
    filename: Path, destination: Path, indices: tuple[int, ...] = (), *, compression: int | None = None
) -> None:
    import ropo_realtime

    radar = normalize_realtime_source(open_polar(filename))
    if indices:
        select_product(radar, indices)
    output_io(ropo_realtime.generate(radar), destination, compression).save()


def raw_threshold(image: Any, min_dbz: int) -> int:
    # Match RaveRopoGeneratorInternal_valueToByteRange on the converted FMI image.
    value = (min_dbz - image.offset) / image.gain if image.gain else 0
    if not isfinite(value) or not -(2**31) <= value < 2**31:
        raise ValueError(f"{min_dbz} dBZ is outside the detector's integer conversion range")
    return min(255, max(0, int(value)))
