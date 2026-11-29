"""程序文件和用户数据放在哪里。

- 从源码运行（./run.sh）：数据在项目下的 data/，配置在项目根目录的 .env。
- 打包成 Mac 应用运行：数据和配置都在当前用户自己的
  ~/Library/Application Support/rebook/ 下，每个用户互不影响。
- 设置环境变量 REBOOK_DATA_DIR 可以指定别的数据目录。
"""
import os
import sys
from pathlib import Path

FROZEN = getattr(sys, "frozen", False)

# 程序自带的文件（static/ 等）所在目录
APP_ROOT = Path(getattr(sys, "_MEIPASS", "")) if FROZEN else Path(__file__).resolve().parent.parent

if os.environ.get("REBOOK_DATA_DIR"):
    DATA_DIR = Path(os.environ["REBOOK_DATA_DIR"]).expanduser()
elif FROZEN:
    DATA_DIR = Path.home() / "Library" / "Application Support" / "rebook"
else:
    DATA_DIR = APP_ROOT / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

# 大模型配置（API Key 等）
ENV_PATH = DATA_DIR / "config.env" if (FROZEN or os.environ.get("REBOOK_DATA_DIR")) else APP_ROOT / ".env"
