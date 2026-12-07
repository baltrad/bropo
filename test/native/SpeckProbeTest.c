/* --------------------------------------------------------------------
Copyright (C) 2026 Swedish Meteorological and Hydrological Institute, SMHI,

This file is part of bRopo.

bRopo is free software: you can redistribute it and/or modify
it under the terms of the GNU Lesser General Public License as published by
the Free Software Foundation, either version 3 of the License, or
(at your option) any later version.

bRopo is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
GNU Lesser General Public License for more details.

You should have received a copy of the GNU Lesser General Public License
along with bRopo.  If not, see <http://www.gnu.org/licenses/>.
------------------------------------------------------------------------*/
/* SPDX-License-Identifier: LGPL-3.0-or-later */
/**
 *
 * @file
 * @author  (Swedish Meteorological and Hydrological Institute, SMHI)
 * @date 2026
 */

#include <limits.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "fmi_image.h"
#include "fmi_image_filter_speck.h"
#include "fmi_image_histogram.h"
#ifdef SPECK_TEST_ODIM
#include "rave_fmi_image.h"
#include "rave_io.h"
#endif

static void check(int condition, const char *message)
{
  if (!condition) {
    fprintf(stderr, "%s\n", message);
    exit(EXIT_FAILURE);
  }
}

static void make_image(FmiImage *image, int width, int height)
{
  init_new_image(image);
  image->width = width;
  image->height = height;
  image->channels = 1;
  initialize_image(image);
  check(image->area == 0 || (image->array && image->original), "image allocation failed");
}

static int callback_count;
static int scaling_count;

static int check_histogram(Histogram histogram)
{
  callback_count++;
  switch (histogram[HIST_MIN]) {
  case 15:
    check(histogram[15] == 1 && histogram[40] == 1 && histogram[60] == 1,
          "source intensity bins differ");
    check(histogram[HIST_AREA] == 3 && histogram[HIST_MAX] == 60, "L-shaped component differs");
    check(histogram[HIST_SIZE] == 8 && histogram[HIST_PERIMx3] == 24, "boundary count differs");
    check(histogram[HIST_SUM_I] == 3 && histogram[HIST_SUM_J] == 5 &&
          histogram[HIST_SUM_II] == 9 && histogram[HIST_SUM_JJ] == 11 &&
          histogram[HIST_SUM_IJ] == 3, "boundary moments differ");
    return -50;
  case 90:
    check(histogram[HIST_AREA] == 1 && histogram[HIST_SIZE] == 4,
          "diagonal pixels must be separate components");
    return 111;
  case 120:
    check(histogram[HIST_AREA] == 1 && histogram[HIST_SIZE] == 4,
          "isolated corner has the wrong area or boundary");
    return 300;
  default:
    check(0, "unexpected histogram");
    return 0;
  }
}

static int add_scaling_parameter(int parameter, int attribute)
{
  scaling_count++;
  return parameter + attribute;
}

static void test_speck_attributes(void)
{
  const Byte domain_data[] = {2, 0, 2, 2, 2, 0, 0, 0, 2};
  const Byte source_data[] = {15, 54, 90, 40, 60, 70, 80, 90, 120};
  const Byte expected[] = {1, 0, 123, 1, 1, 0, 0, 0, 250};
  FmiImage domain, source, trace;
  make_image(&domain, 3, 3);
  make_image(&source, 3, 3);
  init_new_image(&trace);
  memcpy(domain.array, domain_data, sizeof(domain_data));
  memcpy(source.array, source_data, sizeof(source_data));
  histogram_scaling_parameter = 12;
  histogram_scaling_function = add_scaling_parameter;
  Binaryprobe(&domain, &source, &trace, check_histogram, 2);
  histogram_scaling_function = NULL;
  check(callback_count == 3 && scaling_count == 3, "expected one histogram and scaling call per component");
  check(trace.width == 3 && trace.height == 3, "trace geometry differs");
  check(memcmp(expected, trace.array, sizeof(expected)) == 0, "speck attributes differ");
  check(memcmp(source_data, source.array, sizeof(source_data)) == 0, "source image changed");
  check(memcmp(domain_data, domain.array, sizeof(domain_data)) == 0, "domain image changed");
  reset_image(&trace);
  reset_image(&source);
  reset_image(&domain);
}

