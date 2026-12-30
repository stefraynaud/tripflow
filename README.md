# tripflow

Turn a list of addresses into an animated map of the trip between them — by road or by air.

Give it a config file listing the stops of one or more named trips, and
tripflow geocodes each address, builds a route between them (a great-circle
arc for a flight, real roads via [OSRM](https://project-osrm.org/) otherwise)
and renders an animated video/gif of a marker travelling along the route, with
labels popping up at named stops and the other trips shown in the background.

## Features

- **One config file**: configobj/INI syntax, defining one or more named trips
  with full control over routing, timing, and appearance.
- **A mode per trip**: `flight` (the default, a great-circle arc bowed just
  enough to tell a flight from its way back), `driving`, `walking` or
  `cycling` (real roads, or a straight line if no route is found).
- **Command line or web page**: `tripflow CONFIG` renders, `tripflow --web`
  edits and renders in the browser.
- **Long trips on a globe**: `appearance.projection = auto` (the default) keeps
  Mercator for regional trips and switches to an orthographic globe for long
  ones, turning to follow the traveller in animations (a still image of more
  than a hemisphere is azimuthal).
- **Zoom to the trip** (on by default, `--no-zoom-to-trip` to turn it off):
  `appearance.camera.zoom_to_trip` opens on all the trips, then zooms in on the
  one being traced, then back out.
- **Draft**: `--draft`, or the Quick draft box of the web interface, renders quickly
  at low resolution and frame rate to `<output>_draft`, leaving your settings
  and the real output alone.
- **Overview at both ends**: animations stay 1.1 s on the overview before leaving
  and after arriving (`--overview`, `timing.overview`; 0 for none).
- **Multiple trips per config**: any trip not currently animating is drawn
  as a static, faded line in the background for geographic context. If no
  trip is picked (no `--trip`, nothing set as `active`), tripflow renders
  *every* configured trip in turn.
- **Themes**: `light`, `dark`, and `satellite` are built in; define your own
  by adding a `[themes][[name]]` section to your config — no code required.
- **Static snapshot or full animation**: render a single image with
  `--snapshot` to iterate quickly before committing to a full video/gif render.
- **Geocoding cache**: addresses are geocoded once (via
  [Nominatim](https://nominatim.org/)) and cached to a JSON file next to your
  config, so repeat runs and tweaks don't re-hit the network.

## Installation

Requires Python >= 3.10. [ffmpeg](https://ffmpeg.org/) must be on your `PATH`
(or installed in the same environment) to render `.mp4`/`.mov` output; gif
output needs no external encoder.

```bash
pip install -e .
```

This installs the `tripflow` command.

## Quickstart

```bash
tripflow --init-config mytrip.cfg            # writes a fully-commented starter config
tripflow mytrip.cfg --snapshot -o preview.png   # quick static look
tripflow mytrip.cfg                          # full animation
```

`CONFIG` is the only required argument. `--trip NAME` picks one trip, `-o`
sets the output file, `--dry-run` only prints a summary.

## Web interface

```bash
tripflow --web                        # the .cfg files of the current folder
tripflow --web FOLDER
tripflow --web FOLDER/trips.cfg       # opens that file first
```

Opens a local page (127.0.0.1 only) to edit the `.cfg` files, check them, and
preview an image or create the animation. **Open…** picks a config anywhere on the disk;
stops are edited in a table (address and label), where a list can be pasted,
and ⚙ holds the settings of your computer. `--port` and `--no-browser` adjust how it
starts; the Quit button (or Ctrl+C) stops it. The forms are generated from
[`tripflow/trips.ini`](tripflow/trips.ini), so types, choices and
defaults always match the command line. Relative paths in a config start at
the folder of the config being edited.

## Desktop application

The same interface in a window of its own, without a terminal. Ready-made
builds for macOS (Apple silicon) and Windows are attached to the
[releases](https://github.com/stefraynaud/tripflow/releases) (see
[Releasing](#releasing)). To run it from the source:

```bash
pip install -e ".[desktop]"
python -m tripflow.desktop [FOLDER]
```

Without a folder, it works in `Documents/tripflow`, starting from the example
config. To package it as an application that carries Python and ffmpeg:

```bash
pip install -e ".[package]"
pyinstaller --noconfirm packaging/tripflow.spec
```

On macOS and Linux, `make app` does both in an environment of its own
(`.venv-desktop`); `make` alone lists the other shortcuts.

The result is in `dist/`: `tripflow.app` on macOS, a `tripflow` folder holding
the executable on Windows. PyInstaller cannot cross-compile, so build each one
on its own system. The application is not signed (other computers will warn
before opening it), and the ffmpeg it carries has its own license terms, to
respect if you distribute it.

## Releasing

Versions are `year.month.build`, such as `2026.12.1` (no leading zero).

1. Describe the version in [`CHANGES.md`](CHANGES.md), under `## 2026.12.1`, and
   commit it to `main`.
2. Tag that commit and push the tag:

   ```bash
   git tag v2026.12.1
   git push origin v2026.12.1
   ```

GitHub Actions then builds both applications and publishes the release, with
that section as its description and the two archives as its assets.

## Configuration

Config files use [configobj](https://configobj.readthedocs.io/) INI syntax.
Every available key, its type, and its default lives in
[`tripflow/trips.ini`](tripflow/trips.ini) — anything you omit
falls back to that default, and any matching `--flag` on the command line
overrides both for that run. A minimal config with two trips:

```ini
[general]
    output = out_{trip}.mp4

[appearance]
    theme = dark

[trips]
    [[Boston Loop]]
        mode = driving
        stops = """
            Boston, MA, USA = Boston
            Providence, RI, USA = Providence
            """

    [[Coastal Run]]
        mode = driving
        stops = """
            Portland, ME, USA = Portland
            Portsmouth, NH, USA = Portsmouth
            """
```

Since neither trip is marked `active`, running `tripflow this.cfg`
renders both in turn (`out_Boston Loop.mp4`, `out_Coastal Run.mp4`), each
shown against the other as background context. Pick one instead with
`--trip NAME` (or set `active = NAME` under `[trips]`).

`stops` is plain text, one `address = label` per line (the label is optional),
so the same address can appear more than once (e.g. a round trip back to the
start).

### Settings of your computer

The default mode (`routing.mode`), the OSRM servers (`routing.osrm_url` for
driving, `osrm_url_walking`, `osrm_url_cycling`), `osrm_timeout`,
`points_per_100km` and the geocoding options (`geocoding.user_agent`, `lang`)
can be set once, in a user settings file whose location `tripflow --help` shows (or in the web
interface, behind ⚙). Their types and defaults are in
[`tripflow/settings.ini`](tripflow/settings.ini), those of trip configs in
`trips.ini`. A trip config or a flag still overrides them.

By default, driving routes come from the public OSRM server, walking and
cycling ones from the servers of [FOSSGIS](https://routing.openstreetmap.de).

### Themes

```ini
[themes]
    [[sunset]]
        trail = '#ff6b35'
        label_bg = '#2b1a0e'
        label_fg = '#ffe8cc'
        context_color = '#555555'

[appearance]
    theme = sunset
```

Any key you don't set falls back to that theme's own default, or `trail`'s
color for `point`. `context_color` defaults to `inherit` (each background
trip keeps its own `color`, or the theme's `trail`); set it to a hex color
to mute every background trip to one uniform shade instead.

See [`examples/`](examples/) for more, runnable end to end.

## Command-line reference

Run `tripflow --help` for the full flag list — every flag maps to a config
key (shown in its help text) and overrides it for that run only.

## License

Apache License 2.0 — see [LICENSE](LICENSE).
