#!/usr/bin/python3
"""Local web dashboard for the e-ink display: serves the page, the live state and history.

Reads only files the display service writes (state, graph data and frame copy in
/dev/shm, hour summaries on the SD card); never talks to the devices. Writes two
small files the display picks up by itself: own device names, and a request to open
the pairing window again.

Only clients on the local network are answered. Requests are not logged (SD wear).

HTTPS only (port 443) with a certificate from the owner's own small CA; the page and
every data route need the dashboard password (see auth.py). Plain HTTP (ports 80 and
8080) only forwards to HTTPS and offers the CA certificate with install steps.
"""
import gzip
import hashlib
import ipaddress
import json
import os
import re
import socket
import ssl
import sys
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qs, urlsplit

import history_data
from auth import COOKIE_DAYS, COOKIE_NAME, Auth, Throttle

WEB_DIR = Path(__file__).resolve().parent
STATIC = {"/": ("index.html", "text/html; charset=utf-8"),
          "/app.js": ("app.js", "text/javascript; charset=utf-8"),
          "/app.css": ("app.css", "text/css; charset=utf-8"),
          "/icon.svg": ("icon.svg", "image/svg+xml"),
          "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
          "/icon-192.png": ("icon-192.png", "image/png"),
          "/icon-512.png": ("icon-512.png", "image/png"),
          "/icon-maskable-512.png": ("icon-maskable-512.png", "image/png"),
          "/apple-touch-icon.png": ("apple-touch-icon.png", "image/png")}
# No data, needed before logging in: styles and icons of the login and install pages, and
# the app manifest with its icons (browsers fetch those without the login cookie).
OPEN_ROUTES = {"/app.css", "/icon.svg", "/manifest.webmanifest", "/icon-192.png", "/icon-512.png",
               "/icon-maskable-512.png", "/apple-touch-icon.png"}
PAGE_ROUTES = {"/", "/index.html"}
REQUEST_TIMEOUT_S = 60  # idle connections and slow TLS handshakes are dropped
MAX_STREAMS = 8
STREAM_CHECK_S = 1.0
STREAM_PING_S = 15.0
NAME_MAX_CHARS = 16
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    # same-origin, not no-referrer: under no-referrer browsers send "Origin: null" with
    # form and fetch POSTs, which the same-origin check (login, renaming) must refuse.
    "Referrer-Policy": "same-origin",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
                               "script-src 'self'; connect-src 'self'; frame-ancestors 'none'",
}


class Config:
    def __init__(self, env=os.environ):
        shm = Path(env.get("EINKWEB_SHM_DIR", "/dev/shm/einkdisplay"))
        self.bind = env.get("EINKWEB_BIND", "0.0.0.0")
        self.port = int(env.get("EINKWEB_HTTPS_PORT", "443"))
        self.http_ports = [int(port) for port in env.get("EINKWEB_HTTP_PORTS", "80,8080").split(",") if port.strip()]
        tls = Path(env.get("EINKWEB_TLS_DIR", "/etc/einkweb"))
        self.tls_cert, self.tls_key, self.ca_cert = tls / "tls.crt", tls / "tls.key", tls / "ca.crt"
        self.auth_path = Path(env.get("EINKWEB_AUTH_PATH", tls / "auth.json"))
        self.state_path = shm / "state.json"
        self.history_path = shm / "history.json"
        self.frame_path = shm / "frame.png"
        self.summary_dir = Path(env.get("EINK_SUMMARY_DIR", "/var/lib/einkdisplay/history"))
        self.names_path = Path(env.get("EINK_NAMES_PATH", "/var/lib/einkweb/settings.json"))
        self.pair_request_path = self.names_path.with_name("pair-request")  # same as the display's
        self.static_dir = Path(env.get("EINKWEB_STATIC_DIR", WEB_DIR / "static"))
        # shared with the display: the language file lang/<language>.json, and the country
        self.language = env.get("EINK_LANGUAGE", "en")
        self.country = env.get("EINK_COUNTRY", "none")
        self.lang_dir = Path(env.get("EINKWEB_LANG_DIR", WEB_DIR / "lang" if (WEB_DIR / "lang").is_dir()
                                     else WEB_DIR.parent / "lang"))


