# SPDX-License-Identifier: LGPL-3.0-or-later
"""Run Speck regression cases and record results for comparison with pinned upstream."""

import hashlib
import json

import numpy

import _fmiimage
import _ropogenerator
from odim_h5 import DBZH_ATTRIBUTES, classification_path, dataset_sha512, dbzh_paths
from speck_fixtures import FIXTURE_DIR, dbzh_scan, iter_scans, open_polar
from speck_test_fixtures import FIXTURES, OVERSIZED_SHAPE


def digest(record):
    data = json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha512(data.encode()).hexdigest()


def array_record(data):
    return {"shape": list(data.shape), "dtype": data.dtype.newbyteorder("<").str, "sha512": dataset_sha512(data)}


def realtime_record(nodes, manifest):
    """Fingerprint decoded measurements and metadata, excluding file timestamps."""
    record = {}
    for dbzh in dbzh_paths(nodes).values():
        classification = classification_path(nodes, dbzh)
        for path, group, keys in (
            (dbzh, "what", DBZH_ATTRIBUTES),
            (classification, "how", ("task", "task_args")),
        ):
            record[path] = manifest["datasets"][path]
            parent = path.rsplit("/", 1)[0]
            for name in keys:
                attribute = f"{parent}/{group}/{name}"
                record[attribute] = manifest["attributes"][attribute]
    return record


