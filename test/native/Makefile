# SPDX-License-Identifier: LGPL-3.0-or-later
include ../../def.mk

ROPO = ../../ropo
OUT = ../../bench-build/native
CFLAGS = -I$(ROPO) $(PNG_INCLUDE_DIR) $(RAVE_MODULE_CFLAGS) -DSPECK_TEST_ODIM
LDLIBS = $(RAVE_MODULE_LDFLAGS) $(PNG_LIB_DIR) -lbropo $(RAVE_MODULE_LIBRARIES) -lpng -lm -pthread

.PHONY: all sanitize parity
all: $(OUT)/speck_iterative

parity: $(OUT)/speck_recursive $(OUT)/speck_recursive_sanitized

$(OUT)/speck_recursive: SpeckProbeTest.c $(OUT)/recursive/ropo/libbropo.so
	$(CC) $(CFLAGS) -o $@ $< -L$(OUT)/recursive/ropo $(LDLIBS)

$(OUT)/speck_iterative: SpeckProbeTest.c $(ROPO)/libbropo.so
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) -o $@ $< -L$(ROPO) $(LDLIBS)

# Only the probe and detector are instrumented. Other release functions
# still come from the configured library and its external dependencies.
sanitize: $(OUT)/speck_sanitized

$(OUT)/speck_sanitized: $(ROPO)/fmi_image_filter_speck.c
$(OUT)/speck_recursive_sanitized: ../../tools/comparisons/fmi_image_filter_speck_recursive.c
$(OUT)/speck_sanitized $(OUT)/speck_recursive_sanitized: SpeckProbeTest.c $(ROPO)/libbropo.so Makefile
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) -O1 -g -fsanitize=address,undefined -fno-omit-frame-pointer -fstrict-overflow -fno-wrapv -no-pie \
		-o $@ $(filter %.c,$^) -L$(ROPO) $(LDLIBS)
