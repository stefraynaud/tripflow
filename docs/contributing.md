# Development

## From the source

```bash
pip install -e ".[desktop]"
tripflow --web examples
python -m tripflow.desktop
```

There is no test suite: check a change by running it on a copy of `examples/`,
and look at the page or the image it produces.

## Documentation

```bash
pip install -e ".[docs]"
python -m sphinx -W -b html docs docs/_build/html
```

`make docs` does the same on macOS and Linux. The option and key references are
generated from the code and the specs. The images in `docs/_static/img` are
versioned: keep them few and small, and replace them only when what they show has
changed. The screenshots of the page are taken on a copy of `examples/`, so that
no personal path or trip appears in them.

## Packaging

```bash
pip install -e ".[package]"
pyinstaller --noconfirm packaging/tripflow.spec
```

On macOS and Linux, `make app` does both in an environment of its own
(`.venv-desktop`); `make` alone lists the other shortcuts.

The result is in `dist/`: `tripflow.app` on macOS, a `tripflow` folder holding
the executable on Windows. PyInstaller cannot cross-compile, so build each one on
its own system. The application is not signed, and the ffmpeg it carries has its
own license terms, to respect if you distribute it.

## Releasing

Versions are `year.month.build`, such as `2026.12.1` (no leading zero).

1. Describe the version in `CHANGES.md`, under `## 2026.12.1`, and commit it to
   `main`.
2. Tag that commit and push the tag:

   ```bash
   git tag v2026.12.1
   git push origin v2026.12.1
   ```

GitHub Actions then builds both applications and publishes the release, with that
section as its description and the two archives as its assets.
