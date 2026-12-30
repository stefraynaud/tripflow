"""Print the section of CHANGES.md for a version: the release's description.

    python .github/release_notes.py 2026.12.1"""

import sys
from pathlib import Path

version = sys.argv[1]
notes, found = [], False
for line in (Path(__file__).parent.parent / "CHANGES.md").read_text(encoding="utf-8").splitlines():
    if line.startswith("## "):
        found = line[3:].strip() == version
    elif found:
        notes.append(line)
text = "\n".join(notes).strip()
if not text:
    sys.exit(f"CHANGES.md has no section '## {version}'")
print(text)
print("""
---

The applications include [ffmpeg](https://ffmpeg.org/), a separate program under
the GNU General Public License. Its license, where the executables come from and
how to get their source code are in the `ffmpeg-*.txt` files below.""")
