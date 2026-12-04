import http.client
import json
import shutil
import socket
import ssl
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.parse import urlencode

import server
import settings
from auth import Auth, new_auth
from server import Config, clean_name, https_url, is_local, make_redirect_server, make_server, tls_context

DEVICE = "battery-A1B2C3"
PASSWORD = "zonnepaneel"
FAST = {"n": 16, "r": 8, "p": 1}  # cheap scrypt for tests


def config_in(root: Path) -> Config:
    return Config({"EINKWEB_SHM_DIR": str(root / "shm"), "EINKWEB_BIND": "127.0.0.1", "EINKWEB_HTTPS_PORT": "0",
                   "EINK_SUMMARY_DIR": str(root / "history"), "EINK_NAMES_PATH": str(root / "web" / "settings.json"),
                   "EINKWEB_STATIC_DIR": str(Path(server.WEB_DIR) / "static"), "EINKWEB_TLS_DIR": str(root / "tls")})


class AddressTest(unittest.TestCase):
    def test_home_network_addresses_are_local(self):
        # Then private, loopback and IPv4-in-IPv6 addresses are allowed
        self.assertTrue(all(map(is_local, ["192.168.1.3", "10.0.0.2", "127.0.0.1", "::1", "::ffff:192.168.1.9"])))

    def test_internet_addresses_are_not_local(self):
        # Then public addresses are refused
        self.assertFalse(any(map(is_local, ["8.8.8.8", "2a00:1450::1", "::ffff:8.8.8.8", "nonsense"])))


