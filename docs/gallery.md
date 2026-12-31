# Gallery

What tripflow can draw, and how to get it in the application. The commands and
file excerpts are for those who prefer the [command line](guide/cli.md).

## A turning globe

Trips are drawn on a globe. On long ones it turns to follow the traveller, and
over short ones it stays still. The faint line is the way ahead, and the corner
shows the distance covered.

```{figure} _static/img/animation.webp
:alt: Animation of a flight from New York to Paris then Tokyo on a turning globe
:width: 100%

A small preview; the default output is 1920 × 1080 at 30 frames per second.
```

In the application: list far-apart cities, **travel by** *flight*, then
**Create animation**. Flights get NASA's satellite imagery and a yellow trail by
themselves.

```bash
tripflow examples/flight_mode.cfg --arc-height 0.03
```

## By road, on foot, by bike or by air

`mode = driving`, `walking` or `cycling` follows real roads and paths; `flight`
draws an arc.

```{figure} _static/img/road.webp
:alt: A road trip along the New England coast

Driving along the coast. Map data © OpenStreetMap contributors.
```

In the application: **travel by**, in each trip.

## Several trips on one map

Each trip can have its own `color`. The one being animated is drawn in front,
with its labels, and the others stay in the background.

```{figure} _static/img/context.webp
:alt: A trip from Boston to Providence, with a second trip further north

Map data © OpenStreetMap contributors.
```

In the application: **+ Add trip**, give it a **trail color**, and pick the one
to animate in **trip to animate**.

```ini
[appearance]
    theme = light

    [[context]]
        context_alpha = 0.8

[trips]
    active = Boston Loop
    [[Boston Loop]]
        mode = driving
        stops = """
            Boston, MA, USA = Boston
            Providence, RI, USA = Providence
            """
    [[Coastal Run]]
        mode = driving
        color = '#1d7874'
        stops = """
            Portland, ME, USA = Portland
            Portsmouth, NH, USA = Portsmouth
            """
```

## Themes

`light` and `dark` are built in, as is `satellite`, and you can write your own.
Here they are with `tiles = none`, where the theme also colors land and sea.

```{image} _static/img/themes.webp
:alt: The same trip in the light, dark and a custom sunset theme
```

In the application: **Appearance → theme**, and your own in the **Themes** tab.

```ini
[appearance]
    tiles = none
    theme = sunset

[themes]
    [[sunset]]
        trail = '#ff6b35'
        label_bg = '#2b1a0e'
        label_fg = '#ffe8cc'
        land = '#f4e1c1'
        ocean = '#355c7d'
        border = '#c06c84'
```

## Projections

```{image} _static/img/projections.webp
:alt: One long flight in the Mercator, orthographic and azimuthal projections
```

tripflow picks one for you. To force it: **Appearance → map projection**.

## More to try

| To | In the application | Command line |
|---|---|---|
| keep the camera on the traveller | **Appearance → camera follows** | `--follow` |
| write a title on the map | **Appearance → title** | `--title "Summer 2026"` |
| label every stop | **Appearance → More options → label every stop** | `--label-all` |
| pause longer at each stop | **Timing → pause at stops** | `--hold 2` |
| make a longer animation | **Timing → travel time** | `--duration 20` |
| remove tripflow's logo | **Appearance → More options → tripflow logo** | `--no-logo` |
| make a gif | **General → output file**, ending in `.gif` | `-o trip.gif` |
