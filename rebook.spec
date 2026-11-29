# PyInstaller 打包配置，Mac 和 Windows 共用。
# 请用 scripts/build_mac.sh 或 scripts/build_windows.ps1 打包，不要直接运行。
#   Mac：生成 rebook.app
#   Windows：生成 rebook/ 文件夹（里面是 rebook.exe），再由 Inno Setup 做成安装程序
import os
import sys
import sysconfig
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

NAME = "智读伴侣"
VERSION = os.environ.get("REBOOK_VERSION", "1.0.0")
WORK = Path(os.environ.get("REBOOK_WORK", "build")).resolve()
WORK.mkdir(parents=True, exist_ok=True)
IS_MAC = sys.platform == "darwin"
IS_WIN = sys.platform == "win32"

pathex = []
if not IS_WIN:
    # Python 的 _sysconfigdata 里记着打包机器上 Python 的安装路径（含用户名），换成中性路径再打包
    _name = sysconfig._get_sysconfigdata_name()
    _src = Path(__import__(_name).__file__).read_text(encoding="utf-8")
    _clean = WORK / "sanitized"
    _clean.mkdir(parents=True, exist_ok=True)
    (_clean / f"{_name}.py").write_text(
        _src.replace(sys.base_prefix, "/install").replace(str(Path.home()), "/home"), encoding="utf-8")
    pathex.append(str(_clean))

version_file = None
if IS_WIN:
    # exe 的「属性 → 详细信息」和任务管理器里显示的名字、版本
    nums = tuple(int(x) for x in (VERSION.split(".") + ["0"] * 4)[:4])
    version_file = WORK / "version_info.txt"
    version_file.write_text(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={nums}, prodvers={nums}, mask=0x3f, flags=0x0, OS=0x40004,
                    fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('080404b0', [
      StringStruct('FileDescription', '{NAME}'),
      StringStruct('ProductName', '{NAME}'),
      StringStruct('FileVersion', '{VERSION}'),
      StringStruct('ProductVersion', '{VERSION}'),
      StringStruct('InternalName', 'rebook'),
      StringStruct('OriginalFilename', 'rebook.exe')])]),
    VarFileInfo([VarStruct('Translation', [2052, 1200])])
  ]
)
""", encoding="utf-8")

a = Analysis(
    ["launcher.py"],
    pathex=pathex,
    datas=[("static", "static")],
    hiddenimports=collect_submodules("uvicorn") + collect_submodules("app"),
    excludes=["tkinter", "matplotlib", "numpy", "PIL", "pytest"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True, name="rebook", console=False,
    target_arch="arm64" if IS_MAC else None,
    icon="assets/icon.ico" if IS_WIN else None,
    version=str(version_file) if version_file else None,
)
coll = COLLECT(exe, a.binaries, a.datas, name="rebook")

if IS_MAC:
    app = BUNDLE(
        coll,
        name="rebook.app",
        icon=str(WORK / "icon.icns"),
        bundle_identifier="io.github.kaiwenzhou2003.rebook",
        version=VERSION,
        info_plist={
            "CFBundleName": NAME,
            "CFBundleDisplayName": NAME,
            "CFBundleShortVersionString": VERSION,
            "CFBundleVersion": VERSION,
            "LSHasLocalizedDisplayName": True,
            "LSMinimumSystemVersion": "11.0",
            "LSApplicationCategoryType": "public.app-category.education",
            "NSHighResolutionCapable": True,
            "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True},
        },
    )
