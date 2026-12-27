# tripflow

Turn a list of addresses into an animated map of the trip between them — by road or by air.

Give it an ordered list of stops (a CSV, or a config file with multiple named
trips) and tripflow geocodes each address, builds a route between them
(following real roads via [OSRM](https://project-osrm.org/), or a curved
great-circle arc for long-haul "flight" legs), and renders an animated
video/gif of a marker travelling along the route — with labels popping up at
named stops, and any other configured trips shown as faded lines in the
background for context.

## Features

- **Two ways to run it**: a single CSV/TSV of stops for a quick one-off
  animation, or a config file (configobj/INI syntax) defining one or more
  named trips with full control over routing, timing, and appearance.
- **Road or flight routing**: real road routing via an OSRM server (with a
  graceful fallback to a curved line if a road route can't be found), or a
  great-circle arc for trips that cross oceans/continents.
- **Long trips on a globe**: `appearance.projection = auto` (the default) keeps
  Mercator for regional trips and switches to an orthographic globe for long
  ones, turning to follow the traveller in animations (a still image of more
  than a hemisphere is azimuthal).
- **Zoom to the trip** (on by default, `--no-zoom-to-trip` to turn it off):
  `appearance.camera.zoom_to_trip` opens on all the trips, then zooms in on the
  one being traced, then back out.
- **Draft**: `--draft`, or the Draft box of the web interface, renders quickly
  at low resolution and frame rate to `<output>_draft`, leaving your settings
  and the real output alone.
- **Overview at both ends**: animations stay 2 s on the overview before leaving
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
  input, so repeat runs and tweaks don't re-hit the network.

## Installation

Requires Python >= 3.10. [ffmpeg](https://ffmpeg.org/) must be on your `PATH`
(or installed in the same environment) to render `.mp4`/`.mov` output; gif
output needs no external encoder.

```bash
pip install -e .
```

This installs the `tripflow` command.

## Quickstart

The fastest way to try it — no config file needed — is a CSV/TSV with an
`address` column (and an optional `label` column):

```csv
address,label
"Boston, MA, USA",Boston
"Hartford, CT, USA",Hartford
"New York, NY, USA",New York
```

```bash
tripflow stops.csv --snapshot -o preview.png   # quick static look
tripflow stops.csv                             # full animation -> tripflow.mp4
```

For anything beyond a single quick trip — multiple named trips, a custom
theme, routing/timing tweaks — use a config file:

```bash
tripflow --init-config mytrip.cfg   # writes a fully-commented starter config
tripflow --config mytrip.cfg
```

If a `tripflow.cfg` file exists in the current directory, it's picked up
automatically — `tripflow` on its own is then enough to render it.

## Web interface

```bash
tripflow --web                        # the .cfg files of the current folder
tripflow --web FOLDER
tripflow --web -c FOLDER/trips.cfg    # opens that file first
```

Opens a local page (127.0.0.1 only) to edit the `.cfg` files, check them, and
render snapshots or animations. `--port` and `--no-browser` adjust how it
starts; the Quit button (or Ctrl+C) stops it. The forms are generated from
[`tripflow/trips.ini`](tripflow/trips.ini), so types, choices and
defaults always match the command line. Relative paths in a config start at
`FOLDER`, or at the folder of `--config`.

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
        stops = """
            Boston, MA, USA = Boston
            Providence, RI, USA = Providence
            """

    [[Coastal Run]]
        stops = """
            Portland, ME, USA = Portland
            Portsmouth, NH, USA = Portsmouth
            """
```

Since neither trip is marked `active`, running `tripflow --config this.cfg`
renders both in turn (`out_Boston Loop.mp4`, `out_Coastal Run.mp4`), each
shown against the other as background context. Pick one instead with
`--trip NAME` (or set `active = NAME` under `[trips]`).

`stops` is plain text, one stop per line, so the same address can appear
more than once (e.g. a round trip back to the start). It can also be a path
to a CSV/TSV file instead (same `address`/`label` columns as the quick
one-off mode) -- if the value is an existing file, tripflow loads stops from
there rather than parsing it as inline text.

### Settings of your computer

The OSRM servers (`routing.osrm_url` for driving, `osrm_url_walking`,
`osrm_url_cycling`), `osrm_timeout`, `points_per_100km` and
the geocoding options (`geocoding.user_agent`, `lang`) can be set once, in a
user settings file whose location `tripflow --help` shows (or in the web
interface, behind ⚙). Their types and defaults are in
[`tripflow/settings.ini`](tripflow/settings.ini), those of trip configs in
`trips.ini`. A trip config or a flag still overrides them.

Each trip has a `mode`: `driving`, `walking`, `cycling` or `flight`. Trips that
don't say take `routing.mode`, a setting of your computer (`flight` by default). Walking and cycling
use the public servers of [FOSSGIS](https://routing.openstreetmap.de).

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
