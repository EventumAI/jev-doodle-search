"""A local page for the search: draw the logo, watch Jev find it.

    python server.py                      # key from TYPESAFE_API_KEY or ./.env
    python server.py --env-file ~/.env    # or point at another file
    open http://localhost:8765

The page streams each step of find_logo.search() as it happens.
"""

import argparse
import base64
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from queue import Queue

import cv2
import numpy as np

import find_logo

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = {
    "/": ("static/index.html", "text/html; charset=utf-8"),
    "/puzzle.jpg": ("puzzle.jpg", "image/jpeg"),
}


def make_handler(key, image):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def do_GET(self):
            if self.path == "/api/info":
                height, width = image.shape[:2]
                return self.send_json({"width": width, "height": height})
            if self.path not in STATIC:
                return self.send_error(404)
            name, kind = STATIC[self.path]
            with open(os.path.join(HERE, name), "rb") as handle:
                data = handle.read()
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            if self.path != "/api/find":
                return self.send_error(404)
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            raw = base64.b64decode(body["sketch"].split(",", 1)[-1])
            sketch = cv2.imdecode(np.frombuffer(raw, "uint8"), cv2.IMREAD_COLOR)
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            events = Queue()

            def run():
                try:
                    find_logo.search(sketch, image, key, on_event=events.put)
                except find_logo.ProviderStop as error:
                    events.put({"type": "error", "message": str(error)})
                except Exception as error:  # report anything else to the page
                    events.put({"type": "error", "message": "%s: %s" % (type(error).__name__, error)})
                events.put(None)

            threading.Thread(target=run, daemon=True).start()
            while True:
                event = events.get()
                if event is None:
                    break
                self.wfile.write((json.dumps(event) + "\n").encode())
                self.wfile.flush()

        def send_json(self, value):
            data = json.dumps(value).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    return Handler


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--env-file")
    parser.add_argument("--puzzle", default=os.path.join(HERE, "puzzle.jpg"))
    args = parser.parse_args()
    image = cv2.imread(args.puzzle)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(find_logo.load_key(args.env_file), image))
    print("Open http://localhost:%d" % args.port)
    server.serve_forever()


if __name__ == "__main__":
    main()
