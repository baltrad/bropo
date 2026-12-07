# SPDX-License-Identifier: LGPL-3.0-or-later
.PHONY: verify verify-parity verify-native-probe
verify-native-probe: build
	@$(MAKE) --no-print-directory -C test/native

verify: test verify-native-probe
verify: VERIFY_NATIVE_TARGET = sanitize
verify: VERIFY_MODE = current
verify: VERIFY_SUITE = PyRopoSpeckTest

verify-parity: comparisons verify-native-probe
verify-parity: VERIFY_NATIVE_TARGET = parity
verify-parity: VERIFY_MODE = parity
verify-parity: VERIFY_SUITE = PyRopoSpeckParityTest

verify verify-parity:
	@$(MAKE) --no-print-directory -C test/native $(VERIFY_NATIVE_TARGET)
	@$(RUN_TOOL) test/native/verify_speck.py -- $(VERIFY_MODE) $(VERIFY_ARGS)
	@set -e; directory="$(VERIFY_PRODUCTS)"; \
		if [ -z "$$directory" ]; then \
			directory=$$(mktemp -d "$(CURDIR)/bench-build/realtime.XXXXXX"); trap 'rm -rf "$$directory"' EXIT; \
		else mkdir -p "$$directory"; fi; \
		BROPO_TEST_OUTPUT_DIR="$$directory" $(RUN_TOOL) test/pytest/PyRopoSpeckTest.py -- $(VERIFY_SUITE)
