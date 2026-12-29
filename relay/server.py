"""Serve one local, synthetic desk. No file listing, proxy routes or remote bind."""

from __future__ import annotations

import argparse
import json
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from .cases import ROOT
from .desk import Desk, reports, review
from .ledger import LedgerError, Store
from .meko import MekoError
from .model import ModelError
from .preview import experiment as preview
from .reviews import StaleReview
from .workshop import handoff, release_record

DIST = ROOT / "web" / "dist"
MAX_REQUEST = 8192
TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".woff2": "font/woff2",
    ".png": "image/png",
}


class Handler(BaseHTTPRequestHandler):
    server_version = "Relay"
    sys_version = ""

    def log_message(self, *args):
        # Some clients include raw paths, query strings and tokens in request logs.
        pass

    def reply(self, status, result, mime=None):
        data = (
            json.dumps(result, allow_nan=False, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            if mime is None
            else result
        )
        self.send_response(status)
        self.send_header("Content-Type", mime or "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; script-src 'self'; connect-src 'self'; style-src 'self' 'unsafe-inline'; "
            "font-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
        )
        self.end_headers()
        self.wfile.write(data)

    def _local(self):
        host = self.headers.get("Host")
        if host not in {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}:
            return False
        if self.headers.get("Origin") not in (None, "http://" + host):
            return False
        return self.headers.get("Sec-Fetch-Site") in (None, "same-origin", "none")

    def _handle(self):
        if not self._local():
            return self.reply(403, {"error": "local_only"})
        path = urlsplit(self.path).path
        desk = self.server.desk
        if self.command == "POST":
            if (
                self.headers.get("X-Relay-Desk") != "1"
                or self.headers.get_content_type() != "application/json"
                or self.headers.get("Transfer-Encoding")
            ):
                return self.reply(403, {"error": "invalid_request"})
            size = int(self.headers.get("Content-Length", "-1"))
            if not 1 <= size <= MAX_REQUEST:
                return self.reply(413, {"error": "size"})
            body = json.loads(self.rfile.read(size).decode("utf-8"))
            if not isinstance(body, dict):
                raise ValueError("invalid")
            if path == "/api/run":
                return self.reply(200, desk.process(body))
            if path == "/api/cancel":
                return self.reply(200, desk.cancel_review(body))
            if path == "/api/handoff":
                return self.reply(200, handoff(body))
            if path == "/api/handoff-live":
                return self.reply(200, desk.teach_live(body))
            if path == "/api/review":
                return self.reply(200, review(body))
            if path == "/api/preview-live":
                return self.reply(200, desk.preview_live(body))
            if path == "/api/preview":
                return self.reply(200, preview(body))
            return self.reply(404, {"error": "unknown_route"})
        if path == "/api/release":
            return self.reply(200, release_record())
        if path == "/api/desk":
            return self.reply(200, desk.menu())
        if path == "/api/history":
            return self.reply(200, desk.history())
        if path == "/api/reports":
            return self.reply(200, reports())
        if re.fullmatch(r"/api/history/[a-f0-9]{32}", path):
            row = desk.store.detail(path.rsplit("/", 1)[1])
            return self.reply(200 if row else 404, row or {"error": "not_found"})
        if path in ("/", "/index.html"):
            path = "/index.html"
        elif not re.fullmatch(r"/(?:assets/[\w.-]+\.(?:js|css|woff2|svg|png)|relay\.svg)", path, re.ASCII):
            return self.reply(404, {"error": "unknown_route"})
        file = (self.server.dist / path[1:]).resolve()
        if not file.is_relative_to(self.server.dist) or not file.is_file() or file.suffix not in TYPES:
            return self.reply(404, {"error": "not_built"})
        return self.reply(200, file.read_bytes(), TYPES[file.suffix])

    def do_GET(self):
        try:
            self._handle()
        except (TimeoutError, ConnectionError):
            pass
        except MekoError as err:
            self.reply(503, {"error": err.code, "source": "meko"})
        except ModelError:
            self.reply(503, {"error": "local_model_offline"})
        except LedgerError:
            self.reply(503, {"error": "ledger_unavailable"})
        except StaleReview:
            self.reply(409, {"error": "review_expired_or_changed"})
        except (ValueError, UnicodeError, TypeError, KeyError, RecursionError):
            self.reply(400, {"error": "invalid_input"})
        except Exception:
            self.reply(500, {"error": "unexpected"})

    do_POST = do_GET


class LocalServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port, desk, dist=DIST):
        self.dist = Path(dist).resolve()
        self.desk = desk
        super().__init__(("127.0.0.1", port), Handler)

    def get_request(self):
        connection, addr = super().get_request()
        connection.settimeout(12)
        return connection, addr


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=18450)
    parser.add_argument("--db", type=Path, default=ROOT / ".local/desk.sqlite3")
    parser.add_argument("--postgres", action="store_true", help="Use the process variable RELAY_PG_DSN")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--offline", action="store_true", help="Never read .env or the private Meko snapshot")
    group.add_argument(
        "--live", type=int, default=0, metavar="N", help="Allow up to N opt-in live synthetic requests (1-48)"
    )
    args = parser.parse_args()
    if not 0 <= args.live <= 48 or not 1024 <= args.port <= 65535:
        parser.error("Choose port 1024–65535 and at most 48 online runs.")
    if not (DIST / "index.html").is_file():
        parser.error("Build the desk first. Run npm ci and npm run build in web/")
    try:
        store = Store(args.db, dsn=os.environ.get("RELAY_PG_DSN", "") if args.postgres else None)
        desk = Desk(store, cloud=not args.offline, max_live=args.live)
        with LocalServer(args.port, desk) as server:
            print(
                f"Relay on http://127.0.0.1:{args.port} using {store.backend}. Live limit {args.live}",
                flush=True,
            )
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    except (LedgerError, OSError):
        raise SystemExit("Could not open the local database or port.") from None


if __name__ == "__main__":
    main()
