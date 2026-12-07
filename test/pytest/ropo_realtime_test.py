'''
Copyright (C) 2011 Swedish Meteorological and Hydrological Institute, SMHI,

This file is part of bropo.

bropo is free software: you can redistribute it and/or modify
it under the terms of the GNU Lesser General Public License as published by
the Free Software Foundation, either version 3 of the License, or
(at your option) any later version.

bropo is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
GNU Lesser General Public License for more details.

You should have received a copy of the GNU Lesser General Public License
along with bropo.  If not, see <http://www.gnu.org/licenses/>.
------------------------------------------------------------------------*/

bropo realtime tests

@file
@author Anders Henja (Swedish Meteorological and Hydrological Institute, SMHI)
@date 2026-04-01
'''
# SPDX-License-Identifier: LGPL-3.0-or-later
import unittest

import numpy

import _polarscanparam
import _ravefield
import _raveio

import ropo_realtime

class ropo_realtime_test(unittest.TestCase):
  SCAN_FIXTURE = "fixtures/scan_sevil_20100702T113200Z.h5"
  VOLUME_FIXTURE = "fixtures/pvol_rix.h5"
  
  def setUp(self):
    pass
  
  def tearDown(self):
    pass

  def test_generate_preserves_unrelated_fields(self):
    scan = _raveio.open(self.SCAN_FIXTURE).object
    samples = numpy.arange(scan.nrays * scan.nbins, dtype=numpy.uint16).reshape(scan.nrays, scan.nbins)
    parameter = _polarscanparam.new()
    parameter.quantity = "TH"
    parameter.gain, parameter.offset = 0.25, -40.0
    parameter.nodata, parameter.undetect = 65535.0, 7.0
    parameter.setData(samples)
    scan.addParameter(parameter)
    field = _ravefield.new()
    field.addAttribute("how/task", "org.test.unrelated")
    field.addAttribute("how/task_args", "preserve this field")
    field.setData(samples)
    scan.addQualityField(field)

    product = ropo_realtime.generate(scan)
    actual = product.getParameter("TH")
    numpy.testing.assert_array_equal(samples, actual.getData())
    self.assertEqual((0.25, -40.0, 65535.0, 7.0), (actual.gain, actual.offset, actual.nodata, actual.undetect))
    quality = product.getQualityFieldByHowTask("org.test.unrelated")
    numpy.testing.assert_array_equal(samples, quality.getData())
    self.assertEqual("preserve this field", quality.getAttribute("how/task_args"))
    self.assertIsNotNone(product.findQualityFieldByHowTask("fi.fmi.ropo.detector.classification"))

  def test_PadNrays_emitter2_1(self):
    scan = _raveio.open(self.SCAN_FIXTURE).object
    opts = ropo_realtime.options()
    opts.emitter2 = [-10, 2, 3]
    result, gates = ropo_realtime.PadNrays(scan, opts)

    self.assertEqual(4, gates)
    self.assertEqual(scan.nrays + 4 * 2, result.nrays)

  def test_PadNrays_emitter2_2(self):
    scan = _raveio.open(self.SCAN_FIXTURE).object
    opts = ropo_realtime.options()
    opts.emitter2 = [-10, 2, 4]
    result, gates = ropo_realtime.PadNrays(scan, opts)

    self.assertEqual(5, gates)
    self.assertEqual(scan.nrays + 5 * 2, result.nrays)

  def test_UnpadNrays_emitter2_1(self):
    scan = _raveio.open(self.SCAN_FIXTURE).object
    opts = ropo_realtime.options()
    opts.emitter2 = [-10, 2, 3]
    result, gates = ropo_realtime.PadNrays(scan, opts)

    classification = result.getParameter("DBZH").toField()

    restored, classification = ropo_realtime.UnpadNrays(result, classification, gates)
    self.assertEqual(scan.nrays, restored.nrays)
    self.assertEqual(scan.nrays, classification.getData().shape[0])

  def test_UnpadNrays_emitter2_2(self):
    scan = _raveio.open(self.SCAN_FIXTURE).object
    opts = ropo_realtime.options()
    opts.emitter2 = [-10, 2, 4]
    result, gates = ropo_realtime.PadNrays(scan, opts)

    classification = result.getParameter("DBZH").toField()

    restored, classification = ropo_realtime.UnpadNrays(result, classification, gates)
    self.assertEqual(scan.nrays, restored.nrays)
    self.assertEqual(scan.nrays, classification.getData().shape[0])

  def test_PadNrays_padwith_1(self):
    scan = _raveio.open(self.SCAN_FIXTURE).object
    opts = ropo_realtime.options()
    opts.padwidth = "3"
    result, gates = ropo_realtime.PadNrays(scan, opts)

    self.assertEqual(4, gates)
    self.assertEqual(scan.nrays + 4 * 2, result.nrays)

  def test_PadNrays_padwidth_2(self):
    scan = _raveio.open(self.SCAN_FIXTURE).object
    opts = ropo_realtime.options()
    opts.padwidth = "4"
    result, gates = ropo_realtime.PadNrays(scan, opts)

    self.assertEqual(5, gates)
    self.assertEqual(scan.nrays + 5 * 2, result.nrays)

  def test_UnpadNrays_padwidth_1(self):
    scan = _raveio.open(self.SCAN_FIXTURE).object
    opts = ropo_realtime.options()
    opts.padwidth = "3"
    result, gates = ropo_realtime.PadNrays(scan, opts)

    classification = result.getParameter("DBZH").toField()

    restored, classification = ropo_realtime.UnpadNrays(result, classification, gates)
    self.assertEqual(scan.nrays, restored.nrays)
    self.assertEqual(scan.nrays, classification.getData().shape[0])

  def test_UnpadNrays_padwidth_2(self):
    scan = _raveio.open(self.SCAN_FIXTURE).object
    opts = ropo_realtime.options()
    opts.padwidth = "4"
    result, gates = ropo_realtime.PadNrays(scan, opts)

    classification = result.getParameter("DBZH").toField()

    restored, classification = ropo_realtime.UnpadNrays(result, classification, gates)
    self.assertEqual(scan.nrays, restored.nrays)
    self.assertEqual(scan.nrays, classification.getData().shape[0])

  def test_PadNrays_default(self):
    scan = _raveio.open(self.SCAN_FIXTURE).object
    opts = ropo_realtime.options()
    result, gates = ropo_realtime.PadNrays(scan, opts)

    self.assertEqual(4, gates)
    self.assertEqual(scan.nrays + 4 * 2, result.nrays)

  def test_UnpadNrays_default(self):
    scan = _raveio.open(self.SCAN_FIXTURE).object
    opts = ropo_realtime.options()
    result, gates = ropo_realtime.PadNrays(scan, opts)

    classification = result.getParameter("DBZH").toField()

    restored, classification = ropo_realtime.UnpadNrays(result, classification, gates)
    self.assertEqual(scan.nrays, restored.nrays)
    self.assertEqual(scan.nrays, classification.getData().shape[0])
