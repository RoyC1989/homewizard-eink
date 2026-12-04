# HomeWizard e-ink display

**A Raspberry Pi Zero with a 2.9" e-ink screen and a web dashboard: a small, local
interface to your HomeWizard energy devices.** It reads the HomeWizard **P1 meter** (and
the gas meter behind it) and up to four **Plug-In Batteries** over their local API, shows
the essentials on an always-on e-paper panel, and serves everything else as a web
dashboard for phones and computers in your home network.

![The e-ink panel](docs/images/panel-home-en.png)

![The web dashboard](docs/images/dashboard-light.png)

(All screenshots come from built-in demo data: `python3 tools/demo.py`.)

## Scope
**What it is**
- A **read-only display** for the HomeWizard ecosystem: P1 meter, gas meter on the P1
  meter, and Plug-In Batteries (1 to 4). It finds them on the network by itself and pairs
  with a press of each device's button.
- **Two faces, one Pi:** the e-ink panel for a glance (time, power now, batteries,
  today, 12-hour graph) and a **web UI** for detail (quarter-hour and monthly peaks,
  per-battery cards, 24 h / 7 d / 30 d graphs, voltage per phase, device names, Pi health).
- **Local only:** it talks to the devices over the HomeWizard local API v2 (HTTPS with a
  token per device). No cloud, no account, no internet needed after the install. The
  dashboard answers only home-network addresses, over HTTPS, behind a password.
- **Made for the Pi Zero W:** a few percent CPU, no frameworks (Python standard library,
  Pillow), no SD-card wear from logging (live data stays in RAM; one small history line
  per hour). Any newer Raspberry Pi works too.
- **English and Dutch**; tariff names per country (Belgium: day/night and the capacity
  tariff with its quarter-hour peak; the Netherlands: low/normal; or neither).

**What it is not**
- No control: it never changes a battery mode or a device setting (it shows the mode).
- No money figures, no solar-inverter data (a solar kWh meter is a later idea), no Home
  Assistant integration.
- Not made or endorsed by HomeWizard or Waveshare; an independent hobby project.

## Features
### The e-ink panel (296×128, black and white)
| | |
|---|---|
| ![Home with two batteries](docs/images/panel-home-en.png) | ![Four batteries](docs/images/panel-four-batteries-en.png) |
| **Everyday view:** power now (house minus solar, split into grid and batteries), average battery charge and kWh left, a bar per battery, time until full or empty, today's import/export/gas, and the grid over 12 hours with the battery charge as a dotted line. | **Up to four batteries** in a 2×2 grid. The header shows the battery mode when it is not the default (here *charge full*) and Wi-Fi bars. |
| ![Peak alert](docs/images/panel-peak-en.png) | ![Meter gone](docs/images/panel-meter-gone-en.png) |
| **Belgian capacity tariff:** the month's peak in the header turns inverted when the current import, kept up for the rest of the quarter-hour, would set a new peak. | **Honest when data is missing:** when the meter stops answering, the label says since when; old numbers stay out of the graph and estimates. |
| ![Pairing checklist](docs/images/panel-pairing-en.png) | ![Only a P1 meter](docs/images/panel-meter-only-en.png) |
| **Pairing checklist:** new HomeWizard devices appear on the screen; press each device's button, in any order. | **Any setup:** only a P1 meter, no gas, one to four batteries, one or three phases. |

More setups: [three phases](docs/images/panel-three-phase-en.png),
[no gas meter](docs/images/panel-no-gas-en.png). In Dutch:
[home](docs/images/panel-home-nl.png), [four batteries](docs/images/panel-four-batteries-nl.png),
[three phases](docs/images/panel-three-phase-nl.png), [no gas](docs/images/panel-no-gas-nl.png),
[only a P1 meter](docs/images/panel-meter-only-nl.png).

The panel only refreshes when the picture changes (a quick partial refresh; every
180th update is a full one, which clears ghosting), and the frame it shows is also on
the dashboard.

