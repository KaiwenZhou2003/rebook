# PyInstaller 打包配置：生成 dist/rebook.app。请用 scripts/build_mac.sh 打包，不要直接运行。
import os

from PyInstaller.utils.hooks import collect_submodules

VERSION = os.environ.get("REBOOK_VERSION", "1.0.0")

# Python 的 _sysconfigdata 里记着打包机器上 Python 的安装路径（含用户名），换成中性路径再打包
import sys
import sysconfig
from pathlib import Path

_name = sysconfig._get_sysconfigdata_name()
_src = Path(__import__(_name).__file__).read_text()
WORK = Path(os.environ["REBOOK_WORK"])
_clean = WORK / "sanitized"
_clean.mkdir(parents=True, exist_ok=True)
(_clean / f"{_name}.py").write_text(_src.replace(sys.base_prefix, "/install").replace(str(Path.home()), "/home"))

a = Analysis(
    ["launcher.py"],
    pathex=[str(_clean.resolve())],
    datas=[("static", "static")],
    hiddenimports=collect_submodules("uvicorn") + collect_submodules("app"),
    excludes=["tkinter", "matplotlib", "numpy", "PIL", "pytest"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True, name="rebook", console=False,
    target_arch="arm64",
)
coll = COLLECT(exe, a.binaries, a.datas, name="rebook")
app = BUNDLE(
    coll,
    name="rebook.app",
    icon=str(WORK / "icon.icns"),
    bundle_identifier="io.github.kaiwenzhou2003.rebook",
    version=VERSION,
    info_plist={
        "CFBundleName": "智读伴侣",
        "CFBundleDisplayName": "智读伴侣",
        "CFBundleShortVersionString": VERSION,
        "CFBundleVersion": VERSION,
        "LSHasLocalizedDisplayName": True,
        "LSMinimumSystemVersion": "11.0",
        "LSApplicationCategoryType": "public.app-category.education",
        "NSHighResolutionCapable": True,
        "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True},
    },
)