def load_strings(lang_dir: Path, language: str, country: str) -> dict:
    """The web's texts for the language, plus what the page needs to format numbers and
    dates (locale) and to show or hide the capacity tariff (country)."""
    path = lang_dir / f"{language}.json"
    if not path.exists():
        available = ", ".join(sorted(p.stem for p in lang_dir.glob("*.json")))
        raise ValueError(f"unknown language {language!r}; available: {available}")
    strings = dict(json.loads(path.read_text(encoding="utf-8"))["web"])
    # numbers and dates as the language writes them; Dutch as written in Belgium or the Netherlands
    strings["locale"] = (f"nl-{country}" if country in ("BE", "NL") else "nl-NL") if language == "nl" else \
        {"en": "en-GB"}.get(language, language)
    strings["country"] = country
    strings["lang"] = language
    return strings


PLACEHOLDER = re.compile(r"\{\{(t\.\w+|lang|country|strings)\}\}")
PLACEHOLDER_ANY = re.compile(r"\{\{[\w.]+\}\}")


def translate(text: str, strings: dict, escape) -> str:
    """Fills {{t.key}}, {{lang}}, {{country}} and {{strings}} (all texts as JSON, safe
    inside a <script> tag); other placeholders stay for the request."""
    def fill(match):
        name = match.group(1)
        if name == "strings":
            return json.dumps(strings, ensure_ascii=False).replace("</", "<\\/")
        return escape(strings[name[2:]] if name.startswith("t.") else strings[name])
    return PLACEHOLDER.sub(fill, text)


def _json_escape(text: str) -> str:
    return json.dumps(text, ensure_ascii=False)[1:-1]


def is_local(address: str) -> bool:
    """Private, loopback or link-local addresses only (also IPv4 written as IPv6)."""
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_private or ip.is_loopback or ip.is_link_local


def clean_name(text) -> Optional[str]:
    """A device name as typed on the web: trimmed, printable, at most 16 characters; None if invalid."""
    if not isinstance(text, str):
        return None
    name = " ".join(text.split())
    if len(name) > NAME_MAX_CHARS or any(not ch.isprintable() for ch in name):
        return None
    return name


class Static:
    """The page's files, read and gzipped once; the login and install pages as templates."""

    def __init__(self, directory: Path, strings: dict):
        self.files = {}
        self.strings = strings
        self.templates = {name: translate((directory / f"{name}.html").read_text(encoding="utf-8"), strings, _html_escape)
                          for name in ("login", "certificaat") if (directory / f"{name}.html").exists()}
        for route, (name, content_type) in STATIC.items():
            path = directory / name
            if path.exists():
                body = path.read_bytes()
                if name.endswith((".html", ".webmanifest")):
                    escape = _html_escape if name.endswith(".html") else _json_escape
                    body = translate(body.decode("utf-8"), strings, escape).encode("utf-8")
                self.files[route] = (body, gzip.compress(body, 9), content_type,
                                     '"' + hashlib.sha256(body).hexdigest()[:16] + '"')


class CaFile:
    """The CA certificate that devices install, as DER (what iOS, Android and Windows
    expect from a download), with its fingerprints for checking by eye."""

    def __init__(self, path: Path):
        try:
            self.der = ssl.PEM_cert_to_DER_cert(path.read_text())
        except (OSError, ValueError):
            self.der = None
        self.sha256 = self._fingerprint(hashlib.sha256)
        self.sha1 = self._fingerprint(hashlib.sha1)
        self.name = (self.der and _common_name(self.der)) or f"Home dashboard {socket.gethostname()}"
        self.file_name = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in self.name.lower()) + ".crt"

    def _fingerprint(self, algorithm) -> str:
        if not self.der:
            return "–"
        digest = algorithm(self.der).hexdigest().upper()
        return ":".join(digest[i:i + 2] for i in range(0, len(digest), 2))


def _common_name(der: bytes) -> Optional[str]:
    """The first common name (OID 2.5.4.3) in a certificate: the issuer, which for our
    self-signed CA is its own name. Enough DER for this one field, no crypto library."""
    at = der.find(b"\x06\x03\x55\x04\x03")
    if at < 0 or at + 7 > len(der):
        return None
    length = der[at + 6]
    if length >= 0x80:
        return None
    try:
        return der[at + 7:at + 7 + length].decode() or None
    except UnicodeDecodeError:
        return None


