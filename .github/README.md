![Malgarin](https://raw.githubusercontent.com/malgarin-browser/.github/0c59eb539ae4a6291d6b15eb5c4ac3f59f268003/profile/banner.webp)

<p align="center">
  <strong>Solace for the internet</strong>
</p>

<p align="center">
  <a href="https://github.com/malgarin-browser/desktop/issues/new?template=01-bug.yml">Report a bug</a> ·
  <a href="https://github.com/malgarin-browser/desktop/tree/dev/doc/decisions">Design decisions</a> ·
  <a href="https://github.com/malgarin-browser/desktop/issues/new/choose">Create an issue</a>
</p>

## Install on Linux

[Preview 2](https://github.com/malgarin-browser/desktop/releases/tag/v0.1.0-preview.2) · Wayland or X11 · No `sudo` needed

<details>
<summary><strong>System requirements</strong></summary>

- **All options:** System Python 3.10+, PyQt6 with Qt 6.8+ (WebEngine, WebChannel, Quick, SVG and SQLite), Jinja2, PyYAML and libpsl.
- **Preview 2:** `curl`, `tar` and `sha256sum`.
- **Source:** Git, Make and Python’s `venv` with pip.

On Ubuntu 26.04, install `qt6-svg-plugins` alongside `python3-pyqt6.qtsvg` for icons.

</details>

<details open>
<summary><strong>Try Preview 2</strong> · No installation, temporary profile</summary>

```sh
(
  set -e
  dir=$(mktemp -d "$HOME/.malgarin.XXXXXXXX")
  trap 'rm -r -- "$dir"' EXIT
  cd "$dir"
  version=0.1.0-preview.2
  url=https://github.com/malgarin-browser/desktop/releases/download/v$version
  pkg=malgarin-$version-linux
  curl -fLO "$url/$pkg.tar.gz" -O "$url/SHA256SUMS"
  sha256sum -c --ignore-missing SHA256SUMS
  tar -xzf "$pkg.tar.gz"
  "./$pkg/malgarin" --temp-basedir
)
```

</details>

<details>
<summary><strong>Install Preview 2</strong> · Add Malgarin to your app menu</summary>

```sh
(
  set -e
  dir=$(mktemp -d "$HOME/.malgarin.XXXXXXXX")
  trap 'rm -r -- "$dir"' EXIT
  cd "$dir"
  version=0.1.0-preview.2
  url=https://github.com/malgarin-browser/desktop/releases/download/v$version
  pkg=malgarin-$version-linux
  curl -fLO "$url/$pkg.tar.gz" -O "$url/SHA256SUMS"
  sha256sum -c --ignore-missing SHA256SUMS
  tar -xzf "$pkg.tar.gz"
  /usr/bin/python3 -I "$pkg/install_linux.py" install
  "$HOME/.local/bin/malgarin"
)
```

</details>

<details>
<summary><strong>Build from source</strong> · Install the latest <code>dev</code> build</summary>

```sh
(
  set -e
  repo=https://github.com/malgarin-browser/desktop.git
  git clone --depth 1 --branch dev "$repo" malgarin-desktop
  cd malgarin-desktop
  /usr/bin/python3 -m venv .venv
  make -f misc/Makefile PYTHON=.venv/bin/python install
  "$HOME/.local/bin/malgarin"
)
```

</details>

Both installs use `~/.local` and keep your default browser. Reopen from the app menu or run `~/.local/bin/malgarin`.

<details>
<summary><strong>Upgrade or remove</strong></summary>

Quit Malgarin and back up your profiles. This removes only the app:

```sh
/usr/bin/python3 -I ~/.local/lib/malgarin/install_linux.py uninstall
```

To upgrade, choose an install above. Start in a fresh directory if building from source.

</details>
