# PyInstaller recipe for the desktop application:
#     pyinstaller --noconfirm packaging/tripflow.spec
# PyInstaller cannot cross-compile: run it on the system you target.
import os
import runpy
import sys

from PyInstaller.utils.hooks import collect_data_files

from tripflow import __version__

# drawn here; PyInstaller turns the PNG into .icns or .ico (with Pillow)
icon = os.path.join(workpath, "icon.png")
runpy.run_path(os.path.join(SPECPATH, "..", "tripflow", "logo.py"))["save"](icon)

a = Analysis(
    ["launch.py"],
    pathex=[os.path.dirname(SPECPATH)],  # an editable install is invisible to the analysis
    # the license and source offer of the ffmpeg the application carries
    datas=collect_data_files("tripflow") + [("ffmpeg/*.txt", "licenses")],
    excludes=["tkinter", "IPython", "pytest"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="tripflow", console=False, upx=False,
          icon=icon)
coll = COLLECT(exe, a.binaries, a.datas, name="tripflow", upx=False)

if sys.platform == "darwin":
    app = BUNDLE(coll, name="tripflow.app", bundle_identifier="org.tripflow.desktop",
                 icon=icon,
                 version=__version__, info_plist={"NSHighResolutionCapable": True})