def matrix():
    # Coordinates start on each of the four borders and corners as well as inside.
    placements = (
        ("interior", 7, 7, 1, 1),
        ("near-bin", 0, 7, 1, 1),
        ("far-bin", 63, 7, -1, 1),
        ("first-ray", 7, 0, 1, 1),
        ("last-ray", 7, 31, 1, -1),
        ("first-near", 0, 0, 1, 1),
        ("first-far", 63, 0, -1, 1),
        ("last-near", 0, 31, 1, -1),
        ("last-far", 63, 31, -1, -1),
    )
    for max_a in (2, 5, 24, 250):
        for size in (max_a - 1, max_a, max_a + 1):
            for name, x, y, dx, dy in placements:
                values = numpy.zeros((32, 64), dtype=numpy.uint8)
                for gate in range(size):
                    values[y + dy * (gate // 20), x + dx * (gate % 20)] = 96
                yield f"size/{max_a}/{size}/{name}", max_a, values
    # Gain 0.5 and offset -32 encode -21, -20 and -19 dBZ as 22, 24 and 26.
    levels = (("min-1", 22), ("min", 24), ("min+1", 26), ("undetect", 0), ("nodata", 255))
    for label, raw in levels:
        for name, x, y, dx, dy in placements:
            values = numpy.zeros((32, 64), dtype=numpy.uint8)
            values[y, x], values[y, x + dx], values[y + dy, x] = raw, 96, 255
            yield f"dbz/{label}/{name}", 5, values
    for name, gates in (
        ("flat-row-seam", ((0, 7), (1, 0))),
        ("azimuth-seam", ((0, 4), (5, 4))),
        ("range-seam", ((3, 0), (3, 7))),
        ("four-corners", ((0, 0), (0, 7), (5, 0), (5, 7))),
    ):
        values = numpy.zeros((6, 8), dtype=numpy.uint8)
        for gate in gates:
            values[gate] = 96
        yield f"seam/{name}", 5, values
    # The local workspace holds three bytes per gate for equal-sized planes.
    for size in (1365, 1366, 4095, 4096, 4097):
        for label, shape in (("range", (1, size)), ("azimuth", (size, 1))):
            yield f"workspace/{size}/{label}", 24, numpy.full(shape, 96, dtype=numpy.uint8)
    for label, raw in (("zero", 0), ("under", 22), ("equal", 24), ("over", 26), ("nodata", 255)):
        yield f"one-gate/{label}", 5, numpy.full((1, 1), raw, dtype=numpy.uint8)


def speck_outputs(generator, max_a):
    generator.speck(-20, max_a).classify()
    probability = generator.classification.toRaveField(1).getData()
    dbzh = generator.restore(50).toPolarScan("DBZH").getParameter("DBZH").getData()
    return {"probability": probability, "DBZH": dbzh}


def synthetic_image(values):
    return _fmiimage.fromRave(dbzh_scan(values), "DBZH")


def interleaved():
    rng = numpy.random.default_rng(20261202)
    scans = {
        "oversized": numpy.full(OVERSIZED_SHAPE, 96, dtype=numpy.uint8),
        "clear": numpy.zeros((9, 17), dtype=numpy.uint8),
        "solid": numpy.full((32, 47), 96, dtype=numpy.uint8),
        "sparse": numpy.where(rng.random((17, 113)) < 0.08, 96, 0).astype(numpy.uint8),
    }
    fresh = {
        name: {
            kind: array_record(data)
            for kind, data in speck_outputs(_ropogenerator.new(synthetic_image(raw)), 24).items()
        }
        for name, raw in scans.items()
    }
    generators = [_ropogenerator.new(), _ropogenerator.new()]
    records = {}
    for cycle in range(12):
        generator = generators[cycle % len(generators)]
        for label, raw in scans.items():
            generator.setImage(synthetic_image(raw))
            output = {kind: array_record(data) for kind, data in speck_outputs(generator, 24).items()}
            if output != fresh[label]:
                raise AssertionError(f"Stale detector output on cycle {cycle}, {label}")
            records[f"{cycle}/{label}"] = output
    return records


def probability_record(image):
    attributes = {
        key: image.getAttribute(key) for key in ("how/task", "how/task_args") if key in image.getAttributeNames()
    }
    return {"probability": array_record(image.toRaveField(1).getData()), "attributes": attributes}


def reflectivity_record(image):
    dbzh = image.toPolarScan("DBZH").getParameter("DBZH")
    return {"data": array_record(dbzh.getData()), "encoding": {name: getattr(dbzh, name) for name in DBZH_ATTRIBUTES}}


def detector_chains(filename):
    records = {}
    for sweep, scan in enumerate(iter_scans(open_polar(FIXTURE_DIR / filename)), 1):
        for mode in ("restore", "restoreSelf", "declassify"):
            generator = _ropogenerator.new(_fmiimage.fromRave(scan, "DBZH"))
            generator.speck(-20, 5).emitter(-10, 4).ship(15, 8).clutter(-5, 5).classify()
            if generator.getProbabilityFieldCount() != 4:
                raise AssertionError(f"{filename} dataset{sweep} did not produce four detector fields")
            entry = {
                "detectors": [probability_record(generator.getProbabilityField(i)) for i in range(4)],
                "classification": probability_record(generator.classification),
                "markers": probability_record(generator.markers),
            }
            if mode == "restore":
                restored = generator.restore(50)
            elif mode == "restoreSelf":
                generator.restoreSelf(50)
                restored = generator.getImage()
            else:
                generator.declassify()
                entry["remaining_fields"] = generator.getProbabilityFieldCount()
                if entry["remaining_fields"]:
                    raise AssertionError(f"{filename} dataset{sweep} retained detector fields after declassify")
                entry["cleared_classification"] = probability_record(generator.classification)
                entry["cleared_markers"] = probability_record(generator.markers)
                restored = generator.getImage()
            entry["DBZH"] = reflectivity_record(restored)
            records[f"{filename}/{sweep}/{mode}"] = entry
    return records


def write_regression_results(directory):
    arrays = {}
    for label, max_a, raw in matrix():
        outputs = speck_outputs(_ropogenerator.new(synthetic_image(raw)), max_a)
        for kind, data in outputs.items():
            if data.shape != raw.shape:
                raise AssertionError(f"{label} {kind} dimensions changed")
            arrays[f"{label}/{kind}"] = data
    numpy.savez(directory / "matrix.npz", **arrays)
    records = {"sequence": interleaved(), "chains": {filename: detector_chains(filename) for filename in FIXTURES}}
    (directory / "regression.json").write_text(json.dumps(records))
