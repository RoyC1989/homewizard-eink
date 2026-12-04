#!/usr/bin/env python3
"""Demo data for screenshots and tests: several home setups, without any devices.

    python3 tools/demo.py panels [folder]
        the panel's frame per setup, in English (no country) and Dutch (Belgium), plus
        scenes (pairing checklist, peak alert, meter gone), as PNG
    python3 tools/demo.py web <setup> [language] [country] [port] [--pairing|--missed] [--login]
        the dashboard with demo data (and a month of history) on https://127.0.0.1:<port>
        (default 8443), plain HTTP with the certificate page on <port>+1; without a
        password unless --login (password "demo"); --pairing shows a device waiting for
        its button, --missed one left unpaired after the window closed ("Start pairing"
        opens the window, as the display would). For screenshots on this computer only
        (needs openssl).

Setups: home (two batteries, gas), three-phase (one battery), no-gas (two batteries, no
gas meter), meter-only (just the P1 meter), four-batteries (the HomeWizard maximum).
"""
import json
import math
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import List

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "ePaperScreenDriver"), str(ROOT / "web")]

import state  # noqa: E402
import texts  # noqa: E402
from country import COUNTRIES  # noqa: E402
from devices import role_labels  # noqa: E402
from energy import Totals, battery_note, summarize  # noqa: E402
from history import SLOT_COUNT, SLOT_S, Point  # noqa: E402
from homewizard import Snapshot  # noqa: E402
from pairing import Item  # noqa: E402
from render import View, render, render_pairing  # noqa: E402
from summaries import flatten, is_counter  # noqa: E402

BATTERY_KWH = 2.7
NOW = datetime(2026, 6, 15, 13, 20)  # a sunny afternoon, for frames that never change
NAMES = {"A1B2C3": "Garage", "D4E5F6": "Attic", "C3D4E5": "Shed", "F6A7B8": "Office"}
METER_NAME = "p1meter-0A1B2C"
NEW_BATTERY = "battery-0F1E2D"  # the one waiting for its button in the pairing scenes


def _meter(phases: int, gas: bool) -> dict:
    meter = {"energy_import_kwh": 4211.52, "energy_export_kwh": 3120.75, "power_w": -420,
             "monthly_power_peak_w": 3620, "average_power_15m_w": -380, "tariff": 1,
             "energy_import_t1_kwh": 2301.4, "energy_import_t2_kwh": 1910.1,
             "energy_export_t1_kwh": 2650.2, "energy_export_t2_kwh": 470.5}
    for phase in range(1, phases + 1):
        meter[f"voltage_l{phase}_v"] = 231.4 - phase * 0.8
        meter[f"current_l{phase}_a"] = round(1.9 / phases + phase * 0.3, 1)
        meter[f"power_l{phase}_w"] = round(-420 / phases)
    meter["current_a"] = round(sum(meter[f"current_l{phase}_a"] for phase in range(1, phases + 1)), 1)
    if gas:
        meter["external"] = [{"type": "gas_meter", "value": 1520.318, "unit": "m3"}]
    return meter


def _battery(power_w: float, soc: float) -> dict:
    return {"power_w": power_w, "state_of_charge_pct": soc, "cycles": 112,
            "energy_import_kwh": 410.2, "energy_export_kwh": 362.8}


SETUPS = {
    "home": (_meter(1, gas=True), {"battery-A1B2C3": _battery(620, 72), "battery-D4E5F6": _battery(580, 68)}),
    "three-phase": (_meter(3, gas=True), {"battery-A1B2C3": _battery(800, 55)}),
    "no-gas": (_meter(1, gas=False), {"battery-A1B2C3": _battery(620, 72), "battery-D4E5F6": _battery(580, 68)}),
    "meter-only": (_meter(1, gas=False), {}),
    "four-batteries": (_meter(3, gas=True), {"battery-A1B2C3": _battery(410, 81), "battery-D4E5F6": _battery(395, 77),
                                             "battery-C3D4E5": _battery(420, 84), "battery-F6A7B8": _battery(380, 74)}),
}


