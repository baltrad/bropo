/**

    Copyright 2001 - 2010  Markus Peura, 
    Finnish Meteorological Institute (First.Last@fmi.fi)


    This file is part of bRopo.

    bRopo is free software: you can redistribute it and/or modify
    it under the terms of the GNU Lesser Public License as published by
    the Free Software Foundation, either version 3 of the License, or
    (at your option) any later version.

    bRopo is distributed in the hope that it will be useful,
    but WITHOUT ANY WARRANTY; without even the implied warranty of
    MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
    GNU Lesser Public License for more details.

    You should have received a copy of the GNU Lesser Public License
    along with bRopo.  If not, see <http://www.gnu.org/licenses/>. */
/* SPDX-License-Identifier: LGPL-3.0-or-later */
/**
 * @file fmi_image_filter_speck.c
 * @brief Binary probe for segment operations.
 *
 * The recursive flood-fill could exhaust the stack on large connected
 * segments. Explicit paths replace recursive call frames while preserving
 * seed order, neighbour order, histogram values and callback order.
 *
 * @see M. Peura (2002), Computer vision methods for anomaly removal,
 * Proceedings of ERAD 2002, pp. 312-317, sections 2.3 and 3.2.
 *
 * @author Markus Peura (original implementation, FMI)
 * @author Isac Einarsson (iterative implementation, SMHI, 2026)
 */

#include <limits.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "rave_alloc.h"

#include "fmi_util.h"
#include "fmi_image.h"
#include "fmi_image_filter.h"
#include "fmi_image_histogram.h"
#include "fmi_image_filter_speck.h"

/* THIS IS THE GOOD OLD BINARY PROBE */

/** @name Bookkeeping plane states
 * @{
 */
#define UNVISITED 0   /**< Not yet reached. */
#define DETECTED  128 /**< Background visited or speck seed awaiting propagation. */
#define DONE      255 /**< Attribute propagated. */
/** @} */

/* unit steps in four directions */
static const int ROT_X[4] = {1, 0, 0, -1};
static const int ROT_Y[4] = {0, -1, 1, 0};

int ROTX(int dir){
  return ROT_X[(unsigned)dir & 3];
}

int ROTY(int dir){
  return ROT_Y[(unsigned)dir & 3];
}


/**
 * @brief Original stack-minimisation trick, retained for traversal order.
 * The coordinate-dependent rotation no longer controls call-stack depth.
 */
static inline int rotation_code(int i, int j)
{
  return ((((unsigned)i + (unsigned)j) & 64) +
          2 * (((unsigned)i - (unsigned)j) & 64)) / 64;
}

int ROT_CODE(int i, int j) {
  return rotation_code(i, j);
}

/**
 * @brief Explicit depth-first walk with one byte per saved parent.
 *
 * Reversing the step to a child recovers the parent coordinates and offset.
 * Bits 3..5 store the parent's exclusive direction limit (4..7); bits 0..2
 * store the unwrapped direction taken (0..6), so the walk resumes in order.
 * For matching geometries, marking before descent bounds the path by the
 * number of domain gates. The caller supplies the storage.
 */
typedef struct SpeckWalk {
  Byte *path;
  size_t depth, capacity, offset;
  int i, j, next, end;
  int step[4];
} SpeckWalk;

/**
 * @brief Image views and component workspace for one binary probe.
 *
 * The search path must survive component processing. Measurement and
 * attribute propagation run in sequence and reuse a second path.
 * Binaryprobe owns both paths and the bookkeeping plane.
 */
typedef struct SpeckProbe {
  FmiImage *domain, *source, *target, *book;
  Byte *source_plane, *target_plane, *book_plane;
  Byte *path;
  size_t area;
} SpeckProbe;

static size_t image_area(const FmiImage *image)
{
  if (image->width < 0 || image->height < 0 ||
      (image->height && image->width > INT_MAX / image->height)) {
    fmi_error("filter_specks: image dimensions out of range");
  }
  return (size_t)image->width * image->height;
}

static inline int in_bounds(const FmiImage *image, int i, int j)
{
  return (unsigned)i < (unsigned)image->width && (unsigned)j < (unsigned)image->height;
}

static inline SpeckWalk begin_walk(Byte *path, size_t area, int width)
{
  SpeckWalk walk = {.path = path, .capacity = area, .step = {1, -width, width, -1}};
  return walk;
}

