# PyInstaller recipe for the desktop application:
#     pyinstaller --noconfirm packaging/tripflow.spec
# PyInstaller cannot cross-compile: run it on the system you target.
import os
import sys

from PyInstaller.utils.hooks import collect_data_files

from tripflow import __version__

a = Analysis(
    ["launch.py"],
    pathex=[os.path.dirname(SPECPATH)],  # an editable install is invisible to the analysis
    datas=collect_data_files("tripflow"),
    excludes=["tkinter", "IPython", "pytest"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="tripflow", console=False, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name="tripflow", upx=False)

if sys.platform == "darwin":
    app = BUNDLE(coll, name="tripflow.app", bundle_identifier="org.tripflow.desktop",
                 version=__version__, info_plist={"NSHighResolutionCapable": True})