static void test_empty_geometry(void)
{
  const int sizes[][2] = {{0, 0}, {0, 3}, {3, 0}};
  size_t i;
  for (i = 0; i < sizeof(sizes) / sizeof(*sizes); ++i) {
    FmiImage source, trace;
    make_image(&source, sizes[i][0], sizes[i][1]);
    init_new_image(&trace);
    callback_count = 0;
    detect_specks(&source, &trace, 0, check_histogram);
    check(trace.width == source.width && trace.height == source.height && callback_count == 0,
          "empty geometry differs");
    reset_image(&trace);
    reset_image(&source);
  }
}

/* Exercise the private bounds check through the diagnostic entry point. */
static void test_coordinate_bounds(void)
{
  const int width = 5, height = 3;
  const int cases[][3] = {
    {0, 0, 1}, {4, 0, 1}, {0, 2, 1}, {4, 2, 1}, {2, 1, 1},
    {-1, 1, 0}, {5, 1, 0}, {2, -1, 0}, {2, 3, 0},
    {-1, -1, 0}, {5, 3, 0},
    {INT_MIN, 1, 0}, {INT_MAX, 1, 0},
    {2, INT_MIN, 0}, {2, INT_MAX, 0}
  };
  FmiImage target, trace;
  size_t k;
  int p;

  make_image(&target, width, height);
  make_image(&trace, width, height);
  for (k = 0; k < sizeof(cases) / sizeof(*cases); ++k) {
    int i = cases[k][0], j = cases[k][1], valid = cases[k][2];
    int seed = valid ? j * width + i : -1;
    memset(target.array, 77, target.area);
    memset(trace.array, valid ? 255 : 0, trace.area);
    if (valid) {
      trace.array[seed] = 0;
    }

    test_rotation(&target, &trace, i, j, 257);

    for (p = 0; p < target.area; ++p) {
      check(target.array[p] == (p == seed ? 1 : 77),
            "coordinate bounds: unexpected target change");
      check(trace.array[p] == (p == seed ? 10 + ROT_CODE(i, j) : (valid ? 255 : 0)),
            "coordinate bounds: unexpected trace change");
    }
  }
  reset_image(&trace);
  reset_image(&target);
}

static int check_seam_histogram(Histogram histogram)
{
  ++callback_count;
  check(histogram[HIST_AREA] == 1 && histogram[200] == 1,
        "row seam: separate gates were joined");
  check(histogram[HIST_SIZE] == 4 && histogram[HIST_PERIMx3] == 12,
        "row seam: incorrect boundary count");
  return 1;
}

static void test_row_seam(void)
{
  /* Adjacent in memory, but not four-connected in the image. */
  const Byte data[] = {0, 0, 200, 200, 0, 0};
  const Byte expected[] = {0, 0, 1, 1, 0, 0};
  FmiImage source, trace;
  make_image(&source, 3, 2);
  init_new_image(&trace);
  memcpy(source.array, data, sizeof(data));
  callback_count = 0;
  detect_specks(&source, &trace, 128, check_seam_histogram);
  check(callback_count == 2, "row seam: expected two components");
  check(memcmp(trace.array, expected, sizeof(expected)) == 0,
        "row seam: unexpected trace");
  reset_image(&trace);
  reset_image(&source);
}

static int record_histogram(Histogram histogram)
{
  check(fwrite(histogram, sizeof(*histogram), HISTOGRAM_SIZE, stdout) == HISTOGRAM_SIZE,
        "could not write histogram");
  /* Make output depend on the order that components are visited. */
  return 1 + (callback_count++ % 250);
}

static uint32_t next_random(uint32_t *state)
{
  *state ^= *state << 13;
  *state ^= *state >> 17;
  *state ^= *state << 5;
  return *state;
}

