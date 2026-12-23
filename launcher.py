"""MINOR Windows launcher. The server listens only on the local computer."""
import atexit
import json
import logging
import os
import socket
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser
from contextlib import closing

from core.settings import APP_DATA, ROOT
from streamlit import config
from streamlit.web import bootstrap


def available_port():
    with closing(socket.socket()) as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def ready(port):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/_stcore/health", timeout=1) as response:
            return response.status == 200 and response.read().strip() == b"ok"
    except OSError:
        return False


def open_when_ready(port, existing=False):
    for _ in range(80):
        if ready(port):
            url = f"http://127.0.0.1:{port}"
            print(f"MINOR is ready at {url}", flush=True)
            if os.getenv("MINOR_NO_BROWSER") != "1":
                webbrowser.open(url)
            return True
        time.sleep(.25)
    if existing:
        print("MINOR is already running or starting. Check the first launcher window.")
    else:
        print("MINOR server did not become ready. See the launcher log for details.")
    return False


def run():
    import msvcrt

    os.environ.setdefault("STREAMLIT_BROWSER_GATHER_USAGE_STATS", "false")
    APP_DATA.mkdir(parents=True, exist_ok=True)
    lock = (APP_DATA / "launcher.lock").open("a+b")
    lock.seek(0)
    info = APP_DATA / "launcher.json"
    try:
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        lock.close()
        for _ in range(25):
            try:
                port = int(json.loads(info.read_text(encoding="utf-8"))["port"])
                if 1024 <= port < 65536:
                    open_when_ready(port, existing=True)
                    return
            except (OSError, ValueError, KeyError):
                time.sleep(.2)
        print("MINOR is already starting in another window.")
        return
    port = available_port()
    info.write_text(json.dumps({"port": port, "pid": os.getpid()}), encoding="utf-8")

    def cleanup():
        info.unlink(missing_ok=True)
        lock.close()

    atexit.register(cleanup)
    os.chdir(ROOT)
    print(f"Starting MINOR on loopback port {port}. Close this window or press Ctrl+C to stop.", flush=True)
    with (APP_DATA / "launcher.log").open("a", encoding="utf-8") as log:
        log.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} PID {os.getpid()} starting at 127.0.0.1:{port}\n")
        log.flush()
        handler = logging.StreamHandler(log)
        logging.getLogger().addHandler(handler)
        try:
            flags = {
                "server.address": "127.0.0.1", "server.port": port, "server.headless": True,
                "server.fileWatcherType": "none", "browser.gatherUsageStats": False,
                "logger.level": "warning",
            }
            bootstrap.load_config_options(flags)
            if config.get_option("server.address") != "127.0.0.1" or config.get_option("server.port") != port:
                raise RuntimeError("Loopback binding could not be configured")
            threading.Thread(target=open_when_ready, args=(port,), daemon=True).start()
            bootstrap.run(str(ROOT / "app.py"), False, [], flags)
        except Exception:
            traceback.print_exc(file=log)
            raise
        finally:
            logging.getLogger().removeHandler(handler)


if __name__ == "__main__":
    try:
        run()
    except KeyboardInterrupt:
        pass
    except Exception as exc:
        print(f"MINOR could not start ({type(exc).__name__}). See {APP_DATA / 'launcher.log'}", file=sys.stderr)
        raise SystemExit(1)