/** @brief Save the parent continuation before descending to an accepted gate. */
static inline void enter_gate(SpeckWalk *walk, int i, int j, size_t offset)
{
  if (walk->end) {
    if (walk->depth >= walk->capacity) {
      fmi_error("filter_specks: traversal exceeds image area");
    }
    walk->path[walk->depth++] = (Byte)((walk->end << 3) | (walk->next - 1));
  }
  walk->i = i;
  walk->j = j;
  walk->offset = offset;
  walk->next = rotation_code(i, j);
  walk->end = walk->next + 4;
}

/**
 * @brief Yield a candidate neighbour, backtracking over exhausted gates.
 * @return 1 for a candidate, 0 when the walk is exhausted.
 *
 * @warning Check both coordinates before using the offset: an invalid
 * neighbour may cross a row boundary or wrap in size_t arithmetic.
 */
static inline int next_gate(SpeckWalk *walk, int *i, int *j, size_t *offset)
{
  int direction;
  while (walk->next == walk->end) {
    int parent;
    if (!walk->depth) {
      return 0;
    }
    parent = walk->path[--walk->depth];
    direction = parent & 7;
    walk->i -= ROT_X[direction & 3];
    walk->j -= ROT_Y[direction & 3];
    walk->offset -= walk->step[direction & 3];
    walk->next = direction + 1;
    walk->end = parent >> 3;
  }
  direction = walk->next++ & 3;
  *i = walk->i + ROT_X[direction];
  *j = walk->j + ROT_Y[direction];
  *offset = walk->offset + walk->step[direction];
  return 1;
}

/**
 * @brief Use a shared offset only for matching image dimensions.
 * Otherwise retain FMI coordinate handling through get_pixel and put_pixel.
 */
static Byte *matching_plane(FmiImage *image, const FmiImage *domain)
{
  if (image->width == domain->width && image->height == domain->height) {
    return image->array;
  } else {
    return NULL;
  }
}

static inline Byte read_gate(FmiImage *image, const Byte *plane, int i, int j, size_t offset)
{
  if (plane) {
    return plane[offset];
  } else {
    return get_pixel(image, i, j, 0);
  }
}

static inline void write_gate(FmiImage *image, Byte *plane, int i, int j, size_t offset, Byte value)
{
  if (plane) {
    plane[offset] = value;
  } else {
    put_pixel(image, i, j, 0, value);
  }
}

/**
 * @brief Preserve the observed wrapped boundary moments of the old probe.
 *
 * The original int products i*i, j*j and i*j can overflow before accumulation.
 * Unsigned arithmetic reproduces the observed wrap without signed overflow.
 * Correcting these moments could change the detector response.
 */
static inline long boundary_product(int a, int b)
{
  unsigned value = (unsigned)a * (unsigned)b;
  if (value <= INT_MAX) {
    return (long)value;
  } else {
    return -1L - (long)(UINT_MAX - value);
  }
}

/** @brief Recover the legacy signed long result after unsigned accumulation. */
static inline long signed_sum(unsigned long value)
{
  if (value <= LONG_MAX) {
    return (long)value;
  } else {
    return -1L - (long)(ULONG_MAX - value);
  }
}

/**
 * @brief Process a single speck: compute its area, histogram and perimeter.
 *
 * The trace marks accepted gates during measurement. Boundary moments count
 * rejected neighbour steps, including steps outside the image, rather than
 * unique boundary pixels.
 */
static void probe_speck(const SpeckProbe *probe, int i, int j, size_t offset, Byte min_value,
                        Histogram histogram)
{
  const FmiImage *domain = probe->domain;
  const Byte *values = domain->array;
  SpeckWalk walk = begin_walk(probe->path, probe->area, domain->width);
  unsigned long edges = 0, si = 0, sj = 0, sii = 0, sjj = 0, sij = 0;
  long area = 0;
  Byte low = 255, high = 0;

  do {
    Byte g;
    if (!in_bounds(domain, i, j) || values[offset] < min_value) {
      ++edges;
      si += (unsigned long)i;
      sj += (unsigned long)j;
      sii += (unsigned long)boundary_product(i, i);
      sjj += (unsigned long)boundary_product(j, j);
      sij += (unsigned long)boundary_product(i, j);
      continue;
    }
    if (read_gate(probe->target, probe->target_plane, i, j, offset) != UNVISITED) {
      continue;
    }
    write_gate(probe->target, probe->target_plane, i, j, offset, VISITED);
    g = read_gate(probe->source, probe->source_plane, i, j, offset);
    ++area;
    ++histogram[g];
    if (g < low) low = g;
    if (g > high) high = g;
    enter_gate(&walk, i, j, offset);
  } while (next_gate(&walk, &i, &j, &offset));

  histogram[HIST_AREA] = area;
  histogram[HIST_MIN] = low;
  histogram[HIST_MAX] = high;
  histogram[HIST_SIZE] = signed_sum(edges);
  histogram[HIST_PERIMx3] = signed_sum(3 * edges);
  histogram[HIST_SUM_I] = signed_sum(si);
  histogram[HIST_SUM_J] = signed_sum(sj);
  histogram[HIST_SUM_II] = signed_sum(sii);
  histogram[HIST_SUM_JJ] = signed_sum(sjj);
  histogram[HIST_SUM_IJ] = signed_sum(sij);
}