static void record_image(FmiImage *image)
{
  check(fwrite(image->array, 1, image->area, stdout) == (size_t)image->area,
        "could not write trace");
}

static void record_case(FmiImage *domain, FmiImage *source, FmiImage *trace, Byte min_value)
{
  callback_count = 0;
  Binaryprobe(domain, source, trace, record_histogram, min_value);
  record_image(trace);
}

static void record_parity_cases(void)
{
  FmiImage domain, source, trace;
  uint32_t rng = UINT32_C(0x239be65b);
  const Byte thresholds[] = {0, 1, 64, 127, 128, 255};
  int mask, t, p;

  make_image(&domain, 3, 3);
  make_image(&source, 3, 3);
  make_image(&trace, 3, 3);
  for (p = 0; p < 9; p++) {
    source.array[p] = 11 + 17 * p;
  }
  for (mask = 0; mask < (1 << 9); mask++) {
    for (p = 0; p < 9; p++) {
      domain.array[p] = 128 * ((mask >> p) & 1);
    }
    record_case(&domain, &source, &trace, 128);
  }
  reset_image(&trace);
  reset_image(&source);
  reset_image(&domain);

  for (t = 0; t < 180; t++) {
    int width = 1 + next_random(&rng) % 37;
    int height = 1 + next_random(&rng) % 31;
    int domain_width;
    if (t % 5 == 0 && width > 1) {
      domain_width = width - 1;
    } else {
      domain_width = width;
    }
    int domain_height;
    if (t % 7 == 0) {
      domain_height = height + 1;
    } else {
      domain_height = height;
    }
    make_image(&domain, domain_width, domain_height);
    make_image(&source, width, height);
    make_image(&trace, width, height);
    for (p = 0; p < domain.area; p++) {
      domain.array[p] = next_random(&rng);
    }
    for (p = 0; p < source.area; p++) {
      source.array[p] = next_random(&rng);
    }
    record_case(&domain, &source, &trace, thresholds[t % sizeof(thresholds)]);
    reset_image(&trace);
    reset_image(&source);
    reset_image(&domain);
  }

  make_image(&source, 5, 6);
  memset(source.array, 130, source.area);
  record_case(&source, &source, &source, 0);
  reset_image(&source);

  make_image(&source, 129, 81);
  make_image(&trace, 129, 81);
  memset(source.array, 200, source.area);
  memset(trace.array, 0, trace.area);
  trace.array[5678] = 255;
  test_rotation(&source, &trace, 17, 10, 3);
  record_image(&source);
  record_image(&trace);
  reset_image(&trace);
  reset_image(&source);
}

static void read_fixture(FmiImage *image, const char *filename)
{
  FILE *input = fopen(filename, "rb");
  check(input != NULL, "could not open raw fixture");
  check(fread(image->array, 1, image->area, input) == (size_t)image->area && fgetc(input) == EOF,
        "raw fixture dimensions do not match file length");
  check(fclose(input) == 0, "could not close raw fixture");
}

static void record_fixture(const char *filename, int width, int height, int threshold)
{
  FmiImage source, trace;
  check(width > 0 && height > 0 && width <= INT_MAX / height, "invalid fixture dimensions");
  check(threshold >= 0 && threshold <= 255, "invalid threshold");
  make_image(&source, width, height);
  make_image(&trace, width, height);
  read_fixture(&source, filename);
  record_case(&source, &source, &trace, threshold);
  check(fflush(stdout) == 0, "could not flush fixture results");
  reset_image(&trace);
  reset_image(&source);
}

