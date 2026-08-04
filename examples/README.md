# Examples

Each example is runnable as-is (geocode caches are included, so no network
round-trip is needed to try them). Drop `--dry-run` to just print a summary
instead of rendering, or add `--snapshot` for a single static image instead
of a full animation.

| File | Shows | Run |
|---|---|---|
| [`quick_trip.csv`](quick_trip.csv) | The quick one-off mode: animate a CSV of stops with no config file at all | `tripflow examples/quick_trip.csv` |
| [`road_trip.cfg`](road_trip.cfg) | A single config-driven trip: labeled stops, dark theme, custom hold time | `tripflow --config examples/road_trip.cfg` |
| [`multi_trip.cfg`](multi_trip.cfg) | Two trips, neither set `active`: tripflow renders both in turn, each shown against the other as background context | `tripflow --config examples/multi_trip.cfg --snapshot` |
| [`flight_mode.cfg`](flight_mode.cfg) | `mode = flight`: a curved great-circle arc for a long-haul route instead of following roads | `tripflow --config examples/flight_mode.cfg` |
| [`custom_theme.cfg`](custom_theme.cfg) | Defining a theme inline (`[themes]`), a drop shadow on the trail, and muting context trips to one uniform color | `tripflow --config examples/custom_theme.cfg --snapshot` |

See `tripflow --help` for the full flag reference, or `tripflow --init-config mine.cfg` to generate a fully-commented starter config of your own.
