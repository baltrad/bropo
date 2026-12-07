# SPDX-License-Identifier: LGPL-3.0-or-later
"""Speckle correctness and parity tests for the native probes, Python API and realtime path."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

try:
    import resource
except ImportError:
    resource = None

import numpy

import _fmiimage
import _ropogenerator
import odim_h5
import speck_test_fixtures
from speck_fixtures import FIXTURE_DIR, REALTIME_OUTPUT, get_scan, iter_scans, open_polar, write_realtime
from speck_regression import array_record, digest, realtime_record, write_regression_results
from speck_test_fixtures import DETECTOR_LIBRARIES, FIXTURES, NATIVE_DIR, solid_scan

DETECTORS = tuple(DETECTOR_LIBRARIES)
TASK_ARGS = (
    "SPECK: -20,5",
    "SPECKNORMOLD: -20,24,8",
    "CLUTTER: -5,5",
    "CLUTTER2: -5,5",
)
MASTER = json.loads((FIXTURE_DIR / "SpeckMasterSHA512.json").read_text())


def write_probabilities(filename: Path, output: Path) -> None:
    scans = iter_scans(open_polar(filename))
    planes = {}
    for sweep, scan in enumerate(scans, 1):
        generator = _ropogenerator.new(_fmiimage.fromRave(scan, "DBZH"))
        generator.speck(-20, 5).speckNormOld(-20, 24, 8).clutter(-5, 5).clutter2(-5, 5)
        if generator.getProbabilityFieldCount() != len(TASK_ARGS):
            raise AssertionError("sweep %d returned the wrong number of detector fields" % sweep)
        for index, task in enumerate(TASK_ARGS):
            probability = generator.getProbabilityField(index)
            data = probability.toRaveField(1).getData()
            if (
                probability.getAttribute("how/task") != "fi.fmi.ropo.detector"
                or probability.getAttribute("how/task_args") != task
                or data.shape != (scan.nrays, scan.nbins)
                or data.dtype != numpy.uint8
            ):
                raise AssertionError("sweep %d returned an invalid %s field" % (sweep, task))
            planes["sweep %d %s" % (sweep, task)] = data
    numpy.savez(output, **planes)


def check_reused_generator() -> None:
    generator = _ropogenerator.new()
    for filename in (
        "scan_sevil_20100702T113200Z.h5",
        "pvol_rix.h5",
        "pvol_seang_20090501T120000Z.h5",
        "pvol_rix.h5",
    ):
        scan = get_scan(open_polar(FIXTURE_DIR / filename), 1)
        image = _fmiimage.fromRave(scan, "DBZH")
        fresh = _ropogenerator.new(image)
        fresh.speck(-20, 5)
        generator.setImage(image)
        generator.speck(-20, 5)
        if generator.getProbabilityFieldCount() != 1:
            raise AssertionError("%s retained results from a previous sweep" % filename)
        numpy.testing.assert_array_equal(
            fresh.getProbabilityField(0).toRaveField(1).getData(),
            generator.getProbabilityField(0).toRaveField(1).getData(),
            err_msg=filename,
        )


def run_speck_with_small_stack() -> None:
    shape = (720, 1500)
    generator = _ropogenerator.new(_fmiimage.fromRave(solid_scan(shape), "DBZH"))

    _, hard_limit = resource.getrlimit(resource.RLIMIT_STACK)
    stack_bytes = 1024 * 1024
    if hard_limit != resource.RLIM_INFINITY:
        stack_bytes = min(stack_bytes, hard_limit)
    resource.setrlimit(resource.RLIMIT_STACK, (stack_bytes, hard_limit))

    generator.speck(-20, 5)
    data = generator.getProbabilityField(0).toRaveField(1).getData()
    # The detector clamps the component area to 250, giving 5 at half-width 5.
    if data.shape != shape or not numpy.all(data == 5):
        raise AssertionError("Unexpected probability field for a solid sweep")


def recursive_stack() -> None:
    soft, hard = resource.getrlimit(resource.RLIMIT_STACK)
    target = 64 * 1024 * 1024
    if hard != resource.RLIM_INFINITY:
        target = min(target, hard)
    if soft != resource.RLIM_INFINITY and soft < target:
        resource.setrlimit(resource.RLIMIT_STACK, (target, hard))


class SpeckTestCase(unittest.TestCase):
    def runWithVariant(self, variant, command, diagnostic=False):
        libdir = DETECTOR_LIBRARIES[variant]
        result = subprocess.run(
            command,
            env=speck_test_fixtures.detector_environment(libdir),
            check=False,
            capture_output=True,
            timeout=90,
            preexec_fn=recursive_stack if variant == "recursive" and resource is not None else None,
        )
        if diagnostic:
            print("%s %s" % (variant, result.stdout.decode(errors="replace").strip()))
            if result.returncode:
                print(
                    "%s diagnostic exited with status %d\n%s"
                    % (variant, result.returncode, result.stderr.decode(errors="replace"))
                )
        else:
            self.assertEqual(
                0,
                result.returncode,
                "%s %s exited with status %d\n%s"
                % (variant, " ".join(map(str, command)), result.returncode, result.stderr.decode(errors="replace")),
            )
        return result.stdout

    def runWorker(self, variant, mode, *args):
        return self.runWithVariant(variant, [sys.executable, __file__, "--worker", variant, mode, *args])

    def runNative(self, variant, *args, diagnostic=False):
        return self.runWithVariant(variant, [NATIVE_DIR / ("speck_" + variant), *args], diagnostic)

    def assertDatasetEqual(self, label, before, after):
        if difference := odim_h5.array_difference(before, after):
            self.fail(f"{label}: {difference}")

    def checkFixtureProbabilityFields(self, variants: tuple[str, ...]):
        checked = matched = 0
        for filename, count in FIXTURES.items():
            with tempfile.TemporaryDirectory(prefix="probabilities-", dir=NATIVE_DIR) as directory:
                paths = [Path(directory) / (variant + ".npz") for variant in variants]
                completed = set()
                for variant, output in zip(variants, paths):
                    with self.subTest(fixture=filename, variant=variant):
                        self.runWorker(variant, "probabilities", FIXTURE_DIR / filename, output)
                        completed.add(variant)
                if not all(path.is_file() for path in paths):
                    continue
                names = {f"sweep {sweep} {task}" for sweep in range(1, count + 1) for task in TASK_ARGS}
                with numpy.load(paths[0]) as before:
                    self.assertEqual(names, set(before.files), filename)
                    if variants[0] in completed:
                        checked += len(before.files)
                    for variant, path in zip(variants[1:], paths[1:]):
                        with numpy.load(path) as after, self.subTest(fixture=filename, variant=variant):
                            self.assertEqual(names, set(after.files), filename)
                            for name in sorted(names):
                                self.assertDatasetEqual(filename + " " + name, before[name], after[name])
                                if variants[0] in completed and variant in completed:
                                    matched += 1
        if len(variants) == 1:
            print(
                f"Checked expected names, shapes, types and task metadata for {checked} current-build detector fields."
            )
        else:
            print(f"Historical detector field parity matched {matched} arrays exactly.")

    def checkRealtimeFixtures(self, variants: tuple[str, ...]):
        fingerprints = sweeps = 0
        products = compared_datasets = compared_attributes = 0
        directory = Path(os.environ.get("BROPO_TEST_OUTPUT_DIR", REALTIME_OUTPUT)).resolve()
        for variant in variants:
            (directory / variant).mkdir(parents=True, exist_ok=True)
        for index, (filename, count) in enumerate(FIXTURES.items()):
            path = FIXTURE_DIR / filename
            input_nodes, input_data = odim_h5.read_hdf5(path)
            input_dbzh = odim_h5.dbzh_paths(input_nodes)
            results = {}
            checked_sweeps: dict[str, set[int]] = {}
            for variant in variants if index % 2 == 0 else variants[::-1]:
                with self.subTest(fixture=filename, variant=variant):
                    output = directory / variant / filename
                    self.runWorker(variant, "realtime", path, output)
                    nodes, datasets = odim_h5.read_hdf5(output)
                    manifest = odim_h5.hdf5_manifest(nodes, datasets)
                    if variant == variants[0]:
                        self.assertEqual(
                            MASTER["realtime"][filename], digest(realtime_record(nodes, manifest)), filename
                        )
                        fingerprints += 1
                    results[variant] = (manifest, datasets)
                    dbzh = odim_h5.dbzh_paths(nodes)
                    self.assertEqual(set(range(1, count + 1)), set(dbzh), filename)
                    checked_sweeps[variant] = set()
                    for sweep, restored in dbzh.items():
                        with self.subTest(sweep=sweep):
                            original = input_dbzh[sweep]
                            self.assertEqual(input_data[original].shape, datasets[restored].shape)
                            self.assertEqual(input_data[original].dtype, datasets[restored].dtype)
                            source_group = original.rsplit("/", 1)[0]
                            target_group = restored.rsplit("/", 1)[0]
                            for attr in odim_h5.DBZH_ATTRIBUTES:
                                suffix = "/what/" + attr
                                source = odim_h5.node_scalar(input_nodes, source_group + suffix)
                                target = odim_h5.node_scalar(nodes, target_group + suffix)
                                self.assertEqual(source, target, attr)
                            quality = odim_h5.classification_path(nodes, restored)
                            self.assertIn(quality.rsplit("/", 1)[0] + "/how/task_args", manifest["attributes"])
                            self.assertEqual(datasets[restored].shape, datasets[quality].shape)
                            checked_sweeps[variant].add(sweep)
            if len(variants) == 1:
                sweeps += len(checked_sweeps.get(variants[0], ()))
            elif len(results) == len(variants):
                left, before = results[variants[0]]
                for variant in variants[1:]:
                    right, after = results[variant]
                    with self.subTest(fixture=filename, variant=variant):
                        changed = odim_h5.manifest_differences(left, right)
                        for name in set(changed) & before.keys() & after.keys():
                            self.assertDatasetEqual(filename + ":" + name, before[name], after[name])
                        self.assertEqual([], changed, filename)
                        products += 1
                        compared_datasets += len(left["datasets"])
                        compared_attributes += len(left["attributes"])
                        sweeps += len(checked_sweeps.get(variants[0], set()) & checked_sweeps.get(variant, set()))
        if len(variants) == 1:
            print(
                f"Current-build realtime output matched {fingerprints} expected fixture fingerprints. "
                f"Checked encoding and classification metadata on {sweeps} sweeps."
            )
        else:
            print(
                f"Historical realtime parity matched {products} decoded products across {sweeps} sweeps "
                f"({compared_datasets} datasets and {compared_attributes} attributes)."
            )
        print(f"Saved HDF5 outputs in {directory}")

    def checkSpeckRegression(self, variants: tuple[str, ...]):
        chains = 0
        with tempfile.TemporaryDirectory(prefix="matrix-", dir=NATIVE_DIR) as path:
            directories = [Path(path) / variant for variant in variants]
            for directory in directories:
                directory.mkdir(parents=True, exist_ok=True)
                self.runWorker(directory.name, "regression", directory)
            with numpy.load(directories[0] / "matrix.npz") as before:
                self.assertEqual(len(before.files), 344)
                record = {label: array_record(before[label]) for label in before.files}
                self.assertEqual(MASTER["matrix"], digest(record), "master threshold and geometry matrix")
                cases = len({label.rsplit("/", 1)[0] for label in record})
                if len(directories) == 2:
                    with numpy.load(directories[1] / "matrix.npz") as after:
                        self.assertEqual(before.files, after.files)
                        for label in before.files:
                            left, right = before[label], after[label]
                            self.assertEqual((left.shape, left.dtype), (right.shape, right.dtype), label)
                            self.assertEqual(left.tobytes(), right.tobytes(), label)
            records = [json.loads((directory / "regression.json").read_text()) for directory in directories]
            before, *others = records
            self.assertEqual(MASTER["sequence"], digest(before["sequence"]), "master scan independence")
            self.assertEqual(len(before["sequence"]), 48)
            for after in others:
                self.assertEqual(before["sequence"], after["sequence"])
            for filename, count in FIXTURES.items():
                with self.subTest(fixture=filename):
                    chain = before["chains"][filename]
                    self.assertEqual(3 * count, len(chain))
                    self.assertEqual(MASTER["chains"][filename], digest(chain), "master detector chain")
                    for after in others:
                        self.assertEqual(chain, after["chains"][filename])
                    chains += len(chain)
        check = (
            "Current-build regression matched expected outputs" if len(variants) == 1 else "Historical parity confirmed"
        )
        print(f"{check} for {cases} matrix cases, {len(before['sequence'])} interleaved calls and {chains} chains.")


class PyRopoSpeckParityTest(SpeckTestCase):
    def testSpeckFixtureProbabilityFields(self):
        self.checkFixtureProbabilityFields(DETECTORS)

    def testRealtimeFixtureParity(self):
        self.checkRealtimeFixtures(DETECTORS)

    def testNativeFixtureParity(self):
        sweeps = 0
        for filename, count in FIXTURES.items():
            path = FIXTURE_DIR / filename
            nodes, data = odim_h5.read_hdf5(path)
            dbzh = odim_h5.dbzh_paths(nodes)
            for sweep in range(1, count + 1):
                with self.subTest(fixture=filename, sweep=sweep):
                    shape = data[dbzh[sweep]].shape
                    size = int(numpy.prod(shape))
                    before, after = [
                        self.runNative(variant, "parity-odim", path, str(sweep), "-20") for variant in DETECTORS
                    ]
                    label = "%s sweep %d" % (filename, sweep)
                    self.assertGreaterEqual(len(before), size, label + " recursive trace")
                    self.assertGreaterEqual(len(after), size, label + " iterative trace")
                    self.assertDatasetEqual(
                        label + " trace",
                        numpy.frombuffer(before[-size:], dtype=numpy.uint8).reshape(shape),
                        numpy.frombuffer(after[-size:], dtype=numpy.uint8).reshape(shape),
                    )
                    self.assertDatasetEqual(
                        label + " histograms",
                        numpy.frombuffer(before[:-size], dtype="l"),
                        numpy.frombuffer(after[:-size], dtype="l"),
                    )
                    sweeps += 1
        print(f"Historical native traces and histograms matched across {sweeps} sweeps.")

    def testNativeSpeckCasesParity(self):
        self.runNative("recursive", "test")
        self.runNative("recursive", "wide", diagnostic=True)
        before, after = [self.runNative(variant, "parity") for variant in DETECTORS]
        self.assertDatasetEqual(
            "native unit traces and histograms",
            numpy.frombuffer(before, dtype=numpy.uint8),
            numpy.frombuffer(after, dtype=numpy.uint8),
        )

    def testSpeckRegressionParity(self):
        self.checkSpeckRegression(DETECTORS)

    def testSpeckWithReusedGenerator(self):
        self.runWorker("recursive", "reused")

    def testRadarEncodingParity(self):
        checked = []
        for variant in DETECTORS:
            with self.subTest(variant=variant):
                self.runWorker(variant, "encodings")
                checked.append(variant.capitalize())
        if checked:
            print(f"Analytical radar encoding and threshold tests passed for {', '.join(checked)}.")


class PyRopoSpeckTest(SpeckTestCase):
    def testFixtureDigests(self):
        expected = odim_h5.read_checksums(FIXTURE_DIR / "SHA512SUMS")
        actual = {}
        files = datasets = sweeps = 0
        for filename, count in FIXTURES.items():
            path = FIXTURE_DIR / filename
            nodes, data = odim_h5.read_hdf5(path)
            dbzh = odim_h5.dbzh_paths(nodes)
            self.assertEqual(set(range(1, count + 1)), set(dbzh), filename)
            sweeps += len(dbzh)
            actual[filename] = odim_h5.file_sha512(path)
            actual.update(odim_h5.dataset_checksums(path, data))
        self.assertEqual(sorted(expected), sorted(actual), "fixture manifest paths")
        for label, fingerprint in actual.items():
            with self.subTest(dataset=label):
                self.assertEqual(expected[label], fingerprint)
                if label in FIXTURES:
                    files += 1
                else:
                    datasets += 1
        print(
            f"Matched SHA-512 for {files} fixture files and {datasets} datasets. "
            f"Checked DBZH sweep numbering on {sweeps} sweeps."
        )

    def testSpeckFixtureProbabilityFields(self):
        self.checkFixtureProbabilityFields(("iterative",))

    def testRealtimeFixtureExpectedOutput(self):
        self.checkRealtimeFixtures(("iterative",))

    def testNativeSpeckCases(self):
        self.runNative("iterative", "test")
        self.runNative("iterative", "wide", diagnostic=True)

    def testIterativeNativeState(self):
        self.runNative("iterative", "local-state")

    def testPublicSpeckABI(self):
        library = DETECTOR_LIBRARIES["iterative"] / "libbropo.so"
        nm_flags = ["-gU", "-P"] if sys.platform == "darwin" else ["-D", "--defined-only", "-P"]
        symbols = subprocess.check_output(["nm", *nm_flags, library], text=True)
        exported = {
            line.split()[0].removeprefix("_") if sys.platform == "darwin" else line.split()[0]
            for line in symbols.splitlines()
            if line.strip()
        }
        expected = set((FIXTURE_DIR / "SpeckPublicABI.txt").read_text().split())
        self.assertEqual([], sorted(expected - exported), "missing master header-declared exports")

    def testSpeckRegressionExpectedOutput(self):
        self.checkSpeckRegression(("iterative",))

    def testSpeckWithReusedGenerator(self):
        self.runWorker("iterative", "reused")

    @unittest.skipIf(resource is None, "requires POSIX stack limits")
    def testSpeckWithSmallStack(self):
        self.runWorker("iterative", "small-stack")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        variant, mode, *args = sys.argv[2:]
        speck_test_fixtures.detector_library(variant)
        if mode == "probabilities":
            write_probabilities(*map(Path, args))
        elif mode == "realtime":
            write_realtime(*map(Path, args))
        elif mode == "reused":
            check_reused_generator()
        elif mode == "small-stack":
            run_speck_with_small_stack()
        elif mode == "regression":
            write_regression_results(Path(args[0]))
        elif mode == "encodings":
            tests = unittest.defaultTestLoader.loadTestsFromNames(
                [
                    "PyRopoGeneratorTest.PyRopoGeneratorTest.testSpeckPreservesRepresentableRadarEncodings",
                    "PyRopoGeneratorTest.PyRopoGeneratorTest.testSpeckEncodingChangesThresholdQuantization",
                ]
            )
            sys.exit(not unittest.TextTestRunner().run(tests).wasSuccessful())
        else:
            raise ValueError("unknown Speckle worker mode %s" % mode)
    else:
        unittest.main(defaultTest="PyRopoSpeckTest")
