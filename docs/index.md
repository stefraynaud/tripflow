# tripflow

Make an animated map of your trip: type the addresses, click **Create
animation**, and get a video.

```{figure} _static/img/web.webp
:alt: The tripflow window: the stops of a trip on the left, the map on the right

The application with a road trip. Map data © OpenStreetMap contributors.
```

tripflow is an application for macOS and Windows.
**[Download it](https://github.com/stefraynaud/tripflow/releases)**, then follow
[Installation](install.md) and [Your first animation](quickstart.md). The
[gallery](gallery.md) shows what it can draw.

It finds each address, traces the route between them (real roads, or an arc for a
flight) and animates a marker travelling along it, with a label at each named
stop.

```{note}
If you like terminals and config files, there is also a
[command line](guide/cli.md), a [browser version](guide/python.md) and a
[Python API](reference/api.md).
```

```{toctree}
:hidden:
:caption: The application

install
quickstart
guide/app
gallery
```

```{toctree}
:hidden:
:caption: Advanced use

guide/python
guide/cli
guide/config
reference/cli
reference/config
reference/api
```

```{toctree}
:hidden:
:caption: Project

changelog
contributing
```
