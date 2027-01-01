# Installation

Download the application for macOS (Apple silicon) or Windows from the
[releases](https://github.com/stefraynaud/tripflow/releases), and unzip it. There
is nothing else to install.

## First start

The application is not signed, so your system warns before opening it:

- **macOS**: open it once, dismiss the warning, then allow it under
  System Settings → Privacy & Security.
- **Windows**: in the SmartScreen dialog, choose *More info*, then *Run anyway*.

On Windows, `tripflow.exe` needs the `_internal` folder beside it: move the whole
`tripflow` folder, and make a shortcut to the program if you like.

If version 2026.12.3 stops with `Failed to resolve
Python.Runtime.Loader.Initialize`, delete the extracted folder, open the
properties of the zip, tick **Unblock**, and extract it again.

## Internet connection

Making a map needs a connection: tripflow looks up addresses
([Nominatim](https://nominatim.org/)), roads ([OSRM](https://project-osrm.org/))
and the background map (OpenStreetMap, or NASA's imagery for flights) online.
These are shared public services: keep your use modest. Images and videos credit
the source of the map in their lower left corner: keep it when you publish them.

The imagery is provided by NASA's Global Imagery Browse Services (GIBS), part of
NASA's Earth Science Data and Information System (ESDIS).

## ffmpeg

To make videos, the application carries [ffmpeg](https://ffmpeg.org/), under the
GNU General Public License. Its license and source code offer are attached to
each release and included in the application.

## Other systems

On Linux, or to use tripflow from a terminal, see
[Install with Python](guide/python.md).