### The web dashboard
Live (pushed every 10 s), light or dark, one column on a phone, and installable as an
app on the home screen or dock.

| | |
|---|---|
| ![Now](docs/images/tile-now.png) | ![Quarter-hour](docs/images/tile-quarter.png) |
| **Now:** house minus solar, grid and batteries as a flow; tariff, and an *off grid* chip while the grid delivers 50 W or less. | **Quarter-hour** (Belgium): the running quarter-hour against this month's peak and the 2.5 kW minimum, room before a new peak, the last 2 hours, and the last 12 monthly peaks with their billed average. |
| ![Today](docs/images/tile-today.png) | ![System](docs/images/tile-system.png) |
| **Today:** import and export per tariff, net, gas, hourly bars, and self-sufficiency without a solar meter: time *off grid* and the share *from battery*. | **System:** the Pi's temperature, CPU, memory, Wi-Fi, uptime and power supply; every device's status, and **naming** devices (the panel follows). |

![Batteries](docs/images/tile-batteries.png)

**Batteries:** a card per battery with charge, power, mode, today in/out and kWh per
cycle.

| Grid, 24 hours | 7 days, per hour | 30 days, per day |
|---|---|---|
| ![24 h](docs/images/graph-24h.png) | ![7 d](docs/images/graph-7d.png) | ![30 d](docs/images/graph-30d.png) |

**Grid:** import up, export down, with the battery charge; tap or hover for exact values.
History is kept as one line per hour on the SD card, for 4 years.

| | | |
|---|---|---|
| ![Three phases](docs/images/tile-connection-3phase.png) | ![The panel in dark mode](docs/images/tile-screen-dark.png) | ![Login](docs/images/login-phone.png) |
| **Connection:** voltage, current and power per phase (only the phases the meter has), today's voltage range against the 207–253 V band. | **Screen:** the panel's current frame (inverted in dark mode). | **Login:** one dashboard password; a browser stays signed in for a year. |

![Pairing on the dashboard](docs/images/pairing.png)

**Pairing on the web:** the same checklist as on the panel, with a name field for each
new device; a device left unpaired after the window closed gets a *Start pairing* button. Offline devices grey out with *gone since HH:MM*, and the browser tab warns
(*⚠ peak*) when the quarter-hour heads for a new peak.

| Dark mode | Phone | Dutch |
|---|---|---|
| ![Dark](docs/images/dashboard-dark.png) | ![Phone](docs/images/dashboard-phone.png) | ![Dutch, with a device waiting to pair](docs/images/dashboard-nl-pairing.png) |

## Setup on a fresh Raspberry Pi Zero
About 30 minutes, most of it waiting. No soldering if your Pi has a header.

### What you need
- **Raspberry Pi Zero 2 W or Zero W** with a **soldered 40-pin header** (sold as
  *Zero 2 WH* / *Zero WH*). Any other Raspberry Pi with Wi-Fi works the same way.
- **microSD card**, 8 GB or more, and a **5 V micro-USB power supply** (2.5 A).
- **Waveshare 2.9" e-Paper HAT** (black/white, 296×128), V2 (sold today) or the older V1.
  A bare 2.9" module works too, wired by hand (see [Hardware](#hardware)).
- A **HomeWizard P1 meter** on your digital meter. Optional: up to four HomeWizard
  **Plug-In Batteries**, and a gas meter (read through the P1 meter).
