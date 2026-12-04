#!/usr/bin/python3
"""Show HomeWizard P1 meter and battery readings on a Waveshare e-paper display.

While unpaired devices are found, the screen shows a pairing checklist instead
(again when asked from the web dashboard).
DEBUG=1 renders one frame from live data to preview.png (or the path given
as the first argument) instead of driving the display.
"""
import os
import sys
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import psutil

import panels
import settings
import texts
from country import country
import state
from devices import NameFile, TokenStore, discover, role_labels
from display import Screen, save_frame
from energy import battery_note, summarize
from history import SLOT_COUNT, SLOT_S, DayBook, Health, History, Quarters, RollingAverage
from homewizard import Reader, fetch_battery_group
from pairing import PairRequest, Pairing
from render import HEIGHT, WIDTH, View, render, render_pairing
from retention import TokenRetention
from summaries import DayCounters, Hours, MonthlyLog
from system import read_pi
from watchdog import notify
from wifi import bars, read_dbm

SCRIPT_DIR = Path(__file__).resolve().parent


class App:
    def __init__(self, config: settings.Settings):
        store = TokenStore(config.token_dir)
        self.config = config
        self.texts = texts.load(config.language)
        self.country = country(config.country)
        self.reader = Reader(store, fetch_group=fetch_battery_group)
        self.pairing = Pairing(store, discover, window_s=config.pairing_window_s)
        self.pair_request = PairRequest(config.pair_request_path)
        self.history = History(config.history_path)
        self.battery_trend = RollingAverage(window_s=1200)
        self.day_book = DayBook(config.state_dir / "day.json")
        self.health = Health()
        self.wifi = RollingAverage(window_s=300)  # smoothed, so the bars don't flicker
        self.retention = TokenRetention(store, config.state_dir / "seen.json",
                                        config.token_max_age_days, config.token_grace_s)
        self.names = NameFile(config.names_path, config.device_names)
        self.quarters = Quarters()
        log = None
        if config.summary_dir:
            log = MonthlyLog(config.summary_dir, config.summary_keep_months, config.min_free_mb * 1_000_000)
        self.hours = Hours(log)
        self.day_counters = DayCounters(config.state_dir / "day_counters.json")
        self.state_file = state.StateFile(config.state_path) if config.state_path else None

    def _warnings(self):
        cpu = os.getloadavg()[1] / (os.cpu_count() or 1)  # 5-minute load per core
        return tuple(self.health.update(cpu, psutil.virtual_memory().percent / 100))

    def _wifi_bars(self):
        dbm = read_dbm()
        if dbm is None:
            return None
        self.wifi.add(dbm)
        return bars(self.wifi.value())

    def _publish(self, now, snapshot, summary, today, note, names, warnings, pi, day_start=None) -> None:
        if not self.state_file:
            return
        self.state_file.write(state.build(
            now, self.config.poll_interval_s, snapshot, summary, today, note, names, self.quarters.values(),
            self.pairing.active, self.pairing.remaining_s(), self.pairing.items(), warnings, pi,
            self.hours.current(), day_start, role_labels(self.texts)))

    def frame(self):
        now = time.time()
        if self.pair_request.take():
            self.pairing.reopen()
        self.pairing.tick()
        warnings = self._warnings()
        wifi = self._wifi_bars()
        names = self.names.current()
        pi = read_pi(self.wifi.value())
        if self.pairing.active:
            self._publish(now, None, None, None, "", names, warnings, pi)
            return render_pairing(self.pairing.items(), self.pairing.remaining_s(),
                                  View(datetime.now(), warnings=warnings, names=names, wifi_bars=wifi,
                                       texts=self.texts, country=self.country))
        snapshot = self.reader.read()
        self.retention.seen(name for name in snapshot.values if name not in snapshot.offline)
        self.retention.sweep()
        self.hours.add(snapshot.values, snapshot.offline, pi)
        summary = summarize(snapshot, self.config.battery_kwh)
        view = View(datetime.now(), summary=summary, warnings=warnings,
                    offline=len(snapshot.offline), unpaired=len(self.pairing.unpaired()),
                    names=names, wifi_bars=wifi, texts=self.texts, country=self.country)
        if summary is None:
            self._publish(now, snapshot, None, None, "", names, warnings, pi)
            return render(view)
        if summary.meter_offline_since is None:  # stale readings stay out of the graph and trend
            self.history.add(summary.grid_w, summary.soc,
                             summary.totals.import_kwh - summary.totals.export_kwh)
            self.battery_trend.add(summary.battery_w)
            self.quarters.add(now, summary.quarter_w)
        today = self.day_book.usage(summary.totals)
        start = self.day_book.start_of_today()
        online = {name: reading for name, reading in snapshot.values.items() if name not in snapshot.offline}
        day_start = self.day_counters.start(online, None if start is None else {
            "energy_import_kwh": start.import_kwh, "energy_export_kwh": start.export_kwh, "gas_m3": start.gas_m3})
        note = battery_note(summary, self.battery_trend.value(), self.texts)
        self._publish(now, snapshot, summary, today, note, names, warnings, pi, day_start)
        return render(replace(view, today=today, battery_note=note,
                              history=tuple(self.history.points(SLOT_S * SLOT_COUNT))))


def main() -> None:
    config = settings.load()
    app = App(config)

    if config.debug:
        path = Path(sys.argv[1]) if len(sys.argv) > 1 else SCRIPT_DIR / "preview.png"
        save_frame(app.frame(), path)
        print(f"frame saved to {path}")
        return

    panel = panels.info(config.panel)
    if panel.size != (WIDTH, HEIGHT):
        sys.exit(f"no screen layout for {panel.name} ({panel.size[0]}x{panel.size[1]}) yet")
    full_refresh_every = config.full_refresh_every if panel.partial_refresh else 1
    screen = Screen(panels.open_panel(config.panel), full_refresh_every, config.frame_path)
    print(f"started on {panel.name}: polling every {config.poll_interval_s:g} s, "
          f"full refresh every {full_refresh_every} updates")
    notify("READY=1")
    while True:
        started = time.monotonic()
        screen.show(app.frame())
        notify("WATCHDOG=1")
        time.sleep(max(0.0, config.poll_interval_s - (time.monotonic() - started)))


if __name__ == "__main__":
    main()