def request_host(host_header: Optional[str]) -> str:
    """The host name from a Host header, without port; "" when it looks wrong."""
    host = (host_header or "").strip()
    if host.startswith("["):
        host = host[:host.find("]") + 1] if "]" in host else ""
    else:
        host = host.rsplit(":", 1)[0] if host.count(":") == 1 else host
    allowed = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-[]:")
    return host if host and len(host) <= 253 and set(host) <= allowed else ""


def https_url(host_header: Optional[str], port: int, path: str = "/") -> str:
    host = request_host(host_header) or socket.gethostname()
    return f"https://{host}{'' if port == 443 else f':{port}'}{path}"


def _html_escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


class Data:
    """Everything a request needs; shared between request threads."""

    def __init__(self, config: Config):
        self.config = config
        self.rows = history_data.RowCache(config.summary_dir)
        self._lock = threading.Lock()
        self._names_lock = threading.Lock()
        self._live = None

    def read_state(self) -> Optional[dict]:
        try:
            return json.loads(self.config.state_path.read_text())
        except (OSError, ValueError):
            return None

    def state_stamp(self):
        try:
            stat = self.config.state_path.stat()
            return stat.st_mtime_ns
        except OSError:
            return None

    def live(self) -> dict:
        """The display's state plus what the web computes from the hour summaries;
        computed once per state change, however many pages are open."""
        stamp = self.state_stamp()
        with self._lock:
            cached = self._live
            if cached and cached[0] == stamp and stamp is not None:
                return cached[1]
        live = self._compute_live()
        with self._lock:
            self._live = (stamp, live)
        return live

    def _compute_live(self) -> dict:
        state = self.read_state()
        if state is None:
            return {"state": None, "server_t": time.time()}
        with self._lock:
            self.rows.refresh()
            year_ago = state.get("t", time.time()) - 400 * 86400
            rows = self.rows.rows(year_ago)
            recent = [row for row in rows if row.t >= state.get("t", 0) - 2 * 86400]
            today = history_data.today(state, recent)
            volts = history_data.voltage_today(state, recent)
            grid_free = history_data.grid_free(self.graph(), state.get("t", time.time()))
            summary = state.get("summary") or {}
            meter = next((d for d in state.get("devices") or [] if d.get("role") == "meter"), {})
            peaks = history_data.monthly_peaks(rows, summary.get("peak_w"), state.get("t", time.time()),
                                               (meter.get("reading") or {}).get("monthly_power_peak_timestamp"))
        return {"state": state, "today": today, "voltage_today": volts, "grid_free": grid_free, "peaks": peaks, "server_t": time.time()}

    def graph(self) -> list:
        try:
            return json.loads(self.config.history_path.read_text())
        except (OSError, ValueError):
            return []

    def hours(self, days: int) -> list:
        with self._lock:
            self.rows.refresh()
            return history_data.hourly(self.rows.rows(time.time() - days * 86400))

    def days(self, days: int) -> list:
        with self._lock:
            self.rows.refresh()
            return history_data.daily(self.rows.rows(time.time() - days * 86400))[-days:]

    def set_name(self, device: str, name: str) -> bool:
        state = self.read_state() or {}
        known = {item.get("name") for item in state.get("devices") or []}
        known |= {item.get("name") for item in (state.get("pairing") or {}).get("items") or []}
        if device not in known:
            return False
        with self._names_lock:
            path = self.config.names_path
            try:
                names = json.loads(path.read_text()).get("names", {})
            except (OSError, ValueError, AttributeError):
                names = {}
            names[device] = name
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_name(path.name + ".tmp")
            temporary.write_text(json.dumps({"names": names}, indent=1, sort_keys=True))
            os.chmod(temporary, 0o644)  # the display service reads it
            os.replace(temporary, path)
        return True

    def request_pairing(self) -> bool:
        """Ask the display to open the pairing window again; False if nothing is left to pair."""
        items = ((self.read_state() or {}).get("pairing") or {}).get("items") or []
        if all(item.get("paired") for item in items):
            return False
        path = self.config.pair_request_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{time.time():.0f}\n")  # the display only looks at the change time
        os.chmod(path, 0o644)  # the display service reads it
        return True