- A computer with [Raspberry Pi Imager](https://www.raspberrypi.com/software/).

### 1. Prepare the HomeWizard devices
Set them up in the HomeWizard Energy app as usual, on your home Wi-Fi, and let the app
update their firmware: the Pi uses the **local API v2**, which needs current firmware.
The Pi needs no HomeWizard account; it pairs with each device directly in step 6.

### 2. Flash the SD card
In Raspberry Pi Imager:
1. **Device:** *Raspberry Pi Zero 2 W* (or *Zero W*). **OS:** *Raspberry Pi OS (other)
   → Raspberry Pi OS Lite* (no desktop; 12 "bookworm" or newer). Imager offers the
   version that fits the device. **Storage:** your SD card.
2. **Edit settings** when asked:
   - hostname: e.g. `energy` (the dashboard will be `https://energy.local`);
   - a user name and password;
   - Wi-Fi name and password (the Pi Zero only does **2.4 GHz** Wi-Fi), and your country;
   - time zone (the day's totals and tariff hours follow it);
   - on the *Services* tab: **enable SSH** (password or your public key).
3. Write the card.

### 3. Connect the panel
With the Pi **unpowered**, press the HAT onto the 40-pin header, the panel over the Pi.
Then insert the SD card and power the Pi. The first start takes a few minutes on a Pi
Zero (it resizes the card and joins the Wi-Fi). Give the Pi a fixed address in your
router (DHCP reservation): the HTTPS certificate names its address.

### 4. Log in
From your computer (macOS, Linux and Windows 10+ have `ssh` built in):
```sh
ssh <user>@energy.local
```

### 5. Install
```sh
sudo apt install -y git
git clone https://github.com/RoyC1989/homewizard-eink.git
cd homewizard-eink
sudo ./install.sh
```
On a Pi Zero W this takes about 15 minutes, mostly for the system packages. The installer:
- installs the packages (Pillow, lgpio, spidev, avahi …) and **turns on SPI**; if it says
  SPI needs a restart: `sudo reboot`, log in again and rerun `sudo ./install.sh`;
- **finds your panel:** a panel cannot tell its model, so it shows a test image with each
  driver (V2 first) and asks whether *"Test …"* looks sharp, black on white. Answer `y`
  for the sharp one (a grey or faint image means the other driver);
- asks the **language** (`en`, `nl`) and **country** (`BE`, `NL`, `none`);
- makes an **HTTPS certificate** with its own small certificate authority (CA), which
  may only vouch for this Pi on your home network;
- installs and starts two services, `eInkDisplay` (the panel) and `einkweb` (the
  dashboard), checks they stay up, and puts the previous version back if not;
- asks for a **dashboard password** (at least 8 characters).

It ends with the addresses to use:
```
Dashboard:    https://energy.local   (or https://192.168.1.20)
Certificate:  http://energy.local/certificaat   once per phone or computer, so the browser trusts the dashboard
Pairing:      new HomeWizard devices appear on the screen; press each device's button
```

### 6. Pair the devices
Within a minute the panel shows a **checklist of the HomeWizard devices** it found. Press
the button on each device (P1 meter and every battery), in any order, within 10 minutes;
each is checked off when it hands out its token. Missed one? `sudo systemctl restart
eInkDisplay` opens the checklist again. Devices added later show up by themselves.

### 7. Open the dashboard
On each phone or computer, once:
1. Open **`http://energy.local/certificaat`**, download the certificate and follow the
   steps shown for your device (iPhone/iPad, Mac, Android, Windows), so the browser
   trusts the dashboard.

   ![The certificate page](docs/images/certificate.png)
2. Open **`https://energy.local`** and log in with the dashboard password.
3. Optional: name your batteries in the *System* tile (or right after pairing), and pin
   the page as an app (see [Web dashboard](#web-dashboard)).

### Update, change settings
```sh
cd homewizard-eink && git pull && sudo ./install.sh           # update; settings are kept
sudo ./install.sh --reconfigure                               # language, country, panel again
sudo einkweb-password                                         # new dashboard password
```
All settings: `/etc/default/einkdisplay`, see [Settings](#settings).

### When something is off
| You see | Try |
|---|---|
| The panel stays blank or grey | `sudo ./install.sh --panel-test`; check the HAT sits on all pins |
| No devices in the checklist | The Pi and the devices must be on the same network (mDNS); `avahi-browse -rt _homewizard._tcp` lists what the Pi sees |
| The browser warns about the certificate | Install the certificate from `/certificaat` on that device (step 7) |
| *No new data since …* on the dashboard | `systemctl status eInkDisplay` and `journalctl -u eInkDisplay -n 50` |
| Anything else | Open an issue, with the panel, Pi model and country (see [CONTRIBUTING.md](CONTRIBUTING.md)) |

## Web dashboard
Open **https://\<hostname\>.local** (or the Pi's IP address) on a phone or computer in
the home network and log in with the dashboard password. Light/dark follows the browser;
the button next to the title cycles Auto → Light → Dark (remembered per device).

**As an app:** the page has a web app manifest and icons, so it can be pinned and
opens without browser bars: iPhone/iPad Safari → Share → *Add to Home Screen*; Mac
Safari → File → *Add to Dock*; Chrome on Android → ⋮ → *Add to Home screen* /
*Install app*; Chrome or Edge on Windows → the install icon in the
address bar. It needs the certificate installed first (an app is only offered on a
trusted HTTPS page). On iPhone and iPad the pinned app keeps its own login, so log in
once more inside it.


### Access: HTTPS and the dashboard password
Only local-network addresses get an answer, and the page and every data route need the
**dashboard password** (one shared password, no user names). A browser that logged in
stays logged in for a year; "Sign out" sits in the footer.

- **Password:** `sudo einkweb-password` on the Pi. It is stored as a scrypt hash in
  `/etc/einkweb/auth.json` (root:einkweb, 640). A new password logs every browser out.
  Wrong attempts make the next one wait longer (1, 2, 4 … 30 s), one check at a time.
  Until a password is set the dashboard stays closed and the login page says how.
- **HTTPS** on port 443 with a certificate from your own small CA, made by
  `tools/issue_cert.sh`: a CA once, then a certificate for the Pi's hostname,
  `<hostname>.local` and its IP, in `/etc/einkweb`. The CA may only vouch for those
  names and the home subnet (name constraints), so even a stolen CA key cannot fake
  other websites. `install.sh` keeps the CA on the Pi (`/etc/einkweb/ca`, root only) and
  renews the certificate when it nears its end (820 days) or the Pi's IP changed;
  devices keep trusting the CA. To keep the CA key off the Pi, run
  `tools/issue_cert.sh <ssh-host>` on another computer instead (CA in
  `~/.local/share/einkweb-ca`; rerun it there to renew). Give the Pi a fixed address in the router.
- **Each device installs the CA once:** open **http://\<hostname\>/certificaat** (plain HTTP) for
  the download, the SHA-256/SHA-1 fingerprints and the steps for iPhone/iPad, Mac,
  Android and Windows. Every other plain-HTTP address (ports 80 and 8080) forwards to
  HTTPS.

## The panel in detail

- **Header:** time and date; with `EINK_COUNTRY=BE`, `peak 3.1 kW` = this month's highest quarter-hour average
  (Belgian capacity tariff), shown inverted when the current import, kept up for the rest of
  this quarter-hour, would set a new peak (below the 2.5 kW billed minimum counts as free); the tariff
  (BE: `day`/`night`, NL: `low`/`normal`); the battery mode only
  when it is not the default (e.g. `charge full`); a `CPU`/`RAM` tag after 10 minutes of
  sustained overload; counts of offline and unpaired devices; and Wi-Fi bars for the Pi
  itself (signal averaged over 5 minutes). Items left of the tags are dropped when the
  bar gets full.
- **Now:** demand (house usage minus solar output; "Surplus" when negative), with
  grid and battery power. Without a meter on the solar panels the two cannot be split.
  When the meter has not answered for a minute, the label turns into an inverted
  "no meter since HH:MM": the numbers are the last known ones, and they stay out of the
  graph and the battery estimate.
- **Batteries:** average charge, kWh left (2.7 kWh per battery), a bar per battery (with its own
  name from `EINK_DEVICE_NAMES`),
  charging/discharging power, and time until empty or full from the average of the
  last 20 minutes; when empty, the shortfall the meter asks for.
  Offline batteries are left out of these totals.
- **Today:** grid import, export and gas since the first reading of the day.
- **Graph:** grid power over the last 12 hours (import up, export down, one column
  per 160 s, averaged from the meter's energy counters so short spikes between polls count too; time labels -12h … now, power scale on the right next to the newest value; the 0 W line always has a "0" label and a white gap on both sides, so it stays visible between import and export bars), with the battery charge as a dotted line.
  New data enters on the right, so after a (re)boot it fills from the right.
- **Three or four batteries** (the HomeWizard maximum): the bars become a 2×2 grid
  and the battery state and estimate share one line.

## How it works
`ePaperScreenDriver/` is installed to `/opt/ePaperScreenDriver` and runs as the
systemd service `eInkDisplay`. Texts come from `lang/<language>.json` (copied next to
both programs): one file per language with the panel's and the web's texts, so a
language is added as one file.

| File | Role |
|---|---|
| `main.py` | Loop: read devices, render, show; every `EINK_POLL_INTERVAL` seconds |
| `homewizard.py` | Reads `/api/measurement` (HomeWizard local API v2, token auth, mDNS names); keeps one HTTPS connection open per device (a TLS handshake costs the Pi Zero ~50 ms CPU), battery mode once a minute |
| `devices.py` | Finds P1 meters and batteries on the network (`avahi-browse`); token storage |
| `pairing.py` | Pairing checklist: requests a token from every unpaired device |
| `retention.py` | Forgets tokens of devices unseen for 7 days (with safeguards) |
| `energy.py` | Derived values: demand, battery totals, time until empty/full (pure) |
| `history.py` | 24-hour graph data (the panel draws 12 h), quarter-hour values, rolling average, the day's starting totals, overload detection |
| `summaries.py` | Hour summaries of every reading, one line per hour in `<YYYY-MM>.jsonl` on the SD card; 48 months kept, oldest removed first when the disk gets full |
| `state.py` | Live state for the web dashboard, written to `/dev/shm` every poll |
| `system.py` | The Pi's temperature, CPU, memory, power-supply flags, uptime |
| `wifi.py` | Wi-Fi signal of the Pi, from `/proc/net/wireless` |
| `watchdog.py` | Tells systemd the app is ready and alive; without a heartbeat for 2 minutes (e.g. a hung panel) systemd restarts it |
| `render.py` | Draws a frame from a `View` (pure; tested) |
| `texts.py`, `country.py` | The screen's texts in the chosen language; tariff names and capacity tariff per country |
| `display.py` | Sends a frame only if it changed; full refresh every N updates; copies the shown frame to `/dev/shm` |
| `panels.py` | The supported panels, each behind a small adapter (size, partial refresh, minimum interval) |
| `epd2in9.py`, `epd2in9_V2.py` | Waveshare's drivers for the 2.9" V1 and V2 (bulk SPI writes) |
| `epdconfig.py` | GPIO through `lgpio` (every Pi up to the 5; the GPIO chip is found by its label) and SPI |
| `panel_test.py` | Shows a test image with one driver, to find out which panel is connected |
| `settings.py` | Settings from environment variables |

`web/` is installed to `/opt/einkweb` and runs as the systemd service `einkweb`
(user `einkweb`). It only reads what the display writes (state, graph and frame in
`/dev/shm`, hour summaries) and writes two small files next to each other: the own
device names (`/var/lib/einkweb/settings.json`) and `pair-request`, which asks the
display to open the pairing window again. It never sees a token: those files stay mode 600.

| File | Role |
|---|---|
| `server.py` | Standard-library HTTPS server: page, JSON API, Server-Sent Events, login; plain HTTP forwards and offers the CA; local clients only; no request log; fills the pages' texts in the chosen language at start |
| `history_data.py` | Hour summaries → hourly/daily bars, today's totals, monthly peaks, voltage range (incremental reads) |
| `auth.py` | Dashboard password (scrypt hash), signed login cookie, throttle on wrong attempts |
| `set_password.py` | `sudo einkweb-password`: sets the password |
| `static/` | The page: `index.html`, `app.css`, `app.js` (no frameworks, no internet needed) |

### From power-on to the first image
```mermaid
flowchart TD
    A[Power on] --> B["Pi firmware reads config.txt<br/>(dtparam=spi=on enables SPI)"]
    B --> C[Linux kernel starts, then systemd]
    C --> D["Wi-Fi up, avahi-daemon (mDNS) running<br/>network-online.target reached"]
    D --> E["systemd starts eInkDisplay.service<br/>python3 /opt/ePaperScreenDriver/main.py"]
    E --> F["Load settings (/etc/default/einkdisplay)<br/>and tokens (/var/lib/einkdisplay)"]
    F --> G["Discover devices on the network<br/>(avahi-browse _homewizard._tcp)"]
    G --> H{Unpaired devices found?}
    H -- yes --> I["Pairing checklist frame<br/>ask each unpaired device for a token"]
    H -- no --> J["Read /api/measurement from the P1 meter<br/>and each battery, plus /api/batteries"]
    J --> K["Update graph history and day totals,<br/>render the dashboard (296x128, 1-bit)"]
    I --> L{Frame changed?}
    K --> L
    L -- no --> N
    L -- yes --> M["Panel: reset, load the waveform (first frame: full refresh),<br/>send frame over SPI, refresh, deep sleep<br/>copy frame to /dev/shm/einkdisplay/frame.png"]
    M --> N["Wait for the next cycle (EINK_POLL_INTERVAL, 10 s)"]
    N --> G2[Next cycle] --> H
```
Discovery runs at start-up and then every 5 minutes (every minute while the
checklist is up); the other steps run every cycle.

### Architecture
```mermaid
flowchart LR
    subgraph LAN["Home network"]
        P1["P1 meter<br/>p1meter-xxxxxx"]
        BAT["Plug-In Batteries<br/>battery-xxxxxx"]
    end

    subgraph PI["Raspberry Pi"]
        SD["systemd<br/>eInkDisplay.service"] --> MAIN[main.py]
        MAIN --> PAIR["pairing.py<br/>checklist, token requests"]
        MAIN --> HW["homewizard.py<br/>measurement client"]
        MAIN --> REN["render.py<br/>draws the frame"]
        MAIN --> DISP["display.py<br/>change detection, refresh policy"]
        PAIR --> DEV["devices.py<br/>discovery + token store"]
        HW --> DEV
        DEV --> AVAHI[avahi-daemon]
        DEV --> TOK[("/var/lib/einkdisplay<br/>one token file per device")]
        DISP --> EPD["panels.py → epd2in9(_V2).py / epdconfig.py<br/>panel driver"]
        DISP --> SHM[("/dev/shm/einkdisplay/frame.png<br/>RAM copy of the shown frame")]
    end

    AVAHI <-. "mDNS _homewizard._tcp" .-> LAN
    HW -- "HTTPS GET /api/measurement<br/>(v2, bearer token)" --> LAN
    PAIR -- "HTTPS POST /api/user<br/>(until the button is pressed)" --> LAN
    EPD -- "SPI + GPIO<br/>(DIN, CLK, CS, DC, RST, BUSY)" --> PANEL["Waveshare 2.9in e-paper<br/>296x128"]
```

### Settings
Optional, in `/etc/default/einkdisplay` on the Pi; [`systemd/einkdisplay.example`](systemd/einkdisplay.example)
lists them all with comments, to copy from:

| Variable | Default | |
|---|---|---|
| `EINK_LANGUAGE` | `en` | language of the panel and the web dashboard: a file in `lang/` (`en`, `nl`) |
| `EINK_COUNTRY` | `none` | `BE` (day/night tariff, capacity tariff: monthly peak and quarter-hour tile), `NL` (low/normal tariff) or `none` |
| `EINK_PANEL` | `2in9_v2` | `2in9_v2` (2.9" V2) or `2in9` (2.9" V1); `sudo ./install.sh --panel-test` finds out |
| `EINK_POLL_INTERVAL` | `10` | seconds between reads |
| `EINK_FULL_REFRESH_EVERY` | `180` | partial updates between full refreshes (clears ghosting) |
| `EINK_FRAME_PATH` | `/dev/shm/einkdisplay/frame.png` | copy of the shown frame (RAM, no SD wear); empty disables |
| `EINK_TOKEN_DIR` | `/var/lib/einkdisplay` | device tokens |
| `EINK_PAIRING_WINDOW` | `600` | seconds the pairing checklist stays up |
| `EINK_BATTERY_KWH` | `2.7` | usable capacity of one battery |
| `EINK_HISTORY_PATH` | `/dev/shm/einkdisplay/history.json` | graph data (RAM: survives a service restart, not a reboot) |
| `EINK_STATE_DIR` | `/var/lib/einkdisplay/state` | the day's starting totals and last-seen dates (each written about once a day) |
| `EINK_TOKEN_MAX_AGE_DAYS` | `7` | forget a device that has not answered for this many days |
| `EINK_TOKEN_GRACE` | `1800` | seconds after start-up before any token is forgotten |
| `EINK_DEVICE_NAMES` | (none) | own names by device-name ending, e.g. `B2C3=Garage,E5F6=Living`; others show their last 4 characters. Names set on the web dashboard win |
| `EINK_NAMES_PATH` | `/var/lib/einkweb/settings.json` | own names set on the web dashboard |
| `EINK_STATE_PATH` | `/dev/shm/einkdisplay/state.json` | live state for the web dashboard; empty disables |
| `EINK_SUMMARY_DIR` | `/var/lib/einkdisplay/history` | hour summaries (one small write per hour); empty disables |
| `EINK_SUMMARY_KEEP_MONTHS` | `48` | months of hour summaries to keep |
| `EINK_MIN_FREE_MB` | `500` | below this much free disk space the oldest months are removed |
| `EINKWEB_HTTPS_PORT` | `443` | web dashboard port (`EINKWEB_BIND` defaults to all addresses) |
| `EINKWEB_HTTP_PORTS` | `80,8080` | plain-HTTP ports: forward to HTTPS, offer the CA certificate |
| `EINKWEB_TLS_DIR` | `/etc/einkweb` | `tls.crt`, `tls.key`, `ca.crt` and the password file `auth.json` |

### Pairing devices
The v2 API needs a token per device. At start-up, and whenever a new P1 meter or
battery appears on the network, the display shows a **checklist of all devices**.
Press the button on each unpaired device, in any order; it is checked off as soon
as it hands out its token. The list closes 30 s after the last check, or after
`EINK_PAIRING_WINDOW` seconds; devices still unpaired are then counted at the
bottom of the normal screen. Missed the window? Press *Start pairing* in the Pairing
tile of the web dashboard (it shows the devices left unpaired), or restart the service.

Tokens are stored one file per device in `/var/lib/einkdisplay` (readable only by the
service user `einkdisplay`, never in git): `{"name": "local/einkdisplay", "token": "…", "mdns": "battery-D4E5F6"}`.
Delete a file to forget that device; this also happens by itself when a device
has not answered for `EINK_TOKEN_MAX_AGE_DAYS` (7) days. That cleanup never runs
in the first 30 minutes after start-up, nor when no other device answers, so a slow
network after boot or an outage does not wipe the tokens. Last-seen dates are kept
in `/var/lib/einkdisplay/state/seen.json` (rewritten at most about once a day).

## Hardware
The Waveshare HAT plugs straight onto the 40-pin header. A bare module (or the HAT's
cable) is wired like this:

| Panel | Pi (physical pin, BCM) |
|---|---|
| VCC | 1 (3.3 V) |
| GND | 6 (GND) |
| DIN | 19 (MOSI, 10) |
| CLK | 23 (SCLK, 11) |
| CS | 24 (CE0, 8) |
| D/C | 22 (25) |
| RES | 11 (17) |
| BUSY | 18 (24) |
| PWR (HAT rev 2.3+ only) | 12 (18) |

## Install and update
On the Pi itself (see [Setup](#setup-on-a-fresh-raspberry-pi-zero)):
```sh
sudo ./install.sh                 # first install and every update
sudo ./install.sh --reconfigure   # ask language, country and panel again
sudo ./install.sh --panel-test    # only find out which panel is connected
sudo einkweb-password             # change the dashboard password
```
The installer detects the Pi model, OS and Python; installs the packages
(`python3-lgpio`, `python3-spidev`, Pillow, psutil, avahi …); turns on SPI; creates the
system users `einkdisplay` (SPI and GPIO through the `spi` and `gpio` groups, not root)
and `einkweb`; installs both services and starts them; and puts the previous version
back when a service does not stay up. Without a terminal it asks nothing and keeps the
settings in `/etc/default/einkdisplay`.

From another computer, for development: `./deploy.sh <host>` runs the tests, copies this
checkout to the Pi and runs the installer there.
See the shown frame: `scp <host>:/dev/shm/einkdisplay/frame.png .`

## Development
```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m unittest discover -s tests -t .
```
GitHub Actions runs the same tests on Python 3.11 (Raspberry Pi OS 12) and 3.13 (13) for every push and pull request.
On the Pi, `DEBUG=1 python3 main.py out.png` renders one frame from live data without using the panel.
`python3 tools/demo.py panels` renders the panel for the demo setups (home, three phases,
no gas, meter only, four batteries) in English and Dutch, plus the pairing, peak and
meter-gone scenes, into `docs/images`. `python3 tools/demo.py web home en BE` serves the
dashboard with demo data and a month of history on `https://127.0.0.1:8443` (add
`--pairing` for a device waiting for its button, `--login` for the login page with
password `demo`; the certificate page is on `http://127.0.0.1:8444/certificaat`).

## Roadmap
Shipped: the e-ink panel (2.9" V1 and V2), the web dashboard with HTTPS and password,
English and Dutch, Belgium / the Netherlands, the installer for any Raspberry Pi.

### Other Waveshare panels
Drivers are cheap (Waveshare's MIT Python drivers share one interface); the layout per
size is the work. Layouts can be built and checked without the panel: frames render to
PNG and are compared with reference images in the tests.

| Panel | Pixels | Effort |
|---|---|---|
| 2.9" V1 / V2 | 296x128 | supported |
| 2.66" | 296x152 | small: same layout, a bit more height |
| 2.13" (popular, Pi Zero size) | 250x122 | medium: narrower graph, tighter text |
| 4.2" | 400x300 | large: own layout, room for today's totals and battery cards |
| 7.5" and up | 800x480 | large: a small dashboard of its own |
| colour (red/yellow) | various | needs a slow mode: 15-30 s refreshes, no partial refresh |

- [ ] 2.13" and 2.66" layouts
- Larger and colour panels: welcome as a pull request (driver adapter + layout +
  reference images), see [CONTRIBUTING.md](CONTRIBUTING.md)

### Later ideas
- Solar kWh meter (HomeWizard, on the inverter circuit): true self-sufficiency and own
  use of solar, and "House + solar" split into house and solar
- Daily bars of "Off grid" / "From battery" in the 7 d / 30 d graph
- Battery health over time: kWh per cycle per battery, by month
- CSV download of the monthly summary files
- Wall-tablet mode: larger text, no scrolling
- Phone notifications for a new peak

### Open checks
- The battery power sign (+ = charging) follows HomeWizard's documented convention; not
  yet confirmed on a sunny day.

## Licence
MIT, see [LICENSE](LICENSE); Waveshare's driver files keep their own MIT notice. Issues
are welcome; see [CONTRIBUTING.md](CONTRIBUTING.md). HomeWizard and Waveshare are
trademarks of their owners; this project is not affiliated with either.
