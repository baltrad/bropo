# SPDX-License-Identifier: LGPL-3.0-or-later
"""Read ODIM_H5 sweep data and hash decoded datasets and attributes."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable
from dataclasses import dataclass
from math import isclose
from pathlib import Path
from typing import Any, TypedDict

import numpy
from numpy.typing import NDArray

import _pyhl

from radar_format import count_label, number_label

CLASSIFICATION_TASK = "fi.fmi.ropo.detector.classification"
DBZH_ATTRIBUTES = ("gain", "offset", "nodata", "undetect")
PARAMETER_DATASET = re.compile(r"/dataset([1-9][0-9]*)/data[1-9][0-9]*/data")
SWEEP_GROUP = re.compile(r"/dataset([1-9][0-9]*)")


class NodeDigest(TypedDict):
    format: str
    shape: tuple[int, ...]
    dtype: str
    sha512: str


class Manifest(TypedDict):
    groups: list[str]
    datasets: dict[str, NodeDigest]
    attributes: dict[str, NodeDigest]


@dataclass(frozen=True)
class Reflectivity:
    data: NDArray
    gain: float
    offset: float
    nodata: float
    undetect: float

    def dbz(self) -> numpy.ma.MaskedArray:
        missing = (self.data == self.nodata) | (self.data == self.undetect)
        return numpy.ma.array(self.data.astype(float) * self.gain + self.offset, mask=missing)


def open_nodes(filename: Path) -> Any:
    return _pyhl.read_nodelist(str(filename))


def read_hdf5(filename: Path, paths: Iterable[str] | None = None) -> tuple[Any, dict[str, NDArray]]:
    nodes = open_nodes(filename)
    names = nodes.getNodeNames()
    if paths is None:
        paths = (name for name, kind in names.items() if kind == _pyhl.DATASET_ID)
    data = {}
    for name in sorted(set(paths)):
        if names.get(name) != _pyhl.DATASET_ID:
            raise ValueError(f"{filename} has no dataset {name}")
        data[name] = numpy.asarray(nodes.fetchNode(name).data())
    return nodes, data


def node_scalar(nodes: Any, path: str) -> Any:
    value = numpy.asarray(nodes.fetchNode(path).data()).item()
    return value.decode("ascii") if isinstance(value, bytes) else value


def quantity_paths(nodes: Any, quantity: str) -> dict[int, str]:
    names = nodes.getNodeNames()
    paths = {}
    for path, kind in names.items():
        match = PARAMETER_DATASET.fullmatch(path)
        if not match or kind != _pyhl.DATASET_ID:
            continue
        attribute = path.rsplit("/", 1)[0] + "/what/quantity"
        if attribute in names and node_scalar(nodes, attribute) == quantity:
            sweep = int(match[1])
            if sweep in paths:
                raise ValueError(f"sweep {sweep} contains two {quantity} parameters")
            paths[sweep] = path
    return dict(sorted(paths.items()))


@dataclass(frozen=True)
class SweepGeometry:
    nbins: int
    nrays: int
    elangle: float
    rscale: float | None
    rstart_m: float | None
    a1gate: int | None
    times: tuple[str | None, ...]


def sweep_geometry(nodes: Any, filename: Path) -> dict[int, SweepGeometry]:
    names = nodes.getNodeNames()
    version = node_scalar(nodes, "/what/version") if "/what/version" in names else ""
    minor = re.fullmatch(r"H5rad 2\.([0-9]+)", version)
    rstart_factor = 1 if minor and int(minor[1]) >= 4 else 1000
    geometries = {}
    for path, kind in names.items():
        if kind != _pyhl.GROUP_ID or (match := SWEEP_GROUP.fullmatch(path)) is None:
            continue
        where = path + "/where/"
        for field in ("nbins", "nrays", "elangle"):
            if where + field not in names:
                raise ValueError(f"{filename}: missing {where + field}")
        rstart = node_scalar(nodes, where + "rstart") if where + "rstart" in names else None
        times = (f"{path}/what/{field}" for field in ("startdate", "starttime", "enddate", "endtime"))
        geometries[int(match[1])] = SweepGeometry(
            int(node_scalar(nodes, where + "nbins")),
            int(node_scalar(nodes, where + "nrays")),
            float(node_scalar(nodes, where + "elangle")),
            float(node_scalar(nodes, where + "rscale")) if where + "rscale" in names else None,
            float(rstart) * rstart_factor if rstart is not None else None,
            int(node_scalar(nodes, where + "a1gate")) if where + "a1gate" in names else None,
            tuple((node_scalar(nodes, attribute) or None) if attribute in names else None for attribute in times),
        )
    return geometries


def same_sweep(left: SweepGeometry, right: SweepGeometry) -> bool:
    """Compare scan metadata; check stored dimensions separately for diagnostics."""
    for field in ("elangle", "rscale", "rstart_m"):
        a, b = getattr(left, field), getattr(right, field)
        if a is not None and b is not None and not isclose(a, b, rel_tol=1e-7, abs_tol=1e-6):
            return False
    for a, b in zip((left.a1gate, *left.times), (right.a1gate, *right.times)):
        if a is not None and b is not None and a != b:
            return False
    return True


def matching_sweep(expected: SweepGeometry, candidates: dict[int, SweepGeometry], label: str) -> int:
    corresponding = {index: grid for index, grid in candidates.items() if same_sweep(expected, grid)}
    if not corresponding:
        raise ValueError(f"No corresponding sweep for {label}. Check elevation, scan time and range geometry.")
    matches = [
        index for index, grid in corresponding.items() if (grid.nbins, grid.nrays) == (expected.nbins, expected.nrays)
    ]
    if not matches:
        actual = ", ".join(
            f"dataset{index} {count_label(grid.nbins)} x {count_label(grid.nrays)}"
            for index, grid in corresponding.items()
        )
        raise ValueError(
            f"Incompatible dimensions for {label}. Expected {count_label(expected.nbins)} x "
            f"{count_label(expected.nrays)} (bins x rays). Found {actual}."
        )
    if len(matches) > 1:
        labels = ", ".join(f"dataset{index}" for index in sorted(matches))
        raise ValueError(f"Ambiguous match for {label}: {labels}. Select one sweep and use --output-sweep.")
    return matches[0]


def dbzh_paths(nodes: Any) -> dict[int, str]:
    return quantity_paths(nodes, "DBZH")


def classification_path(nodes: Any, dbzh_path: str) -> str:
    """Find the detector field at the DBZH parameter or sweep level."""
    parameter = dbzh_path.rsplit("/", 1)[0]
    sweep = parameter.rsplit("/", 1)[0]
    names = nodes.getNodeNames()
    for owner in (parameter, sweep):
        pattern = re.compile(re.escape(owner) + r"/quality[1-9][0-9]*/data")
        matches = [
            path
            for path, kind in names.items()
            if kind == _pyhl.DATASET_ID
            and pattern.fullmatch(path)
            and (task := path.rsplit("/", 1)[0] + "/how/task") in names
            and node_scalar(nodes, task) == CLASSIFICATION_TASK
        ]
        if len(matches) > 1:
            raise ValueError(f"{owner} has multiple bRopo classification fields")
        if matches:
            return matches[0]
    raise ValueError(f"{dbzh_path} has no bRopo classification field")


def read_reflectivity(nodes: Any, path: str) -> Reflectivity:
    group = path.rsplit("/", 1)[0]
    metadata = {name: float(node_scalar(nodes, f"{group}/what/{name}")) for name in DBZH_ATTRIBUTES}
    return Reflectivity(numpy.asarray(nodes.fetchNode(path).data()), **metadata)


def array_difference(before: NDArray, after: NDArray) -> str | None:
    """Compare shape, dtype and every stored element, including NaN and signed-zero bits."""
    grid = dimensions(before)
    if before.shape != after.shape or before.dtype != after.dtype:
        return f"{grid}, {before.dtype} vs {dimensions(after)}, {after.dtype}"
    left = numpy.ascontiguousarray(before).view(numpy.uint8).reshape(before.size, before.itemsize)
    right = numpy.ascontiguousarray(after).view(numpy.uint8).reshape(after.size, after.itemsize)
    if numpy.array_equal(left, right):
        return None
    changed = numpy.flatnonzero(numpy.any(left != right, axis=1))
    first = tuple(int(axis) for axis in numpy.unravel_index(changed[0], before.shape))
    location = f"ray={count_label(first[0])}, bin={count_label(first[1])}" if before.ndim == 2 else f"index={first}"
    values = f"{before[first].item()!r} vs {after[first].item()!r}"
    delta: int | float | None = None
    a, b = before.ravel()[changed], after.ravel()[changed]
    if before.dtype.kind in "bui":
        if before.itemsize <= 4:
            delta = int(numpy.max(numpy.abs(a.astype(numpy.int64) - b.astype(numpy.int64))))
        else:
            delta = max(abs(int(x) - int(y)) for x, y in zip(a, b))
    elif before.dtype.kind == "f":
        finite = numpy.isfinite(a) & numpy.isfinite(b)
        if numpy.any(finite):
            with numpy.errstate(over="ignore"):
                delta = float(numpy.max(numpy.abs(a[finite].astype(numpy.float64) - b[finite].astype(numpy.float64))))
    maximum = (
        f", max abs diff={number_label(delta, 'g' if isinstance(delta, float) else '')}" if delta is not None else ""
    )
    return (
        f"{grid}, {count_label(changed.size)} differing of {count_label(before.size)}{maximum}, "
        f"first at {location} (zero-based): {values}"
    )


def dimensions(data: NDArray) -> str:
    if data.ndim == 2:
        return f"{count_label(data.shape[1])} bins x {count_label(data.shape[0])} rays"
    return f"shape {data.shape}"


def dataset_label(nodes: Any, name: str) -> str:
    names = nodes.getNodeNames()
    owner = name.rsplit("/", 1)[0]
    for suffix in ("/what/quantity", "/how/task"):
        if (attribute := owner + suffix) in names:
            return f"{name}, quantity/field {node_scalar(nodes, attribute)}"
    return name


def decoded_differences(
    before: tuple[Any, dict[str, NDArray]],
    after: tuple[Any, dict[str, NDArray]],
    ignore_attributes: Iterable[str] = (),
) -> tuple[list[str], list[str]]:
    """Compare decoded groups, datasets and attributes. Exemptions are exact attribute paths."""
    left, before_arrays = before
    right, after_arrays = after
    left_names, right_names = left.getNodeNames(), right.getNodeNames()
    ignored = set(ignore_attributes)
    for name in ignored:
        kinds = {left_names.get(name), right_names.get(name)} - {None}
        if kinds != {_pyhl.ATTRIBUTE_ID}:
            raise ValueError(f"{name} must identify an attribute in one or both files")
    differences, exemptions = [], []
    for name in sorted(left_names.keys() | right_names.keys()):
        a, b = left_names.get(name), right_names.get(name)
        if a != b:
            detail = (
                "missing from Recursive/left"
                if a is None
                else "missing from Iterative/right"
                if b is None
                else "node type differs"
            )
            label = dataset_label(right if a is None else left, name) if _pyhl.DATASET_ID in (a, b) else name
        elif a == _pyhl.GROUP_ID:
            continue
        else:
            left_node, right_node = left.fetchNode(name), right.fetchNode(name)
            label = dataset_label(left, name) if a == _pyhl.DATASET_ID else name
            if a == _pyhl.DATASET_ID:
                detail = array_difference(before_arrays[name], after_arrays[name])
            elif a == _pyhl.ATTRIBUTE_ID:
                detail = array_difference(numpy.asarray(left_node.rawdata()), numpy.asarray(right_node.rawdata()))
            else:
                detail = f"unexpected node type {a}"
            if not detail and left_node.format() != right_node.format():
                detail = f"node format {left_node.format()} vs {right_node.format()}"
            if not detail:
                continue
        (exemptions if name in ignored else differences).append(f"{label}: {detail}")
    return differences, exemptions


def dataset_sha512(data: NDArray) -> str:
    if data.dtype.hasobject:
        raise ValueError("cannot hash an object array")
    little_endian = numpy.ascontiguousarray(data, dtype=data.dtype.newbyteorder("<"))
    return hashlib.sha512(little_endian).hexdigest()


def hdf5_manifest(nodes: Any, datasets: dict[str, NDArray]) -> Manifest:
    """Hash the arrays and every attribute, including how/task and how/task_args."""
    manifest: Manifest = {"groups": ["/"], "datasets": {}, "attributes": {}}
    for name, kind in sorted(nodes.getNodeNames().items()):
        if kind == _pyhl.GROUP_ID:
            manifest["groups"].append(name)
            continue
        node = nodes.fetchNode(name)
        if kind == _pyhl.DATASET_ID:
            data = datasets[name]
            section = manifest["datasets"]
        elif kind == _pyhl.ATTRIBUTE_ID:
            data = numpy.asarray(node.rawdata())
            section = manifest["attributes"]
        else:
            raise ValueError(f"{name} has unexpected HDF5 node type {kind}")
        section[name] = {
            "format": node.format(),
            "shape": tuple(node.dims()),
            "dtype": data.dtype.str,
            "sha512": dataset_sha512(data),
        }
    return manifest


def manifest_differences(before: Manifest, after: Manifest) -> list[str]:
    changed = sorted(set(before["groups"]) ^ set(after["groups"]))
    for left, right in ((before["datasets"], after["datasets"]), (before["attributes"], after["attributes"])):
        changed.extend(name for name in sorted(left.keys() | right.keys()) if left.get(name) != right.get(name))
    return changed


def file_sha512(filename: Path) -> str:
    digest = hashlib.sha512()
    with filename.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def dataset_checksums(filename: Path, datasets: dict[str, NDArray]) -> dict[str, str]:
    return {f"{filename.name}:{name}": dataset_sha512(data) for name, data in datasets.items()}


def read_checksums(path: Path) -> dict[str, str]:
    checksums = {}
    for line in path.read_text().splitlines():
        if line and not line.startswith("#"):
            digest, label = line.split("  ", 1)
            checksums[label] = digest
    return checksums