class NameTest(unittest.TestCase):
    def test_spaces_are_tidied(self):
        # Then extra spaces disappear
        self.assertEqual(clean_name("  Garage   links "), "Garage links")

    def test_too_long_or_control_characters_are_refused(self):
        # Then both are invalid
        self.assertEqual((clean_name("x" * 17), clean_name("a\x00b")), (None, None))


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        root = Path(self.directory.name)
        (root / "shm").mkdir()
        (root / "tls").mkdir()
        (root / "shm" / "state.json").write_text(json.dumps(
            {"v": 1, "t": 1_796_140_000, "devices": [{"name": DEVICE, "reading": {}}], "summary": {"peak_w": 1400}}))
        self.auth_path = root / "tls" / "auth.json"
        self.auth_path.write_text(json.dumps(new_auth(PASSWORD, FAST)))
        self.names_path = root / "web" / "settings.json"
        self.pair_request_path = root / "web" / "pair-request"
        self.httpd = make_server(config_in(root))
        server.Handler.throttle.MAX_WAIT_S = 0.0
        self.cookie = Auth(self.auth_path).new_cookie()
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.directory.cleanup()

    def exchange(self, method, path, body=None, headers=None, logged_in=True):
        connection = http.client.HTTPConnection("127.0.0.1", self.httpd.server_port, timeout=5)
        headers = dict(headers or {})
        if logged_in:
            headers["Cookie"] = f"other=1; einkweb={self.cookie}"
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        data = response.read()
        connection.close()
        return response, data

    def request(self, method, path, body=None, headers=None, logged_in=True):
        response, data = self.exchange(method, path, body, headers, logged_in)
        return response.status, data

    def login(self, password):
        response, _ = self.exchange("POST", "/login", urlencode({"password": password}),
                                    {"Content-Type": "application/x-www-form-urlencoded"}, logged_in=False)
        return response

    def test_the_live_state_is_served(self):
        # When the page asks for the live state
        status, body = self.request("GET", "/api/live")

        # Then it gets the display's state
        self.assertEqual((status, json.loads(body)["state"]["v"]), (200, 1))

    def test_a_name_set_on_the_web_is_saved_for_the_display(self):
        # When a battery is renamed
        status, _ = self.request("POST", "/api/name", json.dumps({"device": DEVICE, "own": "Garage"}),
                                 {"Content-Type": "application/json"})

        # Then the names file holds it
        self.assertEqual((status, json.loads(self.names_path.read_text())["names"][DEVICE]), (200, "Garage"))

    def test_an_unknown_device_cannot_be_named(self):
        # When a name is sent for a device the display does not know
        status, _ = self.request("POST", "/api/name", json.dumps({"device": "battery-XXXX", "own": "X"}),
                                 {"Content-Type": "application/json"})

        # Then it is refused and nothing is written
        self.assertEqual((status, self.names_path.exists()), (404, False))

    def test_another_website_cannot_change_a_name(self):
        # When a request comes from a page on another origin
        status, _ = self.request("POST", "/api/name", json.dumps({"device": DEVICE, "own": "X"}),
                                 {"Content-Type": "application/json", "Origin": "https://evil.example"})

        # Then it is refused
        self.assertEqual(status, 403)

    def write_pairing(self, *items):
        state_path = Path(self.directory.name) / "shm" / "state.json"
        state = json.loads(state_path.read_text())
        state["pairing"] = {"active": False, "remaining_s": 0,
                            "items": [{"name": name, "paired": paired} for name, paired in items]}
        state_path.write_text(json.dumps(state))

    def ask_pairing(self, **options):
        return self.request("POST", "/api/pair", "{}", {"Content-Type": "application/json"}, **options)[0]

    def test_pairing_can_be_started_again_for_an_unpaired_device(self):
        # Given the display lists a battery that is not paired
        self.write_pairing((DEVICE, False))

        # When pairing is started from the web
        status = self.ask_pairing()

        # Then the request file for the display is written
        self.assertEqual((status, self.pair_request_path.exists()), (200, True))

    def test_pairing_is_not_started_when_everything_is_paired(self):
        # Given every listed device is paired
        self.write_pairing((DEVICE, True))

        # When pairing is started from the web
        status = self.ask_pairing()

        # Then it is refused and nothing is written
        self.assertEqual((status, self.pair_request_path.exists()), (409, False))

    def test_starting_pairing_needs_the_password(self):
        # Given an unpaired battery
        self.write_pairing((DEVICE, False))

        # When pairing is started without logging in
        status = self.ask_pairing(logged_in=False)

        # Then it is refused and nothing is written
        self.assertEqual((status, self.pair_request_path.exists()), (401, False))

    def test_another_website_cannot_start_pairing(self):
        # Given an unpaired battery
        self.write_pairing((DEVICE, False))

        # When the request comes from a page on another origin
        status = self.request("POST", "/api/pair", "{}",
                              {"Content-Type": "application/json", "Origin": "https://evil.example"})[0]

        # Then it is refused and nothing is written
        self.assertEqual((status, self.pair_request_path.exists()), (403, False))

    def test_the_display_watches_the_file_the_web_writes(self):
        # Given the web and the display read the same names setting
        names = str(Path(self.directory.name) / "web" / "settings.json")

        # Then both use the same pairing request file
        self.assertEqual(settings.load({"EINK_NAMES_PATH": names}).pair_request_path, self.pair_request_path)

    def test_unknown_paths_are_not_found(self):
        # Then a path outside the API gives 404
        self.assertEqual(self.request("GET", "/etc/passwd")[0], 404)

    def test_the_data_needs_the_password(self):
        # When a program on the network asks for data without logging in
        statuses = [self.request("GET", path, logged_in=False)[0]
                    for path in ("/api/live", "/api/events", "/api/hours", "/frame.png", "/app.js")]

        # Then every data route refuses
        self.assertEqual(set(statuses), {401})

    def test_the_app_manifest_and_icons_load_without_logging_in(self):
        # When a browser fetches the manifest and its icons without the login cookie
        status, body = self.request("GET", "/manifest.webmanifest", logged_in=False)
        icons = [self.request("GET", icon["src"], logged_in=False)[0] for icon in json.loads(body)["icons"]]

        # Then all are served, so the page can be added to a home screen
        self.assertEqual((status, set(icons)), (200, {200}))

    def test_renaming_needs_the_password(self):
        # When a name is sent without logging in
        status, _ = self.request("POST", "/api/name", json.dumps({"device": DEVICE, "own": "X"}),
                                 {"Content-Type": "application/json"}, logged_in=False)

        # Then it is refused and nothing is written
        self.assertEqual((status, self.names_path.exists()), (401, False))

    def test_the_page_sends_a_visitor_to_the_login(self):
        # When the page is opened without logging in
        response, _ = self.exchange("GET", "/", logged_in=False)

        # Then the browser goes to the login page
        self.assertEqual((response.status, response.getheader("Location")), (303, "/login"))

    def test_the_right_password_gives_a_cookie_that_opens_the_data(self):
        # Given a login with the right password
        response = self.login(PASSWORD)
        cookie = response.getheader("Set-Cookie").split(";")[0].split("=", 1)[1]

        # When the data is asked with the cookie it got
        self.cookie = cookie
        status, _ = self.request("GET", "/api/live")

        # Then the page opens and the data is served
        self.assertEqual((response.status, response.getheader("Location"), status), (303, "/", 200))

    def test_the_login_cookie_cannot_be_read_by_scripts_or_sent_over_http(self):
        # When logging in
        cookie = self.login(PASSWORD).getheader("Set-Cookie")

        # Then the cookie is HttpOnly, Secure and SameSite
        self.assertTrue(all(flag in cookie for flag in ("HttpOnly", "Secure", "SameSite=Lax")))

    def test_a_wrong_password_gives_no_cookie(self):
        # When logging in with a wrong password
        response = self.login("raden")

        # Then the login page says so and no cookie is set
        self.assertEqual((response.getheader("Location"), response.getheader("Set-Cookie")), ("/login?fout=1", None))

    def test_the_login_page_says_when_the_password_was_wrong(self):
        # When the login page is shown after a wrong attempt
        status, body = self.request("GET", "/login?fout=1", logged_in=False)

        # Then it says so
        self.assertIn("Wrong password", body.decode())

    def test_a_forged_cookie_is_refused(self):
        # Given a cookie with a made-up signature
        self.cookie = "9999999999.0123456789abcdef"

        # Then the data stays closed
        self.assertEqual(self.request("GET", "/api/live")[0], 401)

    def test_a_new_password_logs_every_browser_out(self):
        # When the password file is replaced (a new cookie key)
        self.auth_path.write_text(json.dumps(new_auth("nieuwwachtwoord", FAST)))

        # Then the old cookie no longer opens the data
        self.assertEqual(self.request("GET", "/api/live")[0], 401)

    def test_without_a_password_set_the_dashboard_stays_closed(self):
        # Given no password file
        self.auth_path.unlink()

        # When the login page and the data are asked
        status, body = self.request("GET", "/login", logged_in=False)
        data_status = self.request("GET", "/api/live")[0]

        # Then the page explains how to set one and nothing is served
        self.assertEqual((status, b"sudo einkweb-password" in body, data_status), (200, True, 401))

    def test_logging_out_clears_the_cookie(self):
        # When logging out
        response, _ = self.exchange("POST", "/logout")

        # Then the cookie is removed
        self.assertIn("Max-Age=0", response.getheader("Set-Cookie"))

    def test_a_login_from_the_dashboard_itself_is_accepted(self):
        # When the login form is sent with the origin a browser adds (same host)
        response, _ = self.exchange("POST", "/login", urlencode({"password": PASSWORD}),
                                    {"Content-Type": "application/x-www-form-urlencoded",
                                     "Origin": f"https://127.0.0.1:{self.httpd.server_port}"}, logged_in=False)

        # Then it logs in
        self.assertIsNotNone(response.getheader("Set-Cookie"))

    def test_pages_let_the_browser_send_its_origin_to_the_dashboard(self):
        # When any page is served
        response, _ = self.exchange("GET", "/login", logged_in=False)

        # Then the referrer policy is same-origin: with no-referrer, browsers send "Origin: null"
        # on POSTs and the same-origin check would refuse every login
        self.assertEqual(response.getheader("Referrer-Policy"), "same-origin")

    def test_another_website_cannot_log_in(self):
        # When a login comes from a page on another origin
        response, _ = self.exchange("POST", "/login", urlencode({"password": PASSWORD}),
                                    {"Content-Type": "application/x-www-form-urlencoded", "Origin": "http://evil.example"},
                                    logged_in=False)

        # Then it is refused
        self.assertEqual(response.status, 403)


class RedirectTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        root = Path(self.directory.name)
        (root / "tls").mkdir()
        (root / "tls" / "ca.crt").write_text(ssl.DER_cert_to_PEM_cert(b"\x30\x03\x02\x01\x01"))
        config = config_in(root)
        make_server(config).server_close()  # loads the shared pages and CA file
        server.BaseHandler.https_port = 443  # as on the Pi (the test server itself has no fixed port)
        self.httpd = make_redirect_server(config, 0)
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.directory.cleanup()

    def get(self, path, host="energy:8080"):
        connection = http.client.HTTPConnection("127.0.0.1", self.httpd.server_port, timeout=5)
        connection.request("GET", path, headers={"Host": host})
        response = connection.getresponse()
        body = response.read()
        connection.close()
        return response, body

    def test_plain_http_moves_to_https_on_the_same_name(self):
        # When the old address is opened
        response, _ = self.get("/?x=1")

        # Then the browser goes to HTTPS on the standard port
        self.assertEqual((response.status, response.getheader("Location")), (301, "https://energy/?x=1"))

    def test_the_ca_certificate_is_offered_over_http(self):
        # When the certificate is downloaded
        response, body = self.get("/ca.crt")

        # Then it comes as DER with the type devices install from
        self.assertEqual((response.getheader("Content-Type"), body), ("application/x-x509-ca-cert", b"\x30\x03\x02\x01\x01"))

    def test_the_install_page_shows_the_fingerprint(self):
        # When the install page is opened
        response, body = self.get("/certificaat")

        # Then it links the HTTPS address and shows the SHA-256 fingerprint
        self.assertTrue(response.status == 200 and b"https://energy/" in body and server.BaseHandler.ca.sha256.encode() in body)

    def test_a_strange_host_header_falls_back_to_the_pi(self):
        # Then a host with odd characters is not copied into the redirect: the Pi's own name is used
        self.assertEqual(https_url('evil"<>', 443, "/"), f"https://{socket.gethostname()}/")


