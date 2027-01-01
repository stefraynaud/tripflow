# Changes

## 2027.1.1

- Windows application: it starts again when extracted from a downloaded zip. It
  failed with `Failed to resolve Python.Runtime.Loader.Initialize`.

## 2026.12.3

- Without a background map, the still image of a short trip is no longer off
  center, with its start out of the frame.
- On the globe, maps are drawn smoothly and from more detailed tiles.
- The application keeps its list of fonts, and no longer spends many seconds
  building it again at each start and each run.
- A stop can be written as coordinates in decimal degrees, `48.8584, 2.2945`.
- OpenStreetMap and Blue Marble tiles are kept on disk and used again.
- Maps are drawn on a globe by default, short road trips included, with sharper
  imagery where the view comes close. `mercator` still gives the flat map.
- When zooming from an overview, every trip opens on the same one.
- tripflow's logo and name sign the upper left corner (`show_logo`).
- When there are several trips, they are rendered at the same time, up to three
  by default ("trips rendered at once" in the settings, `--jobs`).
- When the road server can't be reached, the request is tried again and the run
  then stops with an error, instead of drawing straight lines. A straight line is
  still drawn between stops that no road connects.

## 2026.12.2

- macOS application: new addresses can be looked up again. In 2026.12.1, this
  failed with `CERTIFICATE_VERIFY_FAILED`.

## 2026.12.1

First release.

- Desktop application for macOS (Apple silicon) and Windows.
- Animated maps of one or more trips from lists of addresses, as mp4, mov or gif,
  and still images.
- Flight, driving, walking and cycling trips.
- Mercator, globe and azimuthal projections, chosen automatically for long trips.
- Zoom to the traced trip, camera following the traveller, overview at both ends.
- Light, dark and satellite themes, and your own.
- NASA Blue Marble imagery for flights, OpenStreetMap otherwise, credited on the
  map; flights have a yellow trail unless a theme is chosen.
- Videos and images are written next to the config file.
- An Output tab chooses their folder and names; the application opens and saves
  configs with the dialogs of the system.
- For advanced use: command line, browser version and Python API.
