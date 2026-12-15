# HyprBro — convenience targets (owned by core). The real entry point is bin/bro.
# test guard (docs/TEST-GUARD.md): refuse test targets outside a disposable home, before any prerequisite builds
ifneq ($(filter test%,$(MAKECMDGOALS)),)
$(if $(shell "$(CURDIR)/./tools/testguard" check >/dev/null 2>&1 && echo ok),,$(error hyprbro test guard: refusing to run outside a disposable home; run it as: tools/testguard run make $(MAKECMDGOALS)))
endif

.PHONY: help test test-system test-nested check dry-run install adopt-dry-run sync-check

help:
	@echo "make test           core test suites (throwaway homes, never the live desktop)"
	@echo "make test-system    every component installed/ridden/bailed/removed in a sandbox, fresh and adopted (slow)"
	@echo "make test-nested    loader in a real nested Hyprland (needs: make -C pacer build)"
	@echo "make check          shellcheck every core/pacer/fluid/usb script"
	@echo "make dry-run        bro install --dry-run (full plan, changes nothing)"
	@echo "make adopt-dry-run  the plan for adopting an existing hand-built setup"
	@echo "make install        bro install"
	@echo "make sync-check     is hypr/ behind the live ~/.config/hypr? (core/tools/sync-from-live --check)"

test:
	@"$(CURDIR)/./tools/testguard" check
	bash core/test/run.sh

test-system:
	@"$(CURDIR)/./tools/testguard" check
	bash core/test/t_system.sh

test-nested:
	@"$(CURDIR)/./tools/testguard" check
	nice -n 10 core/test/nested/run-nested.sh

check:
	bash core/test/run.sh shellcheck

dry-run:
	bin/bro install --dry-run

adopt-dry-run:
	bin/bro install --dry-run --adopt --only pacer,fluid

install:
	bin/bro install

sync-check:
	core/tools/sync-from-live --check