def snapshot(setup: str) -> Snapshot:
    meter, batteries = SETUPS[setup]
    group = {"mode": "to_full", "target_power_w": 1600} if setup == "four-batteries" else None
    return Snapshot({METER_NAME: dict(meter), **{name: dict(values) for name, values in batteries.items()}},
                    set(), {}, group)


def history(setup: str, now: float, slots: int = 24 * 3600 // SLOT_S) -> List[Point]:
    """A summer day: import at night and in the evening, export around noon; the batteries
    charge from the sun and run the house at night."""
    has_battery = bool(SETUPS[setup][1])
    points = []
    for index in range(slots):
        t = now - (slots - 1 - index) * SLOT_S
        hour = datetime.fromtimestamp(t).hour + datetime.fromtimestamp(t).minute / 60
        sun = max(0.0, math.sin((hour - 6) / 15 * math.pi))
        house = 350 + 900 * math.exp(-((hour - 19) ** 2) / 3) + 120 * math.sin(index / 3)
        grid = house - 3200 * sun
        soc = None
        if has_battery:
            soc = max(5.0, min(100.0, 20 + 75 * max(0.0, math.sin((hour - 8) / 14 * math.pi))))
            grid = grid * 0.6 if grid > 0 else grid * 0.45  # the batteries take part of it
        points.append(Point(t, round(grid), soc))
    return points


def today() -> Totals:
    return Totals(4.8, 9.6, 0.61)


def view(setup: str, language: str, country: str, now: datetime = NOW, data: Snapshot = None) -> View:
    words = texts.load(language)
    summary = summarize(data or snapshot(setup), BATTERY_KWH)
    gas = "external" in SETUPS[setup][0]
    totals = today() if gas else Totals(4.8, 9.6, None)
    return View(now, summary, totals, battery_note(summary, summary.battery_w, words),
                tuple(history(setup, now.timestamp(), SLOT_COUNT)), names=NAMES, wifi_bars=3,
                texts=words, country=COUNTRIES[country])


def panels(folder: Path) -> List[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    written = []
    for setup in SETUPS:
        for language, country in (("en", "none"), ("nl", "BE")):
            written.append(_save(render(view(setup, language, country)), folder / f"panel-{setup}-{language}.png"))
    for name, image in scenes().items():
        written.append(_save(image, folder / f"panel-{name}-en.png"))
    return written


def _save(image, path: Path) -> Path:
    image.resize((image.width * 2, image.height * 2)).save(path)  # sharp pixels at twice the size
    return path


def scenes() -> dict:
    """Frames for the less common states, in English with the Belgian capacity tariff."""
    pairing = render_pairing([Item(METER_NAME, True), Item("battery-A1B2C3", True), Item(NEW_BATTERY, False)],
                             420, view("home", "en", "BE"))
    evening = snapshot("home")  # 13:20, 300 s into the quarter-hour: 3.4 kW now would beat the 3.62 kW peak
    evening.values[METER_NAME].update(power_w=3400, average_power_15m_w=2900)
    for name in ("battery-A1B2C3", "battery-D4E5F6"):
        evening.values[name].update(power_w=-800, state_of_charge_pct=6)
    peak = view("home", "en", "BE", data=evening)
    gone = snapshot("home")
    gone.offline.add(METER_NAME)
    gone.offline_since[METER_NAME] = NOW.timestamp() - 300
    return {"pairing": pairing, "peak": render(peak), "meter-gone": render(view("home", "en", "BE", data=gone))}


def write_summaries(setup: str, folder: Path, now: float, days: int = 35) -> None:
    """Hour lines as the display writes them: a month of the demo day, and a peak per
    earlier month for the capacity-tariff tile."""
    meter, batteries = SETUPS[setup]
    phases = [key for key in meter if key.startswith("voltage_l")]
    first = int(now // 3600 - days * 24)
    counters = {"energy_import_kwh": 4000.0, "energy_export_kwh": 2900.0, "gas_m3": 1480.0}
    battery_counters = {name: [400.0, 355.0] for name in batteries}
    lines = {}
    for month_back in range(11, 1, -1):  # older months: only their peak
        t = datetime.fromtimestamp(now).replace(day=15, hour=12)
        year, month = divmod(t.year * 12 + t.month - 1 - month_back, 12)
        t = t.replace(year=year, month=month + 1).timestamp()
        peak = 2300 + 1700 * abs(math.sin(month_back))
        lines.setdefault(datetime.fromtimestamp(t).strftime("%Y-%m"), []).append(
            {"t": t, "n": 1, "dev": {METER_NAME: {"c": {}, "v": {"monthly_power_peak_w": [peak, peak, peak]}, "off": 0}}})
    for hour in range(first, int(now // 3600)):
        t = hour * 3600
        points = history(setup, t + 3600, 3600 // SLOT_S)
        cloud = 0.6 + 0.4 * math.sin(hour / 29)  # some days are greyer than others
        grid = [p.grid_w * (cloud if p.grid_w < 0 else 1) for p in points]
        imported = sum(max(w, 0) for w in grid) * SLOT_S / 3.6e6
        exported = sum(max(-w, 0) for w in grid) * SLOT_S / 3.6e6
        start = dict(counters)
        counters["energy_import_kwh"] += imported
        counters["energy_export_kwh"] += exported
        if "external" in meter and datetime.fromtimestamp(t).hour in (7, 18, 19, 21):
            counters["gas_m3"] += 0.18
        fields = [f for f in counters if f != "gas_m3" or "external" in meter]
        values = {"power_w": [min(grid), sum(grid) / len(grid), max(grid)],
                  "monthly_power_peak_w": [3620, 3620, 3620]}
        for index, phase in enumerate(phases):
            low = 226 + 2 * math.sin(hour / 5 + index)
            values[phase] = [round(low, 1), round(low + 3, 1), round(low + 6 + 3 * (exported > 0.3), 1)]
        devices = {METER_NAME: {"c": {f: [round(start[f], 3), round(counters[f], 3)] for f in fields},
                                "v": values, "off": 0}}
        for name, pair in battery_counters.items():
            before = list(pair)
            pair[0] += exported * 0.4 / len(batteries)
            pair[1] += imported * 0.5 / len(batteries)
            devices[name] = {"c": {"energy_import_kwh": [round(before[0], 3), round(pair[0], 3)],
                                   "energy_export_kwh": [round(before[1], 3), round(pair[1], 3)]}, "v": {}, "off": 0}
        lines.setdefault(datetime.fromtimestamp(t).strftime("%Y-%m"), []).append({"t": t, "n": 22, "dev": devices})
    folder.mkdir(parents=True, exist_ok=True)
    for month, records in lines.items():
        (folder / f"{month}.jsonl").write_text("".join(json.dumps(r, separators=(",", ":")) + "\n" for r in records))


def write_state(setup: str, language: str, country: str, shm: Path, pairing: str = "") -> None:
    """What the display service would write: live state and graph data."""
    now = time.time()
    words = texts.load(language)
    data = snapshot(setup)
    summary = summarize(data, BATTERY_KWH)
    pi = {"cpu_pct": 7.5, "ram_used_mb": 96, "ram_total_mb": 427, "temp_c": 41.2, "throttled": 0,
          "uptime_s": 3 * 86400 + 5 * 3600, "wifi_dbm": -58}
    used = {"energy_import_kwh": 4.8, "energy_export_kwh": 9.6, "energy_import_t1_kwh": 2.0,
            "energy_import_t2_kwh": 2.8, "energy_export_t1_kwh": 9.6, "gas_m3": 0.61}
    battery_used = {"energy_import_kwh": 3.2, "energy_export_kwh": 0.9}
    day_start = {name: {field: value - (used if name == METER_NAME else battery_used).get(field, 0)
                        for field, value in flatten(reading).items() if is_counter(field)}
                 for name, reading in data.values.items()}
    quarters = [(now - now % 900 - 900 * i, 900 - 150 * i) for i in range(8, 0, -1)]
    items = [Item(METER_NAME, True), Item("battery-A1B2C3", True), Item(NEW_BATTERY, False)] if pairing else []
    active = pairing == "open"
    payload = state.build(now, 10, data, summary, today(), battery_note(summary, summary.battery_w, words),
                          NAMES, quarters, active, 420 if active else 0, items, [], pi, None, day_start,
                          role_labels(words))
    shm.mkdir(parents=True, exist_ok=True)
    (shm / "state.json").write_text(json.dumps(payload))
    (shm / "history.json").write_text(json.dumps([[p.t, p.grid_w, p.soc] for p in history(setup, now)]))
    render(view(setup, language, country, datetime.fromtimestamp(now))).save(shm / "frame.png")


def _keep_writing(setup: str, language: str, country: str, shm: Path, pairing: str, request: Path) -> None:
    """Fresh state every poll, as the display service does, so the page stays "live".
    A pairing request from the page opens the window, as on the real display."""
    while True:
        for _ in range(10):
            time.sleep(1)
            if pairing == "missed" and request.exists():
                pairing = "open"
                break
        write_state(setup, language, country, shm, pairing)


def web(setup: str, language: str, country: str, port: int, pairing: str = "", login: bool = False) -> None:
    import auth
    import server
    folder = Path(tempfile.mkdtemp(prefix="einkweb-demo-"))
    write_state(setup, language, country, folder / "shm", pairing)
    write_summaries(setup, folder / "history", time.time())
    subprocess.run([str(ROOT / "tools/issue_cert.sh"), "localhost", "127.0.0.1"], check=True, capture_output=True,
                   env={"EINKWEB_INSTALL": "no", "EINKWEB_CA_DIR": str(folder / "tls"), "PATH": "/usr/bin:/bin"})
    config = server.Config({"EINKWEB_SHM_DIR": str(folder / "shm"), "EINKWEB_BIND": "127.0.0.1",
                            "EINKWEB_HTTPS_PORT": str(port), "EINK_SUMMARY_DIR": str(folder / "history"),
                            "EINK_NAMES_PATH": str(folder / "settings.json"), "EINKWEB_TLS_DIR": str(folder / "tls"),
                            "EINK_LANGUAGE": language, "EINK_COUNTRY": country,
                            "EINKWEB_HTTP_PORTS": str(port + 1)})
    if login:
        auth.write_auth(config.auth_path, "demo")
    else:
        server.Handler._logged_in = lambda self: True  # demo on this computer only: no password
    httpd = server.make_server(config, server.tls_context(config))
    redirect = server.make_redirect_server(config, port + 1)
    threading.Thread(target=redirect.serve_forever, daemon=True).start()
    threading.Thread(target=_keep_writing, args=(setup, language, country, folder / "shm", pairing,
                                                 config.pair_request_path), daemon=True).start()
    print(f"demo dashboard ({setup}, {language}, {country}) on https://127.0.0.1:{port}, "
          f"certificate page on http://127.0.0.1:{port + 1}/certificaat  (Ctrl+C stops)")
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # a plain kill also removes the demo folder
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def main(args: List[str]) -> int:
    if args[:1] == ["panels"]:
        for path in panels(Path(args[1]) if len(args) > 1 else ROOT / "docs" / "images"):
            print(path)
        return 0
    flags = {arg for arg in args if arg.startswith("--")}
    args = [arg for arg in args if arg not in flags]
    if (args[:1] == ["web"] and len(args) >= 2 and args[1] in SETUPS
            and flags <= {"--pairing", "--missed", "--login"} and not {"--pairing", "--missed"} <= flags):
        language, country, port = (args[2:] + ["en", "none", "8443"][len(args) - 2:])[:3]
        pairing = "open" if "--pairing" in flags else "missed" if "--missed" in flags else ""
        web(args[1], language, country, int(port), pairing, "--login" in flags)
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
