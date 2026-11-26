import argparse
import threading
import urllib.request
import webbrowser

import uvicorn

from app import DIST, ORIGIN, PORT, app


def running_studio():
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(ORIGIN, timeout=1) as response:
            return response.headers.get("X-Sentinel-Studio")
    except OSError:
        return None


class StudioServer(uvicorn.Server):
    def __init__(self, *, open_browser):
        super().__init__(uvicorn.Config(app, host="127.0.0.1", port=PORT, access_log=False))
        self.open_browser = open_browser

    async def startup(self, sockets=None):
        await super().startup(sockets=sockets)
        if self.started:
            print(f"菌子哨兵工作台  {ORIGIN}", flush=True)
            if self.open_browser:
                threading.Thread(target=webbrowser.open, args=(ORIGIN,), daemon=True).start()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--open", action="store_true")
    args = parser.parse_args()
    if not (DIST / "index.html").is_file():
        raise SystemExit("前端构建产物缺失。请在工作台源码目录执行 npm ci 和 npm run build。")
    version = running_studio()
    if version == "2":
        if args.open:
            webbrowser.open(ORIGIN)
    elif version == "1":
        raise SystemExit(f"旧版工作台占用 {ORIGIN}。请关闭旧启动窗口后重试。")
    else:
        StudioServer(open_browser=args.open).run()