/**
 * @brief Spread the calculated attribute within a speck.
 *
 * Rewalking the speck avoids keeping a separate list of its gates.
 */
static void propagate_attribute(const SpeckProbe *probe, int i, int j, size_t offset,
                                Byte min_value, Byte attribute)
{
  const FmiImage *domain = probe->domain;
  SpeckWalk walk = begin_walk(probe->path, probe->area, domain->width);
  do {
    if (!in_bounds(domain, i, j) || domain->array[offset] < min_value ||
        read_gate(probe->book, probe->book_plane, i, j, offset) == DONE) {
      continue;
    }
    write_gate(probe->target, probe->target_plane, i, j, offset, attribute);
    write_gate(probe->book, probe->book_plane, i, j, offset, DONE);
    enter_gate(&walk, i, j, offset);
  } while (next_gate(&walk, &i, &j, &offset));
}

/**
 * @brief Search for segments and process each encountered speck.
 * Measurement, callback, scaling and propagation finish before the search
 * resumes, preserving the original callback sequence.
 */
static void traverse_image(const SpeckProbe *probe, int i, int j, size_t offset,
                           Byte min_value, int (*histogram_function)(Histogram), Byte *path)
{
  const FmiImage *domain = probe->domain;
  SpeckWalk walk = begin_walk(path, probe->area, domain->width);
  Histogram histogram;

  do {
    int attribute;
    if (!in_bounds(domain, i, j) ||
        read_gate(probe->book, probe->book_plane, i, j, offset) != UNVISITED) {
      continue;
    }
    /* SEARCH MODE (continue searching segments in image) */
    if (domain->array[offset] < min_value) {
      write_gate(probe->book, probe->book_plane, i, j, offset, DETECTED);
      enter_gate(&walk, i, j, offset);
      continue;
    }
    /* SPECK PROBE MODE: measure the speck, then propagate its attribute. */
    memset(histogram, 0, sizeof(histogram));
    probe_speck(probe, i, j, offset, min_value, histogram);
    write_gate(probe->book, probe->book_plane, i, j, offset, DETECTED);
    attribute = histogram_function(histogram);
    if (histogram_scaling_function) {
      attribute = histogram_scaling_function(histogram_scaling_parameter, attribute);
    }
    if (FMI_DEBUG(5)) {
      fprintf(stderr, " found speck, i=%d, j=%d  \n        size: %d \n   function value: %d \n",
              i, j, (int)histogram[HIST_AREA], attribute);
      fflush(stderr);
    }
    if (attribute < 1) attribute = 1;
    if (attribute > 250) attribute = 250;
    propagate_attribute(probe, i, j, offset, min_value, (Byte)attribute);
    if (FMI_DEBUG(5)) {
      fmi_debug(5, "mark_speck_size finished");
    }
  } while (next_gate(&walk, &i, &j, &offset));
}

/**
 * @brief Measure connected segments and spread their attributes.
 * @param[in] domain Image defining segment membership.
 * @param[in] source Single-channel image supplying histogram values.
 * @param[out] trace Attribute image with the source geometry.
 * @param[in] histogram_function Function mapping a histogram to an attribute.
 * @param[in] min_value Minimum accepted domain byte value.
 *
 * When traversal is required, workspace is source_area + 2 * domain_area bytes
 * (three bytes per gate for equal-sized images). The bookkeeping
 * plane requires no original-value storage.
 *
 * Small workspaces use the 4096-byte local buffer to avoid heap
 * allocation. Larger workspaces use one heap allocation, keeping
 * traversal stack usage independent of segment size.
 *
 * @note Traversal state is local to each invocation. Histogram scaling
 * and debug configuration remain shared.
 * @warning Invalid dimensions or workspace allocation failure terminate
 * the process through fmi_error.
 */
