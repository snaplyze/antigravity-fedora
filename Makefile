PYTHON ?= python3

.PHONY: check compile lint test

check: lint test

compile:
	$(PYTHON) -m py_compile antigravity-update .github/scripts/upstream-smoke-test.py .github/scripts/auto-release.py .github/scripts/build-site.py

lint: compile
	ruff check .
	shellcheck -S info install.sh uninstall.sh
	bash -n install.sh uninstall.sh

test: compile
	$(PYTHON) -m unittest discover -s tests -v
