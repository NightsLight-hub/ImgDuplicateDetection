"""Bind loopback and print the homepage URL."""

from __future__ import annotations

import socket
import threading
import webbrowser

import uvicorn

from img_copy_detector.config import load_settings
from img_copy_detector.web.app import create_app


def pick_port(host: str, preferred: int) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((host, preferred))
        return int(sock.getsockname()[1])


def main() -> None:
    settings = load_settings()
    app = create_app(settings)
    port = pick_port(settings.host, settings.port)
    url = f"http://{settings.host}:{port}/"
    print(f"操作台: {url}", flush=True)
    if settings.open_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host=settings.host, port=port, log_level="info")


if __name__ == "__main__":
    main()
