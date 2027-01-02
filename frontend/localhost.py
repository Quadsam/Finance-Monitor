import hashlib
import http.server
import json
import os
from pathlib import Path
import secrets
import tempfile
import threading
import webbrowser

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
VAULT = DATA / "finance.vault"
TOKEN = secrets.token_hex(32)
LOCK = threading.Lock()
LIMIT = 25_000_000
ASSETS = {
    "/": ("Open.html", "text/html; charset=utf-8"),
    "/dist/vault.js": ("dist/vault.js", "text/javascript; charset=utf-8"),
    "/dist/app.js": ("dist/app.js", "text/javascript; charset=utf-8"),
    "/dist/style.css": ("dist/style.css", "text/css"),
    "/dist/400Regular.ttf": ("dist/400Regular.ttf", "font/ttf"),
    "/dist/700Bold.ttf": ("dist/700Bold.ttf", "font/ttf"),
}


def revision(content):
    return '"' + hashlib.sha256(content).hexdigest() + '"'


def store(path, content):
    file = tempfile.NamedTemporaryFile(dir=DATA, delete=False)
    try:
        with file:
            file.write(content)
            file.flush()
            os.fsync(file.fileno())
        os.replace(file.name, path)
    finally:
        Path(file.name).unlink(missing_ok=True)


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def allowed(self):
        host = f"127.0.0.1:{self.server.server_port}"
        if self.headers.get("Host") != host:
            return False
        if self.command == "GET" and self.path in ASSETS:
            return True
        if self.headers.get("Sec-Fetch-Site") != "same-origin":
            return False
        if self.command == "POST" and self.headers.get("Origin") != "http://" + host:
            return False
        token = self.headers.get("X-Session-Token", "")
        return token.isascii() and secrets.compare_digest(token, TOKEN)

    def respond(self, content, kind="application/octet-stream", tag=None):
        self.send_response(200)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Content-Type", kind)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                         "img-src data:; font-src 'self'; connect-src 'self'; "
                         "frame-ancestors 'none'; form-action 'none'; base-uri 'none'")
        if tag:
            self.send_header("ETag", tag)
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self):
        if not self.allowed():
            return self.send_error(403)
        try:
            if self.path in ASSETS:
                name, kind = ASSETS[self.path]
                content = (ROOT / name).read_bytes()
                if self.path == "/":
                    content = content.replace(b"SESSION_TOKEN", TOKEN.encode())
                return self.respond(content, kind)
            if self.path == "/api/status":
                status = json.dumps({"exists": VAULT.is_file()})
                return self.respond(status.encode(), "application/json")
            if self.path == "/api/vault":
                content = VAULT.read_bytes()
                return self.respond(content, tag=revision(content))
            self.send_error(404)
        except OSError:
            self.send_error(500)

    def do_POST(self):
        if not self.allowed() or self.path != "/api/vault":
            return self.send_error(403)
        if self.headers.get("Content-Type") != "application/octet-stream":
            return self.send_error(415)
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return self.send_error(400)
        if not 50 <= length <= LIMIT:
            return self.send_error(413)
        self.connection.settimeout(30)
        content = self.rfile.read(length)
        if len(content) != length or not content.startswith(bytes([67,79,86,69,48,49])):
            return self.send_error(400)
        try:
            with LOCK:
                if VAULT.exists():
                    old = VAULT.read_bytes()
                    if self.headers.get("If-Match") != revision(old):
                        return self.send_error(412)
                    store(DATA / "previous.vault", old)
                elif self.headers.get("If-None-Match") != "*":
                    return self.send_error(412)
                store(VAULT, content)
            self.respond(b"", tag=revision(content))
        except OSError:
            self.send_error(500)


def main():
    DATA.mkdir(mode=0o700, exist_ok=True)
    with (DATA / "server.lock").open("a+b") as guard:
        try:
            guard.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(guard.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise SystemExit("Close any existing dashboard console and check folder permissions.")
        with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            address = f"http://127.0.0.1:{server.server_port}/"
            print(address, " Keep this window open. Ctrl+C stops the server.", flush=True)
            webbrowser.open(address)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass


if __name__ == "__main__":
    main()
