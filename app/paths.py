"""程序文件和用户数据放在哪里。

- 从源码运行（./run.sh）：数据在项目下的 data/，配置在项目根目录的 .env。
- 打包成应用运行：数据和配置都在当前用户自己的目录下，每个用户互不影响：
    Mac：~/Library/Application Support/rebook/
    Windows：%APPDATA%\\rebook\\（即 C:\\Users\\用户名\\AppData\\Roaming\\rebook\\）
    Linux：~/.local/share/rebook/
- 设置环境变量 REBOOK_DATA_DIR 可以指定别的数据目录。
"""
import os
import sys
from pathlib import Path

FROZEN = getattr(sys, "frozen", False)

# 程序自带的文件（static/ 等）所在目录
APP_ROOT = Path(getattr(sys, "_MEIPASS", "")) if FROZEN else Path(__file__).resolve().parent.parent


def _user_data_dir() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "rebook"
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / "rebook"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "rebook"


if os.environ.get("REBOOK_DATA_DIR"):
    DATA_DIR = Path(os.environ["REBOOK_DATA_DIR"]).expanduser()
elif FROZEN:
    DATA_DIR = _user_data_dir()
else:
    DATA_DIR = APP_ROOT / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

# 大模型配置（API Key 等）
ENV_PATH = DATA_DIR / "config.env" if (FROZEN or os.environ.get("REBOOK_DATA_DIR")) else APP_ROOT / ".env"