class BaseHandler(BaseHTTPRequestHandler):
    server_version = "einkweb"
    sys_version = ""
    protocol_version = "HTTP/1.1"
    timeout = REQUEST_TIMEOUT_S
    static: Static = None
    ca: CaFile = None
    https_port = 443

    def setup(self):
        super().setup()
        if isinstance(self.request, ssl.SSLSocket):
            self.request.do_handshake()  # here, in the request's own thread, not in the accept loop

    def log_message(self, format, *args):  # no request log: it would wear the SD card
        pass

    def _headers(self, status, content_type, length=None, extra=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        if length is not None:
            self.send_header("Content-Length", str(length))
        for key, value in {**SECURITY_HEADERS, **(extra or {})}.items():
            self.send_header(key, value)
        self.end_headers()

    def _json(self, payload, status=HTTPStatus.OK):
        body = json.dumps(payload, separators=(",", ":")).encode()
        gzipped = len(body) > 1024 and "gzip" in self.headers.get("Accept-Encoding", "")
        if gzipped:
            body = gzip.compress(body, 6)
        self._headers(status, "application/json", len(body),
                      {"Cache-Control": "no-store", **({"Content-Encoding": "gzip"} if gzipped else {})})
        self.wfile.write(body)

    def _error(self, status, text=""):
        body = (text or status.phrase).encode()
        self._headers(status, "text/plain; charset=utf-8", len(body), {"Cache-Control": "no-store"})
        self.wfile.write(body)

    def _allowed(self) -> bool:
        if is_local(self.client_address[0]):
            return True
        self._error(HTTPStatus.FORBIDDEN, "local network only")
        return False

    def _html(self, body: str, status=HTTPStatus.OK, extra=None):
        payload = body.encode()
        self._headers(status, "text/html; charset=utf-8", len(payload), {"Cache-Control": "no-store", **(extra or {})})
        self.wfile.write(payload)

    def _redirect(self, location: str, status=HTTPStatus.SEE_OTHER, extra=None):
        self._headers(status, "text/plain; charset=utf-8", 0, {"Location": location, "Cache-Control": "no-store", **(extra or {})})

    def _static(self, route):
        body, gzipped, content_type, etag = self.static.files[route]
        if self.headers.get("If-None-Match") == etag:
            self._headers(HTTPStatus.NOT_MODIFIED, content_type, 0, {"ETag": etag})
            return
        use_gzip = "gzip" in self.headers.get("Accept-Encoding", "")
        payload = gzipped if use_gzip else body
        self._headers(HTTPStatus.OK, content_type, len(payload),
                      {"ETag": etag, "Cache-Control": "no-cache", **({"Content-Encoding": "gzip"} if use_gzip else {})})
        self.wfile.write(payload)

    def _shared(self, route) -> bool:
        """Routes on both HTTP and HTTPS: styles, icon, the CA certificate and its install page."""
        if route in OPEN_ROUTES and route in self.static.files:
            self._static(route)
        elif route == "/ca.crt" and self.ca and self.ca.der:
            self._headers(HTTPStatus.OK, "application/x-x509-ca-cert", len(self.ca.der),
                          {"Content-Disposition": f'attachment; filename="{self.ca.file_name}"', "Cache-Control": "no-cache"})
            self.wfile.write(self.ca.der)
        elif route == "/certificaat" and "certificaat" in self.static.templates:
            ca = self.ca or CaFile(Path("/nonexistent"))
            page = (self.static.templates["certificaat"]
                    .replace("{{https_url}}", _html_escape(https_url(self.headers.get("Host"), self.https_port)))
                    .replace("{{sha256}}", ca.sha256).replace("{{sha1}}", ca.sha1)
                    .replace("{{ca_name}}", _html_escape(ca.name)).replace("{{ca_file}}", _html_escape(ca.file_name)))
            self._html(page)
        else:
            return False
        return True

    def _same_origin(self) -> bool:
        origin = self.headers.get("Origin")
        if origin and urlsplit(origin).netloc != self.headers.get("Host"):
            self._error(HTTPStatus.FORBIDDEN, "other origin")
            return False
        return True


class RedirectHandler(BaseHandler):
    """Plain HTTP: the CA certificate and install steps; everything else moves to HTTPS."""

    def do_GET(self):
        if not self._allowed():
            return
        route = urlsplit(self.path).path
        if not self._shared(route):
            self._redirect(https_url(self.headers.get("Host"), self.https_port, self.path if self.path.startswith("/") else "/"),
                           HTTPStatus.MOVED_PERMANENTLY)

    def do_HEAD(self):
        self.do_GET()

    def do_POST(self):
        if self._allowed():
            self._error(HTTPStatus.FORBIDDEN, "https only")


class Handler(BaseHandler):
    data: Data = None
    auth: Auth = None
    throttle: Throttle = None
    streams = threading.BoundedSemaphore(MAX_STREAMS)

    def _cookie(self) -> Optional[str]:
        for part in (self.headers.get("Cookie") or "").split(";"):
            name, _, value = part.strip().partition("=")
            if name == COOKIE_NAME:
                return value
        return None

    def _logged_in(self) -> bool:
        return self.auth.cookie_valid(self._cookie())

    def _login_page(self, message="", status=HTTPStatus.OK, warn=False):
        configured = self.auth.configured
        if not configured:
            message, warn = self.static.strings["login_no_password"], True
        page = (self.static.templates.get("login", "{{message}}")
                .replace("{{message}}", _html_escape(message))
                .replace("{{message_class}}", "c-warn" if warn else "")
                .replace("{{disabled}}", "" if configured else "disabled"))
        self._html(page, status)

    def do_GET(self):
        if not self._allowed():
            return
        url = urlsplit(self.path)
        query = parse_qs(url.query)
        route = url.path
        if self._shared(route):
            return
        if route == "/login":
            if self._logged_in():
                return self._redirect("/")
            strings = self.static.strings
            return self._login_page(strings["login_wrong"] if "fout" in query else
                                    strings["login_busy"] if "druk" in query else "",
                                    warn="fout" in query or "druk" in query)
        if not self._logged_in():
            if route in PAGE_ROUTES:
                return self._redirect("/login")
            return self._error(HTTPStatus.UNAUTHORIZED, "login required")
        if route in self.static.files:
            return self._static(route)
        if route == "/api/live":
            return self._json(self.data.live())
        if route == "/api/graph":
            return self._json(self.data.graph())
        if route == "/api/hours":
            return self._json(self.data.hours(_int(query, "days", 7, 1, 31)))
        if route == "/api/days":
            return self._json(self.data.days(_int(query, "days", 30, 1, 400)))
        if route == "/api/events":
            return self._events()
        if route == "/frame.png":
            return self._frame()
        self._error(HTTPStatus.NOT_FOUND)

    def do_POST(self):
        if not self._allowed() or not self._same_origin():
            return
        route = urlsplit(self.path).path
        if route == "/login":
            return self._login()
        if route == "/logout":
            return self._redirect("/login", extra={"Set-Cookie": f"{COOKIE_NAME}=; Path=/; Max-Age=0; HttpOnly; Secure; SameSite=Lax"})
        if not self._logged_in():
            return self._error(HTTPStatus.UNAUTHORIZED, "login required")
        if route not in ("/api/name", "/api/pair"):
            return self._error(HTTPStatus.NOT_FOUND)
        if not self.headers.get("Content-Type", "").startswith("application/json"):
            return self._error(HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
        length = int(self.headers.get("Content-Length") or 0)
        if length > 2048:
            return self._error(HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
        try:
            request = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            return self._error(HTTPStatus.BAD_REQUEST)
        if route == "/api/pair":
            return self._pair()
        name = clean_name(request.get("own")) if isinstance(request, dict) else None
        if name is None:
            return self._error(HTTPStatus.BAD_REQUEST, f"naam: hoogstens {NAME_MAX_CHARS} tekens")
        if not self.data.set_name(request.get("device"), name):
            return self._error(HTTPStatus.NOT_FOUND, "onbekend apparaat")
        self._json({"ok": True})

    def _pair(self):
        if not self.data.request_pairing():
            return self._error(HTTPStatus.CONFLICT, "nothing to pair")
        self._json({"ok": True})

    def _login(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > 1024 or not self.headers.get("Content-Type", "").startswith("application/x-www-form-urlencoded"):
            return self._error(HTTPStatus.BAD_REQUEST)
        password = parse_qs(self.rfile.read(length).decode("utf-8", "replace")).get("password", [""])[0]
        if not self.auth.configured:
            return self._redirect("/login")
        ok = self.throttle.attempt(lambda: self.auth.check(password))
        if ok is None:
            return self._redirect("/login?druk=1")
        if not ok:
            return self._redirect("/login?fout=1")
        cookie = self.auth.new_cookie()
        self._redirect("/", extra={"Set-Cookie": f"{COOKIE_NAME}={cookie}; Path=/; Max-Age={COOKIE_DAYS * 86400}; "
                                                 "HttpOnly; Secure; SameSite=Lax"})

    def _frame(self):
        try:
            body = self.data.config.frame_path.read_bytes()
        except OSError:
            return self._error(HTTPStatus.NOT_FOUND)
        self._headers(HTTPStatus.OK, "image/png", len(body), {"Cache-Control": "no-store"})
        self.wfile.write(body)

    def _events(self):
        """Server-Sent Events: the live state, pushed each time the display writes it."""
        if not self.streams.acquire(blocking=False):
            return self._error(HTTPStatus.SERVICE_UNAVAILABLE, "too many open pages")
        try:
            self.close_connection = True
            self._headers(HTTPStatus.OK, "text/event-stream", None,
                          {"Cache-Control": "no-store", "Connection": "close", "X-Accel-Buffering": "no"})
            stamp, last_write = None, time.monotonic()
            while True:
                current = self.data.state_stamp()
                if current != stamp:
                    stamp = current
                    payload = json.dumps(self.data.live(), separators=(",", ":"))
                    self.wfile.write(f"data: {payload}\n\n".encode())
                    self.wfile.flush()
                    last_write = time.monotonic()
                elif time.monotonic() - last_write >= STREAM_PING_S:
                    self.wfile.write(b": ping\n\n")  # finds closed pages
                    self.wfile.flush()
                    last_write = time.monotonic()
                time.sleep(STREAM_CHECK_S)
        except (OSError, ValueError):
            pass  # the page was closed
        finally:
            self.streams.release()


def _int(query, key, default, low, high) -> int:
    try:
        return max(low, min(high, int(query.get(key, [default])[0])))
    except ValueError:
        return default


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    tls: Optional[ssl.SSLContext] = None

    def get_request(self):
        connection, address = self.socket.accept()
        if self.tls:  # the handshake itself runs in the request thread (Handler.setup)
            connection.settimeout(REQUEST_TIMEOUT_S)
            connection = self.tls.wrap_socket(connection, server_side=True, do_handshake_on_connect=False)
        return connection, address

    def handle_error(self, request, client_address):
        error = sys.exc_info()[1]
        if isinstance(error, (ssl.SSLError, ConnectionError, TimeoutError, socket.timeout)):
            return  # untrusted certificate, closed tab, port scan: normal, not worth a log line
        print(f"request failed: {error!r}")


def tls_context(config: Config) -> ssl.SSLContext:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(config.tls_cert, config.tls_key)
    return context


def _configure(config: Config) -> None:
    BaseHandler.static = Static(config.static_dir, load_strings(config.lang_dir, config.language, config.country))
    BaseHandler.ca = CaFile(config.ca_cert)
    BaseHandler.https_port = config.port
    Handler.data = Data(config)
    Handler.auth = Auth(config.auth_path)
    Handler.throttle = Throttle()


def make_server(config: Config, tls: Optional[ssl.SSLContext] = None) -> Server:
    """The dashboard itself; HTTPS when `tls` is given."""
    _configure(config)
    server = Server((config.bind, config.port), Handler)
    server.tls = tls
    return server


def make_redirect_server(config: Config, port: int) -> Server:
    return Server((config.bind, port), RedirectHandler)


def main() -> None:
    config = Config()
    try:
        tls = tls_context(config)
    except (OSError, ssl.SSLError) as error:
        print(f"no TLS certificate ({error}); issue one with tools/issue_cert.sh")
        sys.exit(1)
    server = make_server(config, tls)
    for port in config.http_ports:
        redirect = make_redirect_server(config, port)
        threading.Thread(target=redirect.serve_forever, kwargs={"poll_interval": 2}, daemon=True).start()
    if not Handler.auth.configured:
        print("no dashboard password yet: set one with sudo einkweb-password")
    print(f"web dashboard on https port {config.port}; http {', '.join(map(str, config.http_ports))} forwards")
    sys.stdout.flush()
    try:
        server.serve_forever(poll_interval=2)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
