"""桌面应用入口（Mac / Windows）：在后台启动本地服务，再用原生窗口打开界面。

打包：scripts/build_mac.sh（Mac）、scripts/build_windows.ps1（Windows）
直接试运行：.venv/bin/python launcher.py
"""
import socket
import sys
import threading
import time

from app.paths import DATA_DIR, FROZEN

APP_NAME = "智读伴侣"
PREFERRED_PORT = 18790  # 固定端口，阅读器设置等存在浏览器里的偏好才能保留


def _redirect_logs():
    """打包后没有终端，把输出写到数据目录下的日志里，方便排查问题。"""
    log_dir = DATA_DIR / "logs"
    log_dir.mkdir(exist_ok=True)
    f = open(log_dir / "rebook.log", "a", buffering=1, encoding="utf-8")
    sys.stdout = sys.stderr = f


def _pick_port() -> int:
    for port in (PREFERRED_PORT, 0):
        s = socket.socket()
        try:
            s.bind(("127.0.0.1", port))
            return s.getsockname()[1]
        except OSError:
            continue
        finally:
            s.close()
    raise RuntimeError("找不到可用端口")


def main():
    if FROZEN:
        _redirect_logs()

    import uvicorn
    import webview

    from app.main import app

    port = _pick_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.05)

    webview.create_window(
        APP_NAME, f"http://127.0.0.1:{port}/",
        width=1360, height=880, min_size=(960, 640), text_select=True,
    )
    webview.start(private_mode=False, storage_path=str(DATA_DIR / "webview"))
    server.should_exit = True


if __name__ == "__main__":
    main()
