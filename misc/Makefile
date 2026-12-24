# SPDX-License-Identifier: GPL-3.0-or-later

PYTHON ?= python3
PREFIX ?= $(HOME)/.local
bundle := build/malgarin-linux

.PHONY: all install uninstall
all:
	# Only the fork and pinned Veto belong here. Qt and the other Python
	# dependencies come from the distribution, not a bundled environment.
	rm -rf build/malgarin-linux
	$(PYTHON) -m pip install --no-deps --no-compile --target "$(bundle)" \
		. -r misc/requirements/veto.txt
	# Replace the generated entry point, which would import system qutebrowser.
	rm "$(bundle)/bin/malgarin"
	rmdir "$(bundle)/bin"
	{ echo '#!/usr/bin/python3 -I'; tail -n +2 malgarin; } > "$(bundle)/malgarin"
	chmod 755 "$(bundle)/malgarin"
	install -m644 misc/io.github.malgarin_browser.Malgarin.desktop misc/install_linux.py "$(bundle)/"

install: all
	$(PYTHON) -I "$(bundle)/install_linux.py" install "$(DESTDIR)$(PREFIX)"

uninstall:
	$(PYTHON) -I misc/install_linux.py uninstall "$(DESTDIR)$(PREFIX)"
