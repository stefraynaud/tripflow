# Install with Python

For the command line, for Linux, or to work from the source. It needs Python 3.10
or later.

```bash
git clone https://github.com/stefraynaud/tripflow.git
cd tripflow
pip install .
```

This installs the `tripflow` command: see [Command line](cli.md).

(ffmpeg)=
## ffmpeg

Videos (`.mp4`, `.mov`) are encoded by [ffmpeg](https://ffmpeg.org/), which must
be on your `PATH` or installed in the same environment, for instance with
`conda install -c conda-forge ffmpeg`. Gifs and still images don't need it.

## The interface in your browser

The same interface as the [application](app.md):

```bash
tripflow --web                        # the .cfg files of the current folder
tripflow --web FOLDER
tripflow --web FOLDER/trips.cfg       # opens that file first
```

The page is served to your own computer only (`127.0.0.1`), on port 8765.
`--port` changes it (0 for any free one) and `--no-browser` keeps the browser
closed. The **Quit** button, or Ctrl+C in the terminal, stops it.

## The application from the source

```bash
pip install -e ".[desktop]"
python -m tripflow.desktop [FOLDER]
```
