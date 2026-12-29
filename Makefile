# Shortcuts for macOS and Linux; on Windows, run the commands of the README.
# Everything happens in its own environment, created on first use.

VENV   := .venv-desktop
BIN    := $(VENV)/bin
# installed again when the dependencies change
STAMP  := $(VENV)/.installed
FOLDER := examples

.PHONY: help app open run web clean distclean

help:
	@echo "make app        build the application into dist/"
	@echo "make open       build it, then open it (macOS)"
	@echo "make run        the desktop window, from the source"
	@echo "make web        the web interface, from the source (FOLDER=$(FOLDER))"
	@echo "make clean      remove build/ and dist/"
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

clean:
	rm -rf build dist

distclean: clean
	rm -rf $(VENV)
