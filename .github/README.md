![Malgarin](https://raw.githubusercontent.com/malgarin-browser/.github/0c59eb539ae4a6291d6b15eb5c4ac3f59f268003/profile/banner.webp)

<p align="center">
  <strong>Solace for the internet</strong><br>
  A keyboard-first browser for Linux, built on <a href="https://github.com/qutebrowser/qutebrowser">qutebrowser</a>.
</p>

<p align="center">
  <a href="https://github.com/malgarin-browser/desktop/discussions/1">Join the conversation</a> ·
  <a href="https://github.com/malgarin-browser/desktop/milestones">Roadmap</a> ·
  <a href="https://github.com/malgarin-browser/desktop/tree/dev/doc/decisions">Design decisions</a>
</p>

### Malgarin Desktop

Keep a project’s tabs in a **Space**. Preview a link without leaving your page, or open it alongside your work in a **split view**.

This is a development build, not a release.

### Install on Linux

Use your distribution’s Python 3.10+, PyQt6 (WebEngine, Quick and SVG), Qt SQLite driver, Qt SVG image plugin, Jinja2 and PyYAML. On Ubuntu 26.04, install `qt6-svg-plugins` alongside `python3-pyqt6.qtsvg` so the browser can display its icons.

Build with Make and pip. No `sudo` or system-wide `pip install` needed.

```sh
make -f misc/Makefile install
```

Launch **Malgarin** from the app menu or run `malgarin`. Keep `~/.local/bin` on your desktop session’s `PATH`. The build includes [Veto](https://github.com/malgarin-browser/veto) and lives in `~/.local/lib/malgarin`, separate from qutebrowser. Your default browser stays the same.

Create a profile with `:orbit`. If its shortcut is `work`, open it with `mg work`. The installer skips `mg` if the name is already taken. `malgarin --profile work` always works, including in scripts.

To remove it, quit Malgarin and run `python3 -I ~/.local/lib/malgarin/install_linux.py uninstall`. Profiles stay on disk. Packagers can stage the same layout with `make -f misc/Makefile install PREFIX=/usr DESTDIR="$pkgdir"`.

### Run from source

With the runtime dependencies above installed, run `./malgarin` from the checkout, or `./mg work` for an existing profile. Malgarin keeps its own profile alongside qutebrowser. Use `./malgarin --temp-basedir` for a disposable session.

Run `make -f misc/Makefile manual` to include the offline manual in a source checkout. Linux packages already include it. Press **F1** and search for `URL pattern support` to jump straight to that section. Use **→** for sections or **Shift+Tab** for the related Malgarin page.

[Report a bug](https://github.com/malgarin-browser/desktop/issues/new?template=01-bug.yml) · [Share an idea](https://github.com/malgarin-browser/desktop/discussions/categories/ideas) · [Propose a design](https://github.com/malgarin-browser/desktop/issues/new?template=02-rfc.yml) · [Contribute](CONTRIBUTING.asciidoc)
