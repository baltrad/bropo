# SPDX-License-Identifier: LGPL-3.0-or-later

'''
Created on Sep 1, 2011

@author: anders
'''
import os
import unittest

import numpy

import _fmiimage
import _raveio
import _ropogenerator
import _rave
import _polarscanparam
import _polarscan
import _ravefield
import ropo_realtime



class PyRopoGeneratorTest(unittest.TestCase):
  PVOL_TESTFILE="fixtures/pvol_seang_20090501T120000Z.h5"
  SCAN16_TESTFILE="fixtures/sebaa-scan_0_5_20190613.h5"
  PVOL_RIX_TESTFILE="fixtures/pvol_rix.h5"
  
  TEMPORARY_FILE="ropotest_file1.h5"
  TEMPORARY_FILE2="ropotest_file2.h5"
  TEMPORARY_FILE3="ropotest_file3.h5"
  
  def setUp(self):
    if os.path.isfile(self.TEMPORARY_FILE):
      os.unlink(self.TEMPORARY_FILE)
    if os.path.isfile(self.TEMPORARY_FILE2):
      os.unlink(self.TEMPORARY_FILE2)

  def tearDown(self):
    if os.path.isfile(self.TEMPORARY_FILE):
      os.unlink(self.TEMPORARY_FILE)
    if os.path.isfile(self.TEMPORARY_FILE2):
     os.unlink(self.TEMPORARY_FILE2)  

  def testNew(self):
    a = _ropogenerator.new()
    self.assertNotEqual(-1, str(type(a)).find("RopoGeneratorCore"))
    self.assertTrue(None==a.getImage())

  def testNew_withImage(self):
    image = _fmiimage.fromRave(_raveio.open(self.PVOL_TESTFILE).object.getScan(0), "DBZH")
    a = _ropogenerator.new(image)
    self.assertNotEqual(-1, str(type(a)).find("RopoGeneratorCore"))
    self.assertTrue(image==a.getImage())
  
  def testSetImage(self):
    volume = _raveio.open(self.PVOL_TESTFILE).object
    image = _fmiimage.fromRave(volume.getScan(0), "DBZH")
    image2 = _fmiimage.fromRave(volume.getScan(1), "DBZH")
    a = _ropogenerator.new()
    a.setImage(image)
    self.assertTrue(image==a.getImage())
    a.setImage(image2)
    self.assertTrue(image2==a.getImage())

  def testThreshold(self):
    a = _raveio.open(self.PVOL_RIX_TESTFILE).object.getScan(0)
    b = _ropogenerator.new(_fmiimage.fromRave(a, "DBZH"))
    b.threshold(80)

  def testSpeck(self):
    a = _raveio.open(self.PVOL_RIX_TESTFILE).object.getScan(0)
    b = _ropogenerator.new(_fmiimage.fromRave(a, "DBZH"))
    b.speck(-20, 5)

  def testSpeck_recursive_reference(self):
    a = _raveio.open(self.PVOL_RIX_TESTFILE).object.getScan(0)
    b = _ropogenerator.new(_fmiimage.fromRave(a, "DBZH"))
    b.speck(-20, 5)

    # reference values from the original recursive implementation
    probability = b.getProbabilityField(0).toRaveField(1).getData()
    numpy.testing.assert_array_equal(
      [[0, 0, 0, 0],
       [183, 183, 0, 0],
       [0, 0, 0, 5]],
      probability[29:32, 67:71]
    )

    restored = b.restore(128).toPolarScan().getParameter("DBZH").getData()
    numpy.testing.assert_array_equal(
      [[17, 19, 21, 23],
       [0, 0, 18, 17],

       [15, 0, 22, 31]],
      restored[29:32, 67:71]
    )

  @staticmethod
  def _speckInput(data, dtype=numpy.uint8, metadata=(0.5, -32.0, 255.0, 0.0)):
    parameter = _polarscanparam.new()
    parameter.quantity = "DBZH"
    parameter.gain, parameter.offset, parameter.nodata, parameter.undetect = metadata
    parameter.setData(numpy.asarray(data, dtype=dtype))
    scan = _polarscan.new()
    scan.addParameter(parameter)
    return scan, _fmiimage.fromRave(scan, "DBZH")

  def testSpeckConnectedComponents(self):
    # Only edge-sharing gates connect. The segment score is propagated
    # unchanged to its gates. For maxA=5, areas 1, 5, 6, 7 and 8 yield
    # stored probabilities 213, 128, 116, 107 and 99 respectively.
    cases = (
      ("empty", [[0, 0], [0, 0]], [[0, 0], [0, 0]]),
      ("single gate", [[200]], [[213]]),
      ("solid", [[200, 200, 200], [200, 200, 200]], [[116, 116, 116], [116, 116, 116]]),
      ("checkerboard", [[200, 0, 200], [0, 200, 0], [200, 0, 200]],
       [[213, 0, 213], [0, 213, 0], [213, 0, 213]]),
      ("diagonal", [[200, 0, 0], [0, 200, 0], [0, 0, 200]],
       [[213, 0, 0], [0, 213, 0], [0, 0, 213]]),
      ("winding", [[200, 200, 200], [0, 0, 200], [200, 200, 200]],
       [[107, 107, 107], [0, 0, 107], [107, 107, 107]]),
      ("branching", [[0, 200, 0], [200, 200, 200], [0, 200, 0]],
       [[0, 128, 0], [128, 128, 128], [0, 128, 0]]),
      ("ring", [[200, 200, 200], [200, 0, 200], [200, 200, 200]],
       [[99, 99, 99], [99, 0, 99], [99, 99, 99]]),
      ("separate ray ends", [[0, 0, 200], [200, 0, 0]], [[0, 0, 213], [213, 0, 0]]),
      ("four corners", [[200, 0, 0, 200], [0, 0, 0, 0], [200, 0, 0, 200]],
       [[213, 0, 0, 213], [0, 0, 0, 0], [213, 0, 0, 213]]),
    )
    generator = _ropogenerator.new()
    # Reuse the generator across different shapes and return to the first scan.
    for name, data, expected in (*cases, cases[0]):
      with self.subTest(shape=name):
        _, image = self._speckInput(data)
        generator.setImage(image)
        self.assertEqual(0, generator.getProbabilityFieldCount())
        generator.speck(-20, 5)
        self.assertEqual(1, generator.getProbabilityFieldCount())
        actual = generator.getProbabilityField(0).toRaveField(1).getData()
        numpy.testing.assert_array_equal(expected, actual)

  def testSpeckReflectivityThreshold(self):
    # At -20 dBZ, raw 24 qualifies. With this encoding the detector
    # sees undetect (0) below the threshold and nodata (255) above it.
    data = numpy.array([[0, 23, 24, 25, 0, 255]], dtype=numpy.uint8)
    expected = numpy.array([[0, 0, 183, 183, 0, 213]], dtype=numpy.uint8)
    for scan_data, scores in ((data, expected), (data.T, expected.T)):
      with self.subTest(shape=scan_data.shape):
        _, image = self._speckInput(scan_data)
        generator = _ropogenerator.new(image).speck(-20, 5)
        numpy.testing.assert_array_equal(scores, generator.getProbabilityField(0).toRaveField(1).getData())

  def testSpeckPreservesRepresentableRadarEncodings(self):
    # The same reflectivities use different gain, offset and sentinel values.
    # The uint32 case includes an unaffected value above INT32_MAX.
    encodings = (
      (numpy.uint8, 0.5, -32.0, 255.0, 0.0),
      (numpy.int8, 0.5, -32.0, 127.0, 0.0),
      (numpy.int16, 0.25, -16.0, -32768.0, -32767.0),
      (numpy.uint16, 0.25, -64.0, 65535.0, 65534.0),
      (numpy.int32, 2.0**-23, -32.0, -2147483648.0, -2147483647.0),
      (numpy.uint32, 2.0**-27, -32.0, 4294967295.0, 4294967294.0),
      (numpy.float32, 0.25, -64.125, 1001.0, 1000.0),
      (numpy.float64, 0.125, -16.03125, -1001.0, -1000.0),
    )
    # At -20 dBZ the size-two and nodata components qualify. A component
    # of six gates scores 116, so a restoration cutoff of 128 keeps it.
    for dtype, gain, offset, nodata, undetect in encodings:
      with self.subTest(dtype=dtype.__name__):
        low, at, above, high = ((dbz - offset) / gain for dbz in (-20.5, -20.0, -19.5, -12.0))
        data = numpy.array([[undetect, low, at, above, undetect, nodata, undetect] + [high] * 6], dtype=dtype)
        metadata = (gain, offset, nodata, undetect)
        scan, image = self._speckInput(data, dtype, metadata)
        nodata_code = 127 if dtype == numpy.int8 else 255
        numpy.testing.assert_array_equal(
          [[0, 23, 24, 25, 0, nodata_code, 0] + [40] * 6], image.toRaveField(1).getData()
        )
        original = [image.getOriginalValue(bin_index, 0) for bin_index in range(data.shape[1])]
        numpy.testing.assert_array_equal(data[0], original)
        generator = _ropogenerator.new(image).speck(-20, 5)
        classification = generator.classify().classification.toRaveField(1)
        self.assertEqual("fi.fmi.ropo.detector.classification", classification.getAttribute("how/task"))
        self.assertEqual("SPECK: -20,5", classification.getAttribute("how/task_args"))
        scores = classification.getData()
        self.assertEqual(numpy.uint8, scores.dtype)
        numpy.testing.assert_array_equal([[0, 0, 183, 183, 0, 213, 0] + [116] * 6], scores)
        # After flagged gates are erased, restore2 finds only the low gate
        # near bins 2 and 3, and only the high gate near bin 5.
        for restore, replacements in ((generator.restore, undetect), (generator.restore2, (low, low, high))):
          with self.subTest(operation=restore.__name__):
            restored = restore(128).toPolarScan().getParameter("DBZH")
            restored_data = restored.getData()
            expected = data.copy()
            expected[0, [2, 3, 5]] = replacements
            self.assertEqual(data.dtype, restored_data.dtype)
            self.assertEqual(metadata, (restored.gain, restored.offset, restored.nodata, restored.undetect))
            numpy.testing.assert_array_equal(expected, restored_data)
        numpy.testing.assert_array_equal(data, scan.getParameter("DBZH").getData())

  def testSpeckEncodingChangesThresholdQuantization(self):
    # Both inputs represent -20.25 and -19.5 dBZ. The byte encoding truncates
    # the -20 dBZ cutoff to 16. The wider encoding maps to FMI 23 and 25,
    # with a cutoff of 24. This quantization precedes Speck traversal.
    for dtype, fmi, scores in ((numpy.uint8, [16, 17], [183, 183]), (numpy.int16, [23, 25], [0, 213])):
      with self.subTest(dtype=dtype):
        _, image = self._speckInput([[16, 17]], dtype, (0.75, -32.25, 255.0, 0.0))
        numpy.testing.assert_array_equal([fmi], image.toRaveField(1).getData())
        generator = _ropogenerator.new(image).speck(-20, 5)
        numpy.testing.assert_array_equal([scores], generator.getProbabilityField(0).toRaveField(1).getData())

  def testSpeckAreaClassificationAndRestore(self):
    # Three independent components of sizes maxA-1, maxA and maxA+1.
    data = [[23] + [200] * 4 + [0] + [200] * 5 + [0] + [200] * 6]
    expected = [[0] + [142] * 4 + [0] + [128] * 5 + [0] + [116] * 6]
    scan, image = self._speckInput(data)
    generator = _ropogenerator.new(image).speck(-20, 5)
    probability = generator.getProbabilityField(0).toRaveField(1)
    numpy.testing.assert_array_equal(expected, probability.getData())
    self.assertEqual("fi.fmi.ropo.detector", probability.getAttribute("how/task"))
    self.assertEqual("SPECK: -20,5", probability.getAttribute("how/task_args"))
    classification = generator.classify().classification.toRaveField(1)
    numpy.testing.assert_array_equal(expected, classification.getData())
    self.assertEqual("fi.fmi.ropo.detector.classification", classification.getAttribute("how/task"))
    self.assertEqual("SPECK: -20,5", classification.getAttribute("how/task_args"))
    self.assertEqual(-1.0 / 255.0, classification.getAttribute("what/gain"))
    self.assertEqual(1.0, classification.getAttribute("what/offset"))

    restored = generator.restore(128).toPolarScan().getParameter("DBZH")
    numpy.testing.assert_array_equal([[23] + [0] * 11 + [200] * 6], restored.getData())
    self.assertEqual((0.5, -32.0, 0.0, 255.0), (restored.gain, restored.offset, restored.undetect, restored.nodata))
    numpy.testing.assert_array_equal(data, scan.getParameter("DBZH").getData())

  def testSpeck_largeScan(self):
    shape = (360, 8274)  # ODIM data arrays are indexed by ray, then bin.
    scan, image = self._speckInput(numpy.full(shape, 200, dtype=numpy.uint8))
    generator = _ropogenerator.new(image).speck(-20, 5)
    probability = generator.getProbabilityField(0).toRaveField(1).getData()
    self.assertEqual(shape, probability.shape)
    self.assertEqual(numpy.uint8, probability.dtype)
    # A single large component saturates at area 250, giving 5 after
    # the Speck probability mapping with half-width 5.
    self.assertTrue(numpy.all(probability == 5))
    self.assertTrue(numpy.all(scan.getParameter("DBZH").getData() == 200))

    # Reuse the generator with a small image after the large component.
    _, small = self._speckInput([[200, 0, 200]])
    generator.setImage(small)
    self.assertEqual(0, generator.getProbabilityFieldCount())
    classification = generator.speck(-20, 5).classify().classification.toRaveField(1)
    numpy.testing.assert_array_equal([[213, 0, 213]], classification.getData())
    restored = generator.restore(128).toPolarScan().getParameter("DBZH").getData()
    numpy.testing.assert_array_equal([[0, 0, 0]], restored)

  def testSpeck_differentUndetect_restore(self):
    a = _raveio.open(self.PVOL_RIX_TESTFILE).object.getScan(0)
    a.getParameter("DBZH").undetect = 254.0
    b = _ropogenerator.new(_fmiimage.fromRave(a, "DBZH"))
    c=b.speck(-20, 5).restore(50).toPolarScan().getParameter("DBZH")
    self.assertAlmostEqual(254.0, c.undetect, 4)

  def testSpeckNormOldv2(self):
    _, image = self._speckInput([[200] + [0] * 6 + [200]])
    generator = _ropogenerator.new(image).speckNormOld(-20, 5, 5)
    probability = generator.getProbabilityField(0).toRaveField(1)
    # Identical singleton areas are weighted by 1 at bin 0 and by 4 at bin 7.
    numpy.testing.assert_array_equal([[213] + [0] * 6 + [142]], probability.getData())
    self.assertEqual("SPECKNORMOLD: -20,5,5", probability.getAttribute("how/task_args"))

  def testSpeckNormOld(self):
    a = _raveio.open(self.PVOL_RIX_TESTFILE).object.getScan(0)
    b = _ropogenerator.new(_fmiimage.fromRave(a, "DBZH"))
    b.speckNormOld(-20, 5, 16)

  def testEmitter(self):
    a = _raveio.open(self.PVOL_RIX_TESTFILE).object.getScan(0)
    b = _ropogenerator.new(_fmiimage.fromRave(a, "DBZH"))
    b.emitter(-10, 4)

  def testEmitter2(self):
    a = _raveio.open(self.PVOL_RIX_TESTFILE).object.getScan(0)
    b = _ropogenerator.new(_fmiimage.fromRave(a, "DBZH"))
    b.emitter2(-10, 4, 2)
    
  def testClutter(self):
    a = _raveio.open(self.PVOL_RIX_TESTFILE).object.getScan(0)
    b = _ropogenerator.new(_fmiimage.fromRave(a, "DBZH"))
    b.clutter(-5, 5)

  def testClutter_part_2(self):
    a = _raveio.open(self.PVOL_RIX_TESTFILE).object.getScan(0)
    for compactness in (5, 60):
      with self.subTest(compactness=compactness):
        b = _ropogenerator.new(_fmiimage.fromRave(a, "DBZH"))
        b.clutter(-5, compactness)

  def testClutter2(self):
    a = _raveio.open(self.PVOL_RIX_TESTFILE).object.getScan(0)
    b = _ropogenerator.new(_fmiimage.fromRave(a, "DBZH"))
    b.clutter2(-5, 60)

  def testClutterComponentResponses(self):
    data = [
      [0, 0, 0, 0, 0, 0, 0],
      [0, 200, 200, 200, 0, 200, 0],
      [0, 200, 0, 200, 0, 0, 0],
      [0, 200, 200, 200, 0, 0, 0],
      [0, 0, 0, 0, 0, 0, 0],
    ]
    for detector, limit, ring, single in (("clutter", 5, 64, 36), ("clutter2", 60, 140, 136)):
      with self.subTest(detector=detector):
        _, image = self._speckInput(data)
        generator = getattr(_ropogenerator.new(image), detector)(-5, limit)
        field = generator.getProbabilityField(0).toRaveField(1)
        self.assertEqual(f"{detector.upper()}: -5,{limit}", field.getAttribute("how/task_args"))
        expected = [
          [0, 0, 0, 0, 0, 0, 0],
          [0, ring, ring, ring, 0, single, 0],
          [0, ring, 0, ring, 0, 0, 0],
          [0, ring, ring, ring, 0, 0, 0],
          [0, 0, 0, 0, 0, 0, 0],
        ]
        numpy.testing.assert_array_equal(expected, field.getData())

  def testSoftcut(self):
    a = _raveio.open(self.PVOL_RIX_TESTFILE).object.getScan(0)
    b = _ropogenerator.new(_fmiimage.fromRave(a, "DBZH"))
    b.softcut(-10, 250, 100)

  def testBiomet(self):
    a = _raveio.open(self.PVOL_RIX_TESTFILE).object.getScan(0)
    b = _ropogenerator.new(_fmiimage.fromRave(a, "DBZH"))
    b.biomet(-10, 5, 5000, 1)

  def testShip(self):
    a = _raveio.open(self.PVOL_RIX_TESTFILE).object.getScan(0)
    b = _ropogenerator.new(_fmiimage.fromRave(a, "DBZH"))
    b.ship(15, 8)

  def testSun(self):
    a = _raveio.open(self.PVOL_RIX_TESTFILE).object.getScan(0)
    b = _ropogenerator.new(_fmiimage.fromRave(a, "DBZH"))
    b.sun(-10, 32, 3)

  def testSun2(self):
    a = _raveio.open(self.PVOL_RIX_TESTFILE).object.getScan(0)
    b = _ropogenerator.new(_fmiimage.fromRave(a, "DBZH"))
    b.sun2(-10, 32, 3, 45, 2)

  def testRestore2(self):
    a = _raveio.open(self.PVOL_RIX_TESTFILE).object.getScan(0)
    b = _ropogenerator.new(_fmiimage.fromRave(a, "DBZH"))
    b.sun2(-10, 32, 3, 45, 2).restore2(50)

  def testChaining_speckEmitterEmitter2Clutter(self):
    a = _raveio.open(self.PVOL_RIX_TESTFILE).object.getScan(0)
    b = _ropogenerator.new(_fmiimage.fromRave(a, "DBZH"))
    b.speck(-20, 5).emitter(-10,4).emitter2(-10,4,2).clutter(-5,5)

  def testClassify(self):
    a = _raveio.open(self.PVOL_RIX_TESTFILE).object.getScan(0)
    b = _ropogenerator.new(_fmiimage.fromRave(a, "DBZH"))
    b.speck(-20, 5).emitter(3,6).classify()
    
    self.assertEqual("fi.fmi.ropo.detector.classification", b.classification.getAttribute("how/task"))
    self.assertTrue(b.classification.getAttribute("how/task_args").find("SPECK:") >= 0)
    self.assertTrue(b.classification.getAttribute("how/task_args").find("EMITTER:") >= 0)

    self.assertEqual("fi.fmi.ropo.detector.classification_marker", b.markers.getAttribute("how/task"))
    self.assertTrue(b.markers.getAttribute("how/task_args").find("SPECK:") >= 0)
    self.assertTrue(b.markers.getAttribute("how/task_args").find("EMITTER:") >= 0)

  def testClassify_reclassification(self):
    a = _raveio.open(self.PVOL_RIX_TESTFILE).object.getScan(0)
    b = _ropogenerator.new(_fmiimage.fromRave(a, "DBZH"))
    b.speck(-20, 5).emitter(3,6).classify()
    
    self.assertEqual("fi.fmi.ropo.detector.classification", b.classification.getAttribute("how/task"))
    self.assertTrue(b.classification.getAttribute("how/task_args").find("SPECK:") >= 0)
    self.assertTrue(b.classification.getAttribute("how/task_args").find("EMITTER:") >= 0)

    self.assertEqual("fi.fmi.ropo.detector.classification_marker", b.markers.getAttribute("how/task"))
    self.assertTrue(b.markers.getAttribute("how/task_args").find("SPECK:") >= 0)
    self.assertTrue(b.markers.getAttribute("how/task_args").find("EMITTER:") >= 0)

    b.clutter(-5, 5).classify()
    self.assertEqual("fi.fmi.ropo.detector.classification", b.classification.getAttribute("how/task"))
    self.assertTrue(b.classification.getAttribute("how/task_args").find("SPECK:") >= 0)
    self.assertTrue(b.classification.getAttribute("how/task_args").find("EMITTER:") >= 0)
    self.assertTrue(b.classification.getAttribute("how/task_args").find("CLUTTER:") >= 0)

  def testDeclassify(self):
    a = _raveio.open(self.PVOL_RIX_TESTFILE).object.getScan(0)
    b = _ropogenerator.new(_fmiimage.fromRave(a, "DBZH"))
    b.speck(-20, 5).emitter(3,6).classify().declassify()
    
    self.assertEqual(0, b.getProbabilityFieldCount())
    self.assertEqual("fi.fmi.ropo.detector.classification", b.classification.getAttribute("how/task"))
    self.assertTrue(b.classification.getAttribute("how/task_args").find("SPECK:") == -1)
    self.assertTrue(b.classification.getAttribute("how/task_args").find("EMITTER:") == -1)

    self.assertEqual("fi.fmi.ropo.detector.classification_marker", b.markers.getAttribute("how/task"))
    self.assertTrue(b.markers.getAttribute("how/task_args").find("SPECK:") == -1)
    self.assertTrue(b.markers.getAttribute("how/task_args").find("EMITTER:") == -1)

  def testGenerator_generateClassification(self):
    a = _raveio.open(self.PVOL_RIX_TESTFILE).object.getScan(0)
    b = _ropogenerator.new(_fmiimage.fromRave(a, "DBZH"))

    b.speck(-20, 5)
    b.emitter(3, 6)
    b.classify()
    c = b.classification

    output = _raveio.new()
    output.object = c.toPolarScan("DBZH")
    output.filename = self.TEMPORARY_FILE
    output.save()
 
  def testGeneratorSequence_generateClassification(self):
    a = _raveio.open(self.PVOL_RIX_TESTFILE).object.getScan(0)
    b = _ropogenerator.new(_fmiimage.fromRave(a, "DBZH"))

    c = b.speck(-20, 5).emitter(3, 6).classify().classification

    output = _raveio.new()
    output.object = c.toPolarScan("DBZH")
    output.filename = self.TEMPORARY_FILE
    output.save()

  def testGeneratorSequence_fullExample(self):
    a = _raveio.open(self.PVOL_RIX_TESTFILE).object.getScan(0)
    b = _ropogenerator.new(_fmiimage.fromRave(a, "DBZH"))

    b.speck(-20, 5).speckNormOld(-20,5,16).emitter(-20, 4).emitter2(-10,4,2)

    classification = b.classify().classification.toRaveField()
    restored = b.restore(50).toRaveField()
    
    a.addQualityField(classification)
    a.addQualityField(restored)
    
    output = _raveio.new()
    output.object = a
    output.filename = self.TEMPORARY_FILE

    self.exportFile(output);

  def testRestoreSelf(self):
    a = _raveio.open(self.PVOL_RIX_TESTFILE).object.getScan(0)
    b = _ropogenerator.new(_fmiimage.fromRave(a, "DBZH"))
    oldimg = b.getImage()
    b.speck(-20, 5).restoreSelf(50)
    result = b.getImage()
    self.assertTrue(result != oldimg)
    self.assertEqual("fi.fmi.ropo.restore", result.getAttribute("how/task"))
    self.assertTrue(result.getAttribute("how/task_args").find("SPECK:") >= 0)

  def testGetProbabilityFieldCount(self):
    a = _raveio.open(self.PVOL_RIX_TESTFILE).object.getScan(0)
    b = _ropogenerator.new(_fmiimage.fromRave(a, "DBZH"))

    self.assertEqual(0, b.getProbabilityFieldCount())
    b.speck(-20, 5).emitter(-20, 4)
    self.assertEqual(2, b.getProbabilityFieldCount())
    c = b.getProbabilityField(0)
    d = b.getProbabilityField(1)
    self.assertTrue(c.getAttribute("how/task_args").find("SPECK:") >= 0)
    self.assertTrue(c.getAttribute("how/task_args").find("EMITTER:") == -1)
    self.assertTrue(d.getAttribute("how/task_args").find("EMITTER:") >= 0)
    self.assertTrue(d.getAttribute("how/task_args").find("SPECK:") == -1)

  def testPadding(self):
      import numpy

      scan = _polarscan.new()
      dbzh = _polarscanparam.new()
      dbzh.quantity = "DBZH"
      l = []
      for i in range(360):
          l.append([i,i,i])

      data = numpy.array(l).astype(numpy.uint16)
      dbzh.setData(data)
      scan.addParameter(dbzh)
      dbzh.quantity = "TH"
      scan.addParameter(dbzh)

      options = ropo_realtime.options()
      options.emitter2 = (-10, 3, 3)  # default

      newscan, gates = ropo_realtime.PadNrays(scan, options)
      newdata = newscan.getParameter("DBZH").getData()

      # Test data wrapping       
      self.assertEqual(newdata[:4].tolist(), data[356:,].tolist())
      self.assertEqual(newdata[364:,].tolist(), data[:4,].tolist())

      classification = _ravefield.new()
      classification.setData(newdata)    # bogus probability of anomaly array
      unwrapped, classification = ropo_realtime.UnpadNrays(newscan, classification, gates)

      # Test data unwrapping
      self.assertEqual(unwrapped.getParameter("DBZH").getData().tolist(), 
                        data.tolist())

  def testSpeck_16bit(self):
    a = _raveio.open(self.SCAN16_TESTFILE).object
    b = _ropogenerator.new(_fmiimage.fromRave(a, "DBZH"))
    c = b.speck(-30,12).restore(108).toRaveField().getData()
    self.assertEqual(numpy.int16, c.dtype)

  def XtestChainCompare_8bit_and_16bit_Restore(self):
    a = _raveio.open(self.PVOL_RIX_TESTFILE).object.getScan(0)
    b = _ropogenerator.new(_fmiimage.fromRave(a, "DBZH"))
    result8bit = b.speckNormOld(-20,24,8).emitter2(-30,3,3).softcut(5,170,180).ship(20,8).speck(-30,12).restore(108).toPolarScan().getParameter("DBZH").getData()
    
    # Adjust the 8 bit data to be 16 bit instead
    p = a.getParameter("DBZH")
    d = p.getData().astype(numpy.int16)
    p.setData(d)
    p.undetect = 0.0
    p.nodata = 255.0
    a.addParameter(p)
    
    b = _ropogenerator.new(_fmiimage.fromRave(a, "DBZH"))
    result16bit = b.speckNormOld(-20,24,8).emitter2(-30,3,3).softcut(5,170,180).ship(20,8).speck(-30,12).restore(108).toPolarScan().getParameter("DBZH").getData()
    
    self.assertEqual(numpy.int16, result16bit.dtype) # Result should be same type as when created
    
    result16bit=result16bit.astype(numpy.uint8)
    
    self.assertTrue(numpy.array_equal(result8bit.astype(numpy.int16),result16bit.astype(numpy.int16)))

  def XtestChainCompare_8bit_and_16bit_Restore2(self):
    a = _raveio.open(self.PVOL_RIX_TESTFILE).object.getScan(0)
    b = _ropogenerator.new(_fmiimage.fromRave(a, "DBZH"))
    result8bit = b.speckNormOld(-20,24,8).emitter2(-30,3,3).softcut(5,170,180).ship(20,8).speck(-30,12).restore2(108).toPolarScan().getParameter("DBZH").getData()
    
    # Adjust the 8 bit data to be 16 bit instead
    p = a.getParameter("DBZH")
    d = p.getData().astype(numpy.int16)
    p.setData(d)
    p.undetect = 0.0
    p.nodata = 255.0
    a.addParameter(p)
    
    b = _ropogenerator.new(_fmiimage.fromRave(a, "DBZH"))
    result16bit = b.speckNormOld(-20,24,8).emitter2(-30,3,3).softcut(5,170,180).ship(20,8).speck(-30,12).restore2(108).toPolarScan().getParameter("DBZH").getData()
    
    self.assertEqual(numpy.int16, result16bit.dtype) # Result should be same type as when created
    
    #result16bit=result16bit.astype(numpy.uint8)
    
    # Averaging might be different since the procedure is different for determining mean. atol means that avg different should be max 3
    # Verifications is done as absolute(a - b) <= (atol + rtol * absolute(b)) which means that this verifies that
    # abs(8bit - 16bit) is < 3
    self.assertTrue(numpy.allclose(result8bit.astype(numpy.int16), result16bit, atol=3.0, rtol=0.0)) # If not having values in short range, there might be wrap around. E.g. -1 => 255 which is out of range 3

  def XtestChainCompare_8bit_and_32bit_Restore(self):
    a = _raveio.open(self.PVOL_RIX_TESTFILE).object.getScan(0)
    b = _ropogenerator.new(_fmiimage.fromRave(a, "DBZH"))
    result8bit = b.speckNormOld(-20,24,8).emitter2(-30,3,3).softcut(5,170,180).ship(20,8).speck(-30,12).restore(108).toPolarScan().getParameter("DBZH").getData()
    
    # Adjust the 8 bit data to be 16 bit instead
    p = a.getParameter("DBZH")
    d = p.getData().astype(numpy.int32)
    p.setData(d)
    p.undetect = 0.0
    p.nodata = 255.0
    a.addParameter(p)
    
    b = _ropogenerator.new(_fmiimage.fromRave(a, "DBZH"))
    result32bit = b.speckNormOld(-20,24,8).emitter2(-30,3,3).softcut(5,170,180).ship(20,8).speck(-30,12).restore(108).toPolarScan().getParameter("DBZH").getData()
    
    self.assertEqual(numpy.int32, result32bit.dtype) # Result should be same type as when created
    
    result32bit=result32bit.astype(numpy.uint8)
    
    self.assertTrue(numpy.array_equal(result8bit.astype(numpy.int32),result32bit.astype(numpy.int32)))
  
  def testCompare_8bit_and_16bit_Classification(self):
    a = _raveio.open(self.PVOL_RIX_TESTFILE).object.getScan(0)
    b = _ropogenerator.new(_fmiimage.fromRave(a, "DBZH"))
    result8bit = b.speckNormOld(-20,24,8).classify().classification.toRaveField().getData()
    
    self.assertEqual(numpy.uint8, result8bit.dtype)
    
    a = _raveio.open(self.PVOL_RIX_TESTFILE).object.getScan(0)
    # Adjust the 8 bit data to be 16 bit instead
    p = a.getParameter("DBZH")
    p.setData(p.getData().astype(numpy.int16))
    c = _ropogenerator.new(_fmiimage.fromRave(a, "DBZH"))

    result16bit = c.speckNormOld(-20,24,8).classify().classification.toRaveField().getData()
    self.assertEqual(numpy.uint8, result16bit.dtype)

    self.assertTrue(numpy.array_equal(result8bit,result16bit))
  
  # Simple way to ensure that a file is exported properly
  #
  def exportFile(self, object):
    if os.path.isfile(object.filename):
      os.unlink(object.filename)
    object.save()


if __name__ == "__main__":
  #import sys;sys.argv = ['', 'Test.testName']
  unittest.main()
