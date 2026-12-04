# Build the fracm documentation. Run from the repository root: `make -C docs html`.
# Every builder treats warnings as errors (-W) and reports unresolved references (-n).

SPHINX   ?= uv run --group docs python -m sphinx
AUTOBUILD ?= uv run --group docs sphinx-autobuild
OPTS     ?= -W -n --keep-going
SRC      := .
OUT      := _build

.PHONY: html doctest linkcheck live clean

html:
	$(SPHINX) $(OPTS) -b html $(SRC) $(OUT)/html

doctest:
	$(SPHINX) $(OPTS) -b doctest $(SRC) $(OUT)/doctest

linkcheck:
	$(SPHINX) -n --keep-going -b linkcheck $(SRC) $(OUT)/linkcheck

live:
	$(AUTOBUILD) $(OPTS) --watch ../src --watch ../examples $(SRC) $(OUT)/html

clean:
	rm -rf $(OUT) reference/api/_autosummary