#ifdef SPECK_TEST_ODIM
static RaveFmiImage_t *open_odim_fixture(const char *filename, int sweep)
{
  RaveIO_t *io = RaveIO_open(filename, 0, NULL);
  RaveCoreObject *object;
  RaveFmiImage_t *image;

  check(io != NULL, "could not open ODIM fixture");
  object = RaveIO_getObject(io);
  check(object != NULL && sweep > 0, "invalid ODIM fixture or sweep");
  if (RAVE_OBJECT_CHECK_TYPE(object, &PolarVolume_TYPE)) {
    image = RaveFmiImage_fromPolarVolume((PolarVolume_t *)object, sweep - 1, "DBZH");
  } else {
    check(sweep == 1 && RAVE_OBJECT_CHECK_TYPE(object, &PolarScan_TYPE), "expected an ODIM polar scan");
    image = RaveFmiImage_fromPolarScan((PolarScan_t *)object, "DBZH");
  }
  check(image != NULL, "could not read DBZH");
  check(RaveFmiImage_getImage(image)->area > 0, "DBZH is empty");
  RAVE_OBJECT_RELEASE(object);
  RAVE_OBJECT_RELEASE(io);
  return image;
}

static int odim_threshold(RaveFmiImage_t *image, int threshold_dbz)
{
  double gain = RaveFmiImage_getGain(image);
  int threshold;
  if (gain != 0.0) {
    threshold = (int)((threshold_dbz - RaveFmiImage_getOffset(image)) / gain);
  } else {
    threshold = 0;
  }
  if (threshold < 0) {
    threshold = 0;
  } else if (threshold > 255) {
    threshold = 255;
  }
  return threshold;
}

static void record_odim_fixture(const char *filename, int sweep, int threshold_dbz)
{
  RaveFmiImage_t *image = open_odim_fixture(filename, sweep);
  FmiImage *source = RaveFmiImage_getImage(image);
  FmiImage trace;
  init_new_image(&trace);
  record_case(source, source, &trace, odim_threshold(image, threshold_dbz));
  check(fflush(stdout) == 0, "could not flush ODIM fixture results");
  reset_image(&trace);
  RAVE_OBJECT_RELEASE(image);
}
#endif

static void fill_workload(FmiImage *source, const char *workload)
{
  int i, j;
  int solid = strcmp(workload, "solid") == 0;
  int sparse = strcmp(workload, "sparse") == 0;
  int snake = strcmp(workload, "snake") == 0;
  uint32_t rng = UINT32_C(0xb87ea674);
  check(strcmp(workload, "clear") == 0 || solid || sparse || snake, "unknown workload");
  for (j = 0; j < source->height; j++) {
    for (i = 0; i < source->width; i++) {
      Byte value = 0;
      if (solid) {
        value = 180 + ((i + j) & 63);
      } else if (sparse) {
        if (next_random(&rng) % 19 == 0) {
          value = 200;
        } else {
          value = 0;
        }
      } else if (snake) {
        int bridge;
        if (j & 2) {
          bridge = 0;
        } else {
          bridge = source->width - 1;
        }
        if ((j & 1) == 0 || i == bridge) {
          value = 200;
        } else {
          value = 0;
        }
      }
      source->array[j * source->width + i] = value;
    }
  }
}

static void check_stress_mask(const FmiImage *source, const FmiImage *trace, Byte attribute)
{
  int p;
  for (p = 0; p < source->area; p++) {
    if (source->array[p] >= 128) {
      check(trace->array[p] == attribute, "large trace differs");
    } else {
      check(trace->array[p] == 0, "large trace differs");
    }
  }
}

/* A nested call in the scoring callback must preserve the outer histogram
 * and both pending walks. Run this only with the local-state implementation. */
static FmiImage nested_source, nested_trace;
static int nested_calls;

static int check_nested_histogram(Histogram histogram)
{
  Histogram saved;
  memcpy(saved, histogram, sizeof(saved));
  detect_specks(&nested_source, &nested_trace, 128, histogram_area);
  check_stress_mask(&nested_source, &nested_trace, 250);
  check(memcmp(saved, histogram, sizeof(saved)) == 0, "nested call changed the outer histogram");
  ++nested_calls;
  return histogram_area(histogram);
}

