"""Serve the frontend and proxy /api requests to local FastAPI without CORS changes."""
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
BACKEND = "http://127.0.0.1:8000"
MAX_PROXY_BODY = 1_000_000

class FrontendHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def do_POST(self):
        if not self.path.startswith("/api/"):
            self.send_error(404, "Not found"); return
        try: length = int(self.headers.get("Content-Length", "0"))
        except ValueError: self.send_error(400, "Invalid content length"); return
        if length < 0 or length > MAX_PROXY_BODY: self.send_error(413, "Request body too large"); return
        body = self.rfile.read(length)
        request = Request(f"{BACKEND}{self.path.removeprefix('/api')}", data=body, headers={"Content-Type": self.headers.get("Content-Type", "application/json"), "Accept": "application/json"}, method="POST")
        try:
            with urlopen(request, timeout=600) as response: self._write_response(response.status, response.headers.get("Content-Type", "application/json"), response.read())
        except HTTPError as error: self._write_response(error.code, error.headers.get("Content-Type", "application/json"), error.read())
        except (URLError, TimeoutError, OSError):
            self._write_response(502, "application/json", b'{"detail":"Could not reach FastAPI at http://127.0.0.1:8000. Start the backend and try again."}')

    def _write_response(self, status, content_type, body):
        self.send_response(status); self.send_header("Content-Type", content_type); self.send_header("Content-Length", str(len(body))); self.send_header("Cache-Control", "no-store"); self.end_headers(); self.wfile.write(body)

    def log_message(self, format, *args):
        # The request body and provider credentials are never written to access logs.
        super().log_message(format, *args)

if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", 5173), FrontendHandler)
    print("BugRepro frontend: http://127.0.0.1:5173")
    print("FastAPI proxy target: http://127.0.0.1:8000")
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally: server.server_close()
