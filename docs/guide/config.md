# Config files

The [application](app.md) writes these files for you. To edit them by hand: a
config describes one or more trips and how to draw them, in
[configobj](https://configobj.readthedocs.io/) INI syntax. Anything you leave out
takes its default. All keys are listed in the
[reference](../reference/config.md).

```{important}
Colors starting with `#` must be quoted, otherwise `#` starts a comment.
```

## Trips

Each `[[name]]` under `[trips]` is a trip:

```ini
[general]
    output = out_{trip}.mp4

[trips]
    [[Boston Loop]]
        mode = driving
        color = '#2a9d8f'
        stops = """
            Boston, MA, USA = Boston
            Providence, RI, USA = Providence
            Boston, MA, USA = Back home
            """

    [[Coastal Run]]
        mode = driving
        stops = """
            Portland, ME, USA = Portland
            Portsmouth, NH, USA
            """
```

A trip needs at least two stops, one `address = label` per line. The label is
optional, and an address can appear more than once. A stop can also be written
as coordinates, latitude then longitude in decimal degrees:
`48.8584, 2.2945 = Paris`. It is used as is, without looking anything up.

`active` under `[trips]` picks the trip to animate; the others are drawn still,
in the background. Without it, each trip is rendered, several at a time
(`jobs` in `[rendering]`).

## Ways of travelling

`mode` is set per trip, or for all of them in `[routing]`:

- `flight` (the default): a great-circle arc, slightly bowed to tell a flight
  from its way back;
- `driving`, `walking`, `cycling`: real roads. Between two stops that no road
  connects, a straight line is drawn and a warning says so. If the road server
  can't be reached, the request is tried a few times, then the run stops with an
  error.

## Background map

With `tiles = auto` (the default), flights are drawn on NASA's Blue Marble
imagery and other trips on OpenStreetMap. A map with any road trip on it, a very
short flight, or a camera following closely also gets OpenStreetMap, as Blue
Marble (about 500 m a pixel) would be blurry. `bluemarble`, `osm`, `satellite`
or `none` (plain land and sea) force one.

On Blue Marble, the trail is yellow unless you choose a theme or a trip color.

The source of the map is credited in the lower left corner of images and videos,
and tripflow's logo signs the upper left one (`show_logo = False` removes it).

## Themes

`light`, `dark` (the default) and `satellite` are built in. Add your own, or
change one, under `[themes]`:

```ini
[appearance]
    theme = sunset

[themes]
    [[sunset]]
        trail = '#ff6b35'
        label_bg = '#2b1a0e'
        label_fg = '#ffe8cc'
        context_color = '#555555'
```

## Projections

With `projection = auto`, trips are drawn on a globe, whatever their length and
way of travelling. It turns to follow the traveller of a long trip and stays
still over a short one. A still image covering more than a hemisphere uses an
azimuthal view. `mercator`, `orthographic` and `azimuthal` force one.

The [gallery](../gallery.md#projections) compares them.

## Camera and timing

An animation opens on the overview, zooms to the trip being traced
(`zoom_to_trip`, when other trips are shown), pauses at labelled stops (`hold`)
and returns to the overview (`overview`). `duration` is the travel time, without
the pauses. `follow = True` keeps the camera on the traveller instead, with a
view `follow_window_km` wide.

The overview fits all the trips shown, so it is the same whichever one is
animated. On a globe, the camera never gets wider than that: on a long flight, it
follows the traveller, and both ends are not always in sight.

(settings-of-your-computer)=
## Settings of your computer

The default mode, the routing servers, the geocoding options and the number of
trips rendered at once can be set once
for all configs, with the **⚙** button of the [application](app.md) or in the settings
file:

| System | Settings file |
|---|---|
| macOS | `~/Library/Application Support/tripflow/settings.cfg` |
| Windows | `%LOCALAPPDATA%\tripflow\settings.cfg` |
| Linux | `~/.config/tripflow/settings.cfg` |

`tripflow --help` shows the location in use, and the `TRIPFLOW_SETTINGS`
environment variable changes it. A config or a flag overrides these settings.

```ini
[geocoding]
    lang = fr

[routing]
    mode = driving
```

## Map tiles

OpenStreetMap and Blue Marble tiles are kept in the cache folder of your computer
(on macOS, `~/Library/Caches/tripflow/tiles`), for as long as their server says,
and used again. The folder can be deleted at any time. Satellite imagery is
downloaded at each run.

(geocoding-cache)=
## Geocoding cache

Each address is looked up once, then kept in a JSON file next to the config,
named `<config>.<trip>.geocache.json`. To correct a place, edit its longitude and
latitude there, or remove its entry to look it up again.
