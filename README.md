# tripflow

Turn a list of addresses into an animated map of the trip between them — by road or by air.

Give it a config file listing the stops of one or more named trips, and
tripflow geocodes each address, builds a route between them (a great-circle
arc for a flight, real roads via [OSRM](https://project-osrm.org/) otherwise)
and renders an animated video/gif of a marker travelling along the route, with
labels popping up at named stops and the other trips shown in the background.

**Documentation: <https://tripflow.readthedocs.io>**

Type the addresses, click **Create animation**, and get a video: by road or by
air, on a flat map or a turning globe, with several trips and your own colors.

## Installation

Download the application for macOS (Apple silicon) or Windows from the
[releases](https://github.com/stefraynaud/tripflow/releases). There is nothing
else to install.

## For geeks

A command line, a browser version and a Python API (Python >= 3.10, and
[ffmpeg](https://ffmpeg.org/) for videos):

```bash
pip install .
tripflow --init-config mytrip.cfg    # writes a commented starter config
tripflow mytrip.cfg                  # renders it
tripflow --web                       # the application's interface, in the browser
```

See [`examples/`](examples/) for more, runnable end to end.

## License

Apache License 2.0 — see [LICENSE](LICENSE).
