.PHONY: check lint test

check: lint test

lint:
	ruff check .
	shellcheck -S warning install.sh uninstall.sh
	bash -n install.sh uninstall.sh

test:
	python3 -m unittest discover -s tests -v
