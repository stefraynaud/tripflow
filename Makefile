# Shortcuts for macOS and Linux; on Windows, run the commands of the README.
# Everything happens in its own environment, created on first use.

VENV   := .venv-desktop
BIN    := $(VENV)/bin
# installed again when the dependencies change
STAMP  := $(VENV)/.installed
FOLDER := examples

.PHONY: help app open run web docs clean distclean

help:
	@echo "make app        build the application into dist/"
	@echo "make open       build it, then open it (macOS)"
	@echo "make run        the desktop window, from the source"
	@echo "make web        the web interface, from the source (FOLDER=$(FOLDER))"
	@echo "make docs       build the documentation into docs/_build/html"
	@echo "make clean      remove build/, dist/ and docs/_build/"
	@echo "make distclean  also remove $(VENV)"

$(STAMP): pyproject.toml
	python3 -m venv $(VENV)
	$(BIN)/pip install -e ".[package]"
	@touch $@

app: $(STAMP)
	$(BIN)/pyinstaller --noconfirm packaging/tripflow.spec

open: app
	open dist/tripflow.app

run: $(STAMP)
	$(BIN)/python -m tripflow.desktop

web: $(STAMP)
	$(BIN)/tripflow --web $(FOLDER)

docs: $(STAMP)
	$(BIN)/pip install -q -e ".[docs]"
	$(BIN)/python -m sphinx -W --keep-going -b html docs docs/_build/html

clean:
	rm -rf build dist docs/_build

distclean: clean
	rm -rf $(VENV)
