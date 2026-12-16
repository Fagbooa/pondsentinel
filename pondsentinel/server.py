"""
Local dashboard. Standard library only, bound to 127.0.0.1.

There is no login, so it must never listen on a network address. Other sites
open in the same browser are kept out by checking Host (DNS rebinding) and
Origin (cross-site forms) on every request that matters. Pages contain no
JavaScript, and the content security policy forbids any.
"""

from __future__ import annotations

import os
import re
import tempfile
import threading
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from . import views
from .service import Service, ServiceError, UnknownPond, parse_timestamp, pond_now
from .store import Store
from .water import WaterReading

MAX_UPLOAD = 64 * 1024 * 1024    # ten minutes of mono 48 kHz audio, with room
MAX_FORM = 64 * 1024
WEB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")

SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'self'; img-src 'self'; "
                               "form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    # Not "no-referrer": that makes browsers send "Origin: null" on our own forms.
    "Referrer-Policy": "same-origin",
    "Cache-Control": "no-store",
}


class HttpError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def parse_multipart(content_type: str, body: bytes) -> dict[str, bytes]:
    """Fields of a multipart/form-data body. File names are ignored on purpose."""
    m = re.search(r'boundary="?([^";]{1,70})"?', content_type)
    if not m:
        raise HttpError(400, "The form was not sent correctly.")
    fields: dict[str, bytes] = {}
    for part in body.split(b"--" + m.group(1).encode("latin-1"))[1:-1]:
        head, sep, value = part.partition(b"\r\n\r\n")
        name = re.search(rb'[;\s]name="([^"]*)"', head)
        if sep and name:
            fields[name.group(1).decode("utf-8", "replace")] = value[:-2]   # trailing CRLF
    return fields


def _number(form: dict[str, str], name: str, label: str) -> float | None:
    raw = form.get(name, "").strip().replace(",", ".")
    if not raw:
        return None
    try:
        return float(raw)
    except ValueError:
        raise ServiceError(f"{label} must be a number, or blank if not measured.") from None


