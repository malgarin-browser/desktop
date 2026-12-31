# SPDX-License-Identifier: GPL-3.0-or-later

PYTHON ?= python3
PREFIX ?= $(HOME)/.local
bundle := build/malgarin-linux
manual_dir ?= qutebrowser/html/doc
doc_tools := $(abspath build/manual-tools)

.PHONY: all manual install uninstall
all:
	# Only the fork and pinned Veto belong here. Qt and the other Python
	# dependencies come from the distribution, not a bundled environment.
	rm -rf build/malgarin-linux
	$(PYTHON) -m pip install --no-deps --no-compile --target "$(bundle)" \
		. -r misc/requirements/veto.txt
	# A developer's full upstream docs must not replace the live reference pages.
	rm -rf build/malgarin-linux/qutebrowser/html/doc
	$(MAKE) -f misc/Makefile manual manual_dir="$(bundle)/qutebrowser/html/doc"
	# Replace the generated entry point, which would import system qutebrowser.
	rm "$(bundle)/bin/malgarin"
	rmdir "$(bundle)/bin"
	{ echo '#!/usr/bin/python3 -I'; tail -n +2 malgarin; } > "$(bundle)/malgarin"
	chmod 755 "$(bundle)/malgarin"
	install -m755 mg "$(bundle)/"
	install -m644 misc/io.github.malgarin_browser.Malgarin.desktop misc/install_linux.py "$(bundle)/"

manual:
	# Build-only tools stay out of both the bundle and the system Python.
	$(PYTHON) -m pip install --no-compile --upgrade --target "$(doc_tools)" \
		-r misc/requirements/requirements-docs.txt
	PATH="$(doc_tools)/bin:$$PATH" PYTHONPATH="$(doc_tools)" \
		$(PYTHON) scripts/asciidoc2html.py --manual-dir "$(manual_dir)"

install: all
	$(PYTHON) -I "$(bundle)/install_linux.py" install "$(DESTDIR)$(PREFIX)"

uninstall:
	$(PYTHON) -I misc/install_linux.py uninstall "$(DESTDIR)$(PREFIX)"