@unittest.skipUnless(shutil.which("openssl"), "needs openssl")
class TlsTest(unittest.TestCase):
    def test_the_install_page_names_the_ca_as_the_device_lists_it(self):
        # Given a CA certificate named after the Pi
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "ca.crt"
            subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes",
                            "-keyout", str(Path(directory) / "ca.key"), "-out", str(path), "-days", "1",
                            "-subj", "/CN=Thuisdashboard keuken"], check=True, capture_output=True)

            # When the CA file is read
            ca = server.CaFile(path)

        # Then the page and the download use that name
        self.assertEqual((ca.name, ca.file_name), ("Thuisdashboard keuken", "thuisdashboard-keuken.crt"))

    def test_the_dashboard_answers_over_https(self):
        # Given a self-signed certificate for 127.0.0.1 and the dashboard on HTTPS
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "tls").mkdir()
            subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes",
                            "-keyout", str(root / "tls" / "tls.key"), "-out", str(root / "tls" / "tls.crt"), "-days", "1",
                            "-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1"],
                           check=True, capture_output=True)
            config = config_in(root)
            httpd = make_server(config, tls_context(config))
            threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
            try:
                # When the login page is asked over a verified TLS connection
                context = ssl.create_default_context(cafile=str(root / "tls" / "tls.crt"))
                connection = http.client.HTTPSConnection("127.0.0.1", httpd.server_port, timeout=5, context=context)
                connection.request("GET", "/login")
                status = connection.getresponse().status
                connection.close()
            finally:
                httpd.shutdown()
                httpd.server_close()

        # Then it answers
        self.assertEqual(status, 200)


if __name__ == "__main__":
    unittest.main()


class LanguageTest(unittest.TestCase):
    LANG = Path(server.WEB_DIR).parent / "lang"

    def test_the_page_carries_the_language_country_and_locale(self):
        # Given Dutch in Belgium
        strings = server.load_strings(self.LANG, "nl", "BE")

        # When the dashboard page is filled in
        page = server.Static(Path(server.WEB_DIR) / "static", strings).files["/"][0].decode()

        # Then it is Dutch, and the script gets the Belgian locale and country
        embedded = json.loads(page.split('<script id="strings" type="application/json">')[1].split("</script>")[0])
        self.assertEqual(('<html lang="nl">' in page, embedded["locale"], embedded["country"]), (True, "nl-BE", "BE"))

    def test_no_placeholder_is_left_in_any_language(self):
        # Given each language, When all pages are filled in, Then only the request-time placeholders remain
        request_time = {"{{message}}", "{{message_class}}", "{{disabled}}", "{{https_url}}", "{{sha256}}",
                        "{{sha1}}", "{{ca_name}}", "{{ca_file}}"}
        for code in ("en", "nl"):
            static = server.Static(Path(server.WEB_DIR) / "static", server.load_strings(self.LANG, code, "none"))
            pages = [body.decode() for route, (body, *_rest) in static.files.items()
                     if route.endswith((".webmanifest", "/"))] + list(static.templates.values())
            left = {match for page in pages for match in server.PLACEHOLDER_ANY.findall(page)} - request_time
            with self.subTest(code):
                self.assertEqual(left, set())

    def test_a_text_cannot_close_the_script_tag(self):
        # Given a translation containing "</script>"
        strings = {"x": "</script><b>", "lang": "en", "country": "none", "locale": "en"}

        # When it is embedded, Then the tag stays closed only by the page itself
        self.assertNotIn("</script>", server.translate("{{strings}}", strings, server._html_escape))

    def test_an_unknown_language_names_the_available_ones(self):
        with self.assertRaisesRegex(ValueError, "en, nl"):
            server.load_strings(self.LANG, "xx", "none")
