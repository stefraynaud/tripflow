# Using the application

## The window

```{figure} ../_static/img/web.webp
:alt: The window, with the trips on the left and a preview on the right

A road trip and its preview. Map data © OpenStreetMap contributors.
```

| Where | What |
|---|---|
| Top bar | the config being edited, the **File** menu, the state (*unsaved changes*, *done*…), **⚙** and **Quit** |
| Left | the settings of the config, in tabs |
| Right | the buttons that run it, the results, and **Details** |

## A first trip

1. In the list at the top, choose **New config…**.
2. In the **Trips** tab, click **+ Add trip** and name it.
3. Choose **travel by**, then type the addresses, one row per stop. A label is
   what appears on the map.
4. Click **Check stops**: **Details** shows where each address was found.
5. Click **Preview image**, adjust, then **Create animation**.
6. **File → Save** keeps the config for next time.

A run uses what is on screen, saved or not.

## Trips and stops

```{image} ../_static/img/stops.webp
:alt: A trip unfolded, with its table of stops
:width: 75%
:align: center
```

- An **address** can also be coordinates, latitude then longitude in decimal
  degrees: `48.8584, 2.2945`.
- **Paste a whole list** into the table: each line becomes a row. A tab or `=`
  separates the address from its label, so two spreadsheet columns paste as is.
- **Enter** adds a row, **↑** and **↓** reorder, **×** removes.
- A folded trip sums itself up: number of stops, start, end and way of
  travelling.
- **trip to animate** picks one trip; with *all trips*, each one is rendered,
  several at a time.

## Settings

The **Output**, **Appearance** and **Timing** tabs hold everything a config can
set. The usual settings are shown and the others wait under **More options**.

The map is signed with tripflow's logo, in its upper left corner: **Appearance →
More options → tripflow logo** removes it.

```{image} ../_static/img/options.webp
:alt: The Appearance tab, with More options unfolded
:width: 65%
:align: center
```

A colored name marks a value that the file sets; **↺** puts it back to its
default. Hover over a name for an explanation, or see [Config keys](../reference/config.md).

## Themes

The **Themes** tab lists the built-in themes and yours. Unfold one to change its
colors, or **+ Add theme**, then choose it in **Appearance → theme**.

```{image} ../_static/img/theme-editor.webp
:alt: The Themes tab, with a custom theme being edited
:width: 65%
:align: center
```

## Running and results

| Button | Does |
|---|---|
| **Create animation** | renders the video or gif |
| **Preview image** | one picture of the whole route, much faster |
| **Check stops** | finds the addresses and routes, without drawing |
| **Cancel** | stops the run in progress |

**Quick draft** renders at low quality, to a file named `…_draft`, next to the
real output. While a run goes on, a bar shows the trip, the frame and the time
elapsed. When several trips are rendered at the same time, it counts those that
are done.

Images and videos appear on the right, each with **Open** and **Show in Finder**
(or Explorer). **Details** keeps the messages of the run, and unfolds by itself
on an error.

## Your files

A *config* is the file that holds your trips and settings. The application works
in the `Documents/tripflow` folder, and starts it with an example,
`tripflow.cfg`. Videos and images are written next to the config, unless
the **Output** tab says otherwise: choose a folder, give the files a name, and
see the names they will get. Missing folders are created.

The list at the top offers the configs of the folder and its direct subfolders.
**File → Open…** picks one anywhere on the disk, with the dialog of the system, **Save** (Ctrl+S, ⌘S on a Mac)
and **Save as…** write it.

## Settings of this computer

**⚙** edits what belongs to your computer rather than to a trip: the default way
of travelling, the routing servers, the language of the addresses, and how many
trips are rendered at once (lower it if the computer runs short of memory).

```{image} ../_static/img/settings.webp
:alt: The dialog of the settings of this computer
:width: 60%
:align: center
```

They apply to all your configs.

## Quitting

Close the window, or click **Quit**. tripflow asks before losing changes or
interrupting a render.