void Binaryprobe(FmiImage *domain, FmiImage *source, FmiImage *trace,
                 int (*histogram_function)(Histogram), Byte min_value)
{
  Byte local[4096];
  FmiImage book;
  Byte *work, *search;
  size_t source_area = image_area(source), domain_area = image_area(domain), bytes;
  SpeckProbe probe;
  int i, j;

  fmi_debug(3, "filter_specks");
  if (source->channels != 1) {
    fmi_error("filter_specks: other than single-channel source");
  }
  canonize_image(source, trace);
  if (!source_area) {
    return;
  }
  if (!source->array || !trace->array || (domain_area && !domain->array)) {
    fmi_error("filter_specks: missing image data");
  }
  memset(trace->array, 0, source_area);

  fmi_debug(4, "filter_specks...");
  /* If no gate reaches the threshold, the cleared trace is already the
   * result. Keep the full walk when the debug bookkeeping image is needed. */
  if (domain == source && !FMI_DEBUG(5)) {
    size_t gate = 0;
    while (gate < domain_area && domain->array[gate] < min_value) {
      ++gate;
    }
    if (gate == domain_area) {
      fmi_debug(4, "filter_specks, DONE.");
      return;
    }
  }
  if (domain_area > (SIZE_MAX - source_area) / 2) {
    fmi_error("filter_specks: workspace too large");
  }
  bytes = source_area + 2 * domain_area;
  if (bytes <= sizeof(local)) {
    work = local;
  } else {
    work = RAVE_MALLOC(bytes);
  }
  if (!work) {
    fmi_error("filter_specks: unable to allocate workspace");
  }
  book = *source;
  book.array = work;
  book.original = NULL;
  book.comment_string[0] = '\0';
  book.max_value = 255;
  book.type = TRUE_IMAGE;
  book.coord_overflow_handler_x = BORDER;
  book.coord_overflow_handler_y = BORDER;
  memset(work, UNVISITED, source_area);

  search = work + source_area;
  probe = (SpeckProbe){
      domain, source, trace, &book,
      matching_plane(source, domain), matching_plane(trace, domain),
      matching_plane(&book, domain), search + domain_area, domain_area
  };
  /* Keep the original column-first order for component seeds. */
  for (i = 0; i < source->width; ++i) {
    size_t at = i, offset = i;
    for (j = 0; j < source->height; ++j) {
      if (work[at] == UNVISITED) {
        traverse_image(&probe, i, j, offset, min_value, histogram_function, search);
      }
      at += source->width;
      offset += domain->width;
    }
  }
  fmi_debug(4, "filter_specks, DONE.");
  if (FMI_DEBUG(5)) {
    write_image("probe", &book, PGM_RAW);
  }
  if (work != local) {
    RAVE_FREE(work);
  }
}

/** @brief Measure specks using the same image as domain and histogram source. */
void detect_specks(FmiImage *source, FmiImage *trace, Byte min_value,
                   int (*histogram_function)(Histogram))
{
  Binaryprobe(source, source, trace, histogram_function, min_value);
}

/**
 * @brief Diagnostic of the original rotation scheme and traversal depth.
 * The trace stores the starting direction plus 10; the target stores bits
 * 8..15 of the depth including rec_depth.
 */
void test_rotation(FmiImage *target, FmiImage *trace, int i, int j, int rec_depth)
{
  size_t area = image_area(target), offset;
  Byte *path, *plane;
  SpeckWalk walk;

  if (!in_bounds(target, i, j) || get_pixel(trace, i, j, 0) != UNVISITED) {
    return;
  }
  path = RAVE_MALLOC(area);
  if (!path) {
    fmi_error("test_rotation: unable to allocate workspace");
  }
  plane = matching_plane(trace, target);
  offset = (size_t)j * target->width + i;
  walk = begin_walk(path, area, target->width);
  do {
    if (in_bounds(target, i, j) && read_gate(trace, plane, i, j, offset) == UNVISITED) {
      long long depth;
      enter_gate(&walk, i, j, offset);
      depth = (long long)rec_depth + (long long)walk.depth;
      if ((depth & 255) == 0) {
        fprintf(stderr, "\ti=%d \tj=%d \tdepth=%lld\n", i, j, depth);
        fflush(stderr);
      }
      write_gate(trace, plane, i, j, offset, (Byte)(10 + walk.next));
      target->array[offset] = (Byte)(((unsigned long long)depth >> 8) & 255);
    }
  } while (next_gate(&walk, &i, &j, &offset));
  RAVE_FREE(path);
}