static void test_local_state(void)
{
  const int sizes[][2] = {{1, 1}, {1, 37}, {37, 1}, {8, 2}, {65, 21}, {1366, 1},
                         {1, 1365}, {1, 1366}, {4095, 1}, {4096, 1}, {4097, 1},
                         {1, 4095}, {1, 4096}, {1, 4097}};
  size_t i;
  for (i = 0; i < sizeof(sizes) / sizeof(*sizes); ++i) {
    FmiImage source, trace;
    int x, y;
    make_image(&source, sizes[i][0], sizes[i][1]);
    make_image(&trace, source.width, source.height);
    fill_image(&source, 127);
    fill_image(&trace, 255);
    detect_specks(&source, &trace, 128, histogram_area);
    check_stress_mask(&source, &trace, 0);
    for (y = 0; y < source.height; ++y) {
      for (x = 0; x < source.width; ++x) {
        if ((x + y) % 2) {
          source.array[y * source.width + x] = 0;
        } else {
          source.array[y * source.width + x] = 128;
        }
      }
    }
    detect_specks(&source, &trace, 128, histogram_area);
    check_stress_mask(&source, &trace, 1);
    fill_image(&source, 128);
    detect_specks(&source, &trace, 128, histogram_area);
    if (source.area < 250) {
      check_stress_mask(&source, &trace, source.area);
    } else {
      check_stress_mask(&source, &trace, 250);
    }
    reset_image(&trace);
    reset_image(&source);
  }
  for (i = 0; i < 2; ++i) {
    FmiImage source, trace;
    if (i) {
      make_image(&source, 4097, 1);
    } else {
      make_image(&source, 1365, 1);
    }
    if (i) {
      make_image(&nested_source, 1365, 1);
    } else {
      make_image(&nested_source, 4097, 1);
    }
    init_new_image(&trace);
    init_new_image(&nested_trace);
    fill_image(&source, 128);
    fill_image(&nested_source, 128);
    nested_calls = 0;
    detect_specks(&source, &trace, 128, check_nested_histogram);
    check(nested_calls == 1, "unexpected number of nested calls");
    check_stress_mask(&source, &trace, 250);
    reset_image(&nested_trace);
    reset_image(&nested_source);
    reset_image(&trace);
    reset_image(&source);
  }
}

static void *test_large_scan(void *pattern)
{
  const char *name = pattern;
  FmiImage source, trace;
  int isolated = strcmp(name, "sparse") == 0;
  make_image(&source, 8274, 360);
  make_image(&trace, source.width, source.height);
  if (isolated) {
    /* Spaced gates plus the far corners exercise both coordinate seams. */
    fill_image(&source, 0);
    for (int j = 0; j < source.height; j += 19) {
      for (int i = 0; i < source.width; i += 97) {
        source.array[j * source.width + i] = 200;
      }
    }
    source.array[source.width - 1] = 200;
    source.array[source.area - source.width] = 200;
    source.array[source.area - 1] = 200;
  } else {
    fill_workload(&source, name);
  }
  detect_specks(&source, &trace, 128, histogram_area);
  /* A single connected solid or winding region saturates at 250.
   * Every sparse gate is its own component with area 1. */
  if (isolated) {
    check_stress_mask(&source, &trace, 1);
  } else {
    check_stress_mask(&source, &trace, 250);
  }
  reset_image(&trace);
  reset_image(&source);
  printf("large scan 8274 x 360 %s: 2978640 gate values matched\n", name);
  return NULL;
}

static void test_deep_sweeps(int rotation)
{
  const char *workloads[] = {"clear", "solid", "snake"};
  FmiImage source, trace;
  int i, j;
  size_t k;
  make_image(&source, 1500, 720);
  make_image(&trace, 1500, 720);
  for (k = 0; k < sizeof(workloads) / sizeof(workloads[0]); k++) {
    fill_workload(&source, workloads[k]);
    detect_specks(&source, &trace, 128, histogram_area);
    check_stress_mask(&source, &trace, 250);
  }
  if (rotation) {
    memset(trace.array, 0, trace.area);
    test_rotation(&source, &trace, 0, 0, 0);
    for (j = 0; j < trace.height; j++) {
      for (i = 0; i < trace.width; i++) {
        check(trace.array[j * trace.width + i] == 10 + ROT_CODE(i, j), "large rotation trace differs");
      }
    }
  }
  reset_image(&trace);
  reset_image(&source);
}

