# Command line

```bash
tripflow CONFIG [options]
```

`CONFIG` is a [config file](config.md). Flags override what it says, for that run
only; the [full list](../reference/cli.md) is in the reference.

## Choosing what to render

`--trip NAME` renders one trip. Without it, and without `trips.active` in the
file, every trip is rendered, each shown against the others, several at a time:
`--jobs` sets how many (`--jobs 1` for one after the other). The output
name must then tell them apart:

```bash
tripflow examples/multi_trip.cfg -o 'out_{trip}.mp4'
```

`{trip}` is the trip's name and `{trip_index}` its position in the file, which
also takes a format such as `{trip_index:02d}`.

## Choosing the kind of output

The suffix of `-o` picks the format: `.mp4` or `.mov` (need
{ref}`ffmpeg <ffmpeg>`) or `.gif`. A relative `-o` path starts in the current folder; without `-o`, files are
written next to the config.

| Flag | Result |
|---|---|
| (none) | the animation |
| `--snapshot` | one image of the whole route; a `.mp4` or `.gif` name from the config becomes `.png` |
| `--draft` | low resolution and frame rate, written to `<output>_draft` |
| `--dry-run` | finds the addresses and routes and prints a summary, without drawing |

## Following what happens

Only warnings and errors are printed. `-v` shows the progress of each step, `-vv`
adds details, `-q` keeps errors only.

## Examples

The [`examples/`](https://github.com/stefraynaud/tripflow/tree/main/examples)
folder holds runnable configs, with their geocoding caches:

```bash
tripflow examples/road_trip.cfg --snapshot -o road.png
tripflow examples/flight_mode.cfg --draft
tripflow examples/custom_theme.cfg --snapshot -o 'theme_{trip_index}.png'
```
