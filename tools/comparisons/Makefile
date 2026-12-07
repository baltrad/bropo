# SPDX-License-Identifier: LGPL-3.0-or-later
include ../../def.mk

ROPO = ../../ropo
PYROPO = ../../pyropo
OUT = ../../bench-build/native
RECURSIVE = $(OUT)/recursive
CPPFLAGS = -I$(ROPO) -I. $(PNG_INCLUDE_DIR)
CFLAGS = $(RAVE_MODULE_CFLAGS)
COMMON = $(filter-out $(ROPO)/fmi_image_filter_speck.o,$(wildcard $(ROPO)/*.o))
HEADERS = $(wildcard $(ROPO)/*.h)

.DELETE_ON_ERROR:
.PHONY: all recursive
all: recursive $(RECURSIVE)/integration.stamp

recursive: $(RECURSIVE)/ropo/libbropo.so

$(RECURSIVE)/speck.o: fmi_image_filter_speck_recursive.c $(HEADERS) $(RECURSIVE)/compile-flags Makefile
	@mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(CFLAGS) -c $< -o $@
	@cp $(RECURSIVE)/compile-flags $(@D)/compiled-detector-flags.txt

$(RECURSIVE)/ropo/libbropo.so: $(RECURSIVE)/speck.o $(COMMON) Makefile
	@mkdir -p $(@D)
	$(LDSHARED) -o $@ $(filter %.o,$^)

$(RECURSIVE)/integration.stamp: $(PYROPO)/_ropogenerator.so $(PYROPO)/_fmiimage.so $(PYROPO)/ropo_realtime.py ../../config/ropo_options.xml
	@mkdir -p $(RECURSIVE)/pyropo $(RECURSIVE)/config
	cp $(filter-out %.xml,$^) $(RECURSIVE)/pyropo/
	cp ../../config/ropo_options.xml $(RECURSIVE)/config/
	@touch $@

.PHONY: FORCE
FORCE:

$(RECURSIVE)/compile-flags: FORCE
	@mkdir -p $(@D)
	@printf '%s\n' "$(CC)" "$(CPPFLAGS) $(CFLAGS) $(EXTRA_CFLAGS)" > $@.tmp
	@cmp -s $@.tmp $@ || mv $@.tmp $@
	@rm -f $@.tmp
