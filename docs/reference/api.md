# Python API

tripflow is first an application: these modules are what its command line and
page are built on, and they may change from one version to the next.

## Rendering a config

```python
from pathlib import Path

from tripflow.config import load_config
from tripflow.pipeline import run

path = Path("examples/road_trip.cfg")
cfg = load_config(path)
for output in run(cfg, config_path=path, snapshot=True):
    print("wrote", output)
```

{py:func}`~tripflow.pipeline.run` is a generator: nothing is rendered until you
iterate over it. Errors meant for the user, such as an invalid config or an
unknown address, are raised as `SystemExit`: catch it if your program must go on.
Messages go to the standard `logging` module.

A relative output is written next to `config_path`, or in the current folder
without one.

A config can also be built in memory, by giving `load_config` a dictionary shaped
like the file.

## Modules

### tripflow.pipeline

```{eval-rst}
.. automodule:: tripflow.pipeline
   :members: run, render_trip
```

### tripflow.config

```{eval-rst}
.. automodule:: tripflow.config
   :members: load_config, read_config_values, write_config, describe_configspec,
             build_settings, collect_trips, parse_stops, user_settings_path,
             read_user_settings, write_user_settings
```

### tripflow.model

```{eval-rst}
.. automodule:: tripflow.model
   :members: Step, Trip, Route
```

### tripflow.geocode

```{eval-rst}
.. automodule:: tripflow.geocode
   :members:
```

### tripflow.routing

```{eval-rst}
.. automodule:: tripflow.routing
   :members: build_route, build_timeline, add_overviews
```

### tripflow.render and tripflow.globe

```{eval-rst}
.. automodule:: tripflow.render
   :members: make_snapshot, make_animation, choose_projection

.. automodule:: tripflow.globe
   :members: make_globe_animation
```