#if LONG_MAX > INT_MAX
static int check_wide_histogram(Histogram histogram)
{
  const long i = 49999;
  printf("50 000-bin histogram diagnostic: "
         "boundary count %ld (expected 4), "
         "histogram[HIST_SUM_I] %ld (expected %ld), "
         "histogram[HIST_SUM_II] %ld (expected %ld)\n",
         histogram[HIST_SIZE],
         histogram[HIST_SUM_I], 4 * i,
         histogram[HIST_SUM_II], 4 * i * i + 2);
  return 1;
}

static void test_wide_image(void)
{
  FmiImage source, trace;
  make_image(&source, 50000, 1);
  init_new_image(&trace);
  memset(source.array, 0, source.area);
  source.array[source.area - 1] = 200;
  detect_specks(&source, &trace, 128, check_wide_histogram);
  check_stress_mask(&source, &trace, 1);
  reset_image(&trace);
  reset_image(&source);
}
#endif

int main(int argc, char **argv)
{
  if (argc == 2 && strcmp(argv[1], "test") == 0) {
    test_speck_attributes();
    test_empty_geometry();
    test_coordinate_bounds();
    test_row_seam();
    puts("speck attribute, empty geometry and coordinate bounds tests passed");
  } else if (argc == 2 && strcmp(argv[1], "parity") == 0) {
    record_parity_cases();
    check(fflush(stdout) == 0, "could not flush parity results");
  } else if (argc == 6 && strcmp(argv[1], "parity-fixture") == 0) {
    record_fixture(argv[2], atoi(argv[3]), atoi(argv[4]), atoi(argv[5]));
#ifdef SPECK_TEST_ODIM
  } else if (argc == 5 && strcmp(argv[1], "parity-odim") == 0) {
    record_odim_fixture(argv[2], atoi(argv[3]), atoi(argv[4]));
#endif
  } else if (argc == 2 && strcmp(argv[1], "stress") == 0) {
    test_deep_sweeps(1);
    puts("large clear, solid and snake sweeps and rotation checks passed");
  } else if (argc == 2 && strcmp(argv[1], "stress-detector") == 0) {
    test_deep_sweeps(0);
    puts("large clear, solid and snake sweeps passed");
  } else if (argc == 2 && strcmp(argv[1], "local-state") == 0) {
    test_local_state();
    puts("42 grid cases and 2 nested calls passed");
  } else if (argc == 3 && strcmp(argv[1], "large-scan") == 0) {
    test_large_scan(argv[2]);
  } else if (argc == 2 && strcmp(argv[1], "large-scan-concurrent") == 0) {
    pthread_t thread;
    char snake[] = "snake", solid[] = "solid";
    check(pthread_create(&thread, NULL, test_large_scan, snake) == 0, "could not start independent Speck call");
    test_large_scan(solid);
    check(pthread_join(thread, NULL) == 0, "could not join independent Speck call");
  } else if (argc == 2 && strcmp(argv[1], "wide") == 0) {
#if LONG_MAX > INT_MAX
    test_wide_image();
#else
    puts("50 000-bin histogram diagnostic requires long wider than int");
#endif
  } else {
    fprintf(stderr, "Usage: %s test|parity|stress|stress-detector|wide\n", argv[0]);
    fprintf(stderr, "       %s large-scan clear|solid|sparse|snake, or large-scan-concurrent (local state)\n", argv[0]);
    fprintf(stderr, "       %s parity-fixture RAW WIDTH HEIGHT THRESHOLD\n", argv[0]);
#ifdef SPECK_TEST_ODIM
    fprintf(stderr, "       %s parity-odim FILE SWEEP THRESHOLD_DBZ\n", argv[0]);
#endif
    return EXIT_FAILURE;
  }
  return EXIT_SUCCESS;
}