class Handler(BaseHTTPRequestHandler):
    server_version = "PondSentinel"
    sys_version = ""
    timeout = 60
    server: "DashboardServer"

    # --- plumbing

    def log_message(self, fmt: str, *args) -> None:
        if not self.server.quiet:
            super().log_message(fmt, *args)

    def _respond(self, status: int, body: bytes, ctype: str, **headers: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in {**SECURITY_HEADERS, **headers}.items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _html(self, page: str, status: int = 200) -> None:
        self._respond(status, page.encode("utf-8"), "text/html; charset=utf-8")

    def _redirect(self, location: str) -> None:
        self._respond(HTTPStatus.SEE_OTHER, b"", "text/plain", Location=location)

    def _check_host(self) -> str:
        host = self.headers.get("Host", "")
        port = self.server.server_port
        if host not in (f"127.0.0.1:{port}", f"localhost:{port}"):
            raise HttpError(403, "This dashboard only answers on this computer.")
        return host

    def _check_origin(self, host: str) -> None:
        origin = self.headers.get("Origin")
        site = self.headers.get("Sec-Fetch-Site")
        if (origin is not None and origin != f"http://{host}") or (
            site is not None and site not in ("same-origin", "none")
        ):
            raise HttpError(403, "Requests from other sites are refused.")

    def _body(self, limit: int) -> bytes:
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            length = -1
        if length < 0:
            raise HttpError(411, "The request has no length.")
        if length > limit:
            # Read some of what is coming so the browser can show this message
            # instead of a dropped connection.
            left = min(length, 4 * limit)
            while left > 0:
                chunk = self.rfile.read(min(left, 1 << 16))
                if not chunk:
                    break
                left -= len(chunk)
            raise HttpError(413, f"That is too large. The limit is {limit // (1 << 20) or 1} MB; "
                                 "use a shorter or mono recording, or `pondsentinel ingest`.")
        body = self.rfile.read(length)
        if len(body) != length:
            raise HttpError(400, "The upload was cut short. Try again.")
        return body

    def _dispatch(self, route) -> None:
        try:
            host = self._check_host()
            if self.command == "POST":
                self._check_origin(host)
            with Store(self.server.db_path) as store:
                route(Service(store))
        except HttpError as e:
            self.close_connection = True
            self._html(views.error_page(e.status, str(e)), e.status)
        except UnknownPond as e:
            self._html(views.error_page(404, str(e)), 404)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            self.close_connection = True
        except Exception:
            self.log_error("unhandled error on %s", self.path)
            self.server.handle_error(self.request, self.client_address)
            self.close_connection = True
            self._html(views.error_page(500, "Something went wrong. The terminal has the details."), 500)

    # --- routes

    def do_GET(self) -> None:
        self._dispatch(self._get)

    do_HEAD = do_GET

    def do_POST(self) -> None:
        self._dispatch(self._post)

    def _get(self, service: Service) -> None:
        url = urlsplit(self.path)
        if url.path == "/":
            return self._html(views.home(service))
        if url.path == "/static/style.css":
            with open(os.path.join(WEB_DIR, "style.css"), "rb") as f:
                return self._respond(200, f.read(), "text/css; charset=utf-8")
        m = re.fullmatch(r"/pond/([A-Za-z0-9_-]{1,20})", url.path)
        if m:
            done = parse_qs(url.query).get("done", [""])[0]
            return self._html(views.pond_page(service, m.group(1), done=done))
        raise HttpError(404, "There is no such page.")

    def _post(self, service: Service) -> None:
        path = urlsplit(self.path).path
        if path == "/ponds":
            return self._add_pond(service)
        m = re.fullmatch(r"/pond/([A-Za-z0-9_-]{1,20})/(recordings|replies)", path)
        if not m:
            raise HttpError(404, "There is no such page.")
        pond_id, what = m.groups()
        service.pond(pond_id)
        if what == "recordings":
            self._add_recording(service, pond_id)
        else:
            self._add_reply(service, pond_id)

    def _urlencoded(self) -> dict[str, str]:
        try:
            text = self._body(MAX_FORM).decode("utf-8")
            return {k: v[0] for k, v in parse_qs(text, max_num_fields=30).items()}
        except ValueError:
            raise HttpError(400, "The form was not sent correctly.") from None

    def _add_pond(self, service: Service) -> None:
        form = self._urlencoded()
        try:
            pond = service.add_pond(
                form.get("pond", ""), form.get("species", ""), form.get("language", ""),
                form.get("phone"), form.get("start"), simulated="simulated" in form,
            )
        except ServiceError as e:
            return self._html(views.home(service, error=str(e), form=form), 400)
        self._redirect(f"/pond/{pond['id']}")

    def _add_reply(self, service: Service, pond_id: str) -> None:
        form = self._urlencoded()
        try:
            service.record_reply(form.get("text", ""), pond_id=pond_id)
        except ServiceError as e:
            return self._html(views.pond_page(service, pond_id, error=str(e), form=form), 400)
        self._redirect(f"/pond/{pond_id}?done=reply#replies")

    def _add_recording(self, service: Service, pond_id: str) -> None:
        ctype = self.headers.get("Content-Type", "")
        if not ctype.startswith("multipart/form-data"):
            raise HttpError(415, "Send the recording with the form on the pond page.")
        # One at a time: each holds the whole recording in memory.
        with self.server.upload_lock:
            fields = parse_multipart(ctype, self._body(MAX_UPLOAD))
            audio = fields.pop("wav", b"")
            form = {k: v.decode("utf-8", "replace") for k, v in fields.items()}
            try:
                result = self._ingest(service, pond_id, audio, form)
            except ServiceError as e:
                return self._html(views.pond_page(service, pond_id, error=str(e), form=form), 400)
        done = "recording"
        if any("clipped" in w for w in result.warnings):
            done = "clipped"
        elif result.warnings:
            done = "no-oxygen"
        self._redirect(f"/pond/{pond_id}?done={done}")

    def _ingest(self, service: Service, pond_id: str, audio: bytes, form: dict[str, str]):
        if not audio:
            raise ServiceError("Choose a WAV file first.")
        when: datetime = parse_timestamp(form.get("time") or pond_now())
        water = WaterReading(
            do_mg_l=_number(form, "do", "Dissolved oxygen"),
            temp_c=_number(form, "temp", "Temperature"),
            ph=_number(form, "ph", "pH"),
            tan_mg_l=_number(form, "tan", "Total ammonia"),
        )
        # The uploaded file name is never used. Files are kept beside the
        # database, on this computer, and only if the person asked for that.
        folder = os.path.join(os.path.splitext(os.path.abspath(self.server.db_path))[0]
                              + "-recordings", pond_id)
        os.makedirs(folder, exist_ok=True)
        fd, temp = tempfile.mkstemp(suffix=".part", dir=folder)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(audio)
            keep = os.path.join(folder, when.strftime("%Y%m%dT%H%M%S") + ".wav") \
                if "keep" in form else None
            result = service.ingest(pond_id, temp, when, water, stored_path=keep)
            if keep:
                os.replace(temp, keep)
            return result
        finally:
            if os.path.exists(temp):
                os.unlink(temp)


class DashboardServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, db_path: str, port: int, quiet: bool = False):
        self.db_path = db_path
        self.quiet = quiet
        self.upload_lock = threading.Lock()
        super().__init__(("127.0.0.1", port), Handler)


def make_server(db_path: str, port: int, quiet: bool = False) -> DashboardServer:
    return DashboardServer(db_path, port, quiet)
