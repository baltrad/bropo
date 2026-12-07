# SPDX-License-Identifier: LGPL-3.0-or-later
.PHONY: comparisons
comparisons: build
	@$(MAKE) --no-print-directory -C tools/comparisons
