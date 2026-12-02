"""Which HomeWizard devices exist on the network, and which ones we hold a token for."""
import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Mapping, Optional

SUPPORTED_PRODUCTS = {"HWE-P1", "HWE-BAT"}  # P1 meter, Plug-In Battery
DISCOVERY_TIMEOUT_S = 15
ROLE_PREFIXES = {"p1meter-": "meter", "battery-": "battery"}
ROLE_LABELS = {"meter": "P1 meter", "battery": "Battery"}  # English; role_labels() for the chosen language


def role_labels(text) -> Dict[str, str]:
    """The role words in the screen's language (texts.Texts)."""
    return {role: text(f"role_{role}") for role in ROLE_LABELS}


def role_of(name: str) -> str:
    for prefix, role in ROLE_PREFIXES.items():
        if name.startswith(prefix):
            return role
    return "other"


def parse_names(text: str) -> Dict[str, str]:
    """'B2C3=Garage,E5F6=Living' -> {'B2C3': 'Garage', 'E5F6': 'Living'} (keys match name endings)."""
    names = {}
    for item in text.split(","):
        if "=" in item:
            ending, name = item.split("=", 1)
            if ending.strip() and name.strip():
                names[ending.strip().upper()] = name.strip()
    return names


def own_name(name: str, names: Mapping[str, str]) -> Optional[str]:
    """The owner's name for a device whose name ends with a configured key.
    The longest matching key wins, so a full device name beats a short ending;
    an empty name means "no own name"."""
    matches = [ending for ending in names if name.upper().endswith(ending)]
    return names[max(matches, key=len)] if matches else None


class NameFile:
    """Own names set from the web dashboard: {"names": {"battery-A1B2C3": "Garage"}}.

    They take precedence over `defaults` (EINK_DEVICE_NAMES). The file is read again
    only when it changes, so checking it every poll costs one stat() call.
    """

    def __init__(self, path: Optional[Path], defaults: Mapping[str, str]):
        self._path = path
        self._defaults = dict(defaults)
        self._stamp = None
        self._names = dict(defaults)

    def current(self) -> Dict[str, str]:
        if self._path is None:
            return self._names
        try:
            stat = self._path.stat()
            stamp = (stat.st_mtime_ns, stat.st_size)
        except OSError:
            stamp = None
        if stamp != self._stamp:
            self._stamp = stamp
            self._names = {**self._defaults, **self._load()} if stamp else dict(self._defaults)
        return self._names

    def _load(self) -> Dict[str, str]:
        try:
            names = json.loads(self._path.read_text()).get("names", {})
            return {str(key).upper(): str(value).strip() for key, value in names.items()}
        except (OSError, ValueError, AttributeError) as error:
            print(f"names file not read: {error}")
            return {}


def short_name(name: str, names: Mapping[str, str] = {}) -> str:
    """'battery-A1B2C3' -> 'Garage' if named, else the last 4 characters: 'B2C3'."""
    return own_name(name, names) or name.split("-", 1)[-1][-4:]


def label_of(name: str, names: Mapping[str, str] = {}, roles: Mapping[str, str] = ROLE_LABELS) -> str:
    """'battery-A1B2C3' -> 'Battery Garage' if named, else 'Battery A1B2C3'."""
    role = role_of(name)
    if role not in roles:
        return name
    return f"{roles[role]} {own_name(name, names) or name.split('-', 1)[-1]}"


@dataclass(frozen=True)
class Device:
    name: str  # mDNS instance name, e.g. "battery-D4E5F6"
    token: str

    @property
    def role(self) -> str:
        return role_of(self.name)


@dataclass(frozen=True)
class Found:
    name: str
    address: str
    product_type: str


def parse_avahi(output: str) -> List[Found]:
    """Parse `avahi-browse -rtp` output; keeps resolved IPv4 entries of supported products."""
    found: Dict[str, Found] = {}
    for line in output.splitlines():
        fields = line.split(";")
        if len(fields) < 10 or fields[0] != "=" or fields[2] != "IPv4":
            continue
        txt = dict(item.strip('"').split("=", 1) for item in fields[9].split(" ") if "=" in item)
        product_type = txt.get("product_type", "")
        if product_type in SUPPORTED_PRODUCTS:
            found[fields[3]] = Found(fields[3], fields[7], product_type)
    return list(found.values())


def discover(run: Callable = subprocess.run) -> List[Found]:
    try:
        result = run(["avahi-browse", "-rtp", "_homewizard._tcp"],
                     capture_output=True, text=True, timeout=DISCOVERY_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError) as error:
        print(f"device discovery failed: {error}")
        return []
    return parse_avahi(result.stdout)


class TokenStore:
    """One JSON file per paired device: {"name": ..., "token": ..., "mdns": <device name>}."""

    def __init__(self, directory: Path):
        self._directory = directory
        self._paths: Dict[str, Path] = {}
        self._devices = self._load()

    def _load(self) -> Dict[str, Device]:
        devices = {}
        if not self._directory.is_dir():
            return devices
        for path in sorted(self._directory.iterdir()):
            if path.suffix == ".tmp" or not path.is_file():  # skips the state/ folder
                continue
            try:
                data = json.loads(path.read_text())
                devices[data["mdns"]] = Device(data["mdns"], data["token"])
                self._paths[data["mdns"]] = path
            except (OSError, ValueError, KeyError, TypeError) as error:
                print(f"ignoring token file {path.name}: {error}")
        return devices

    def devices(self) -> List[Device]:
        return list(self._devices.values())

    def is_paired(self, name: str) -> bool:
        return name in self._devices

    def add(self, name: str, token: str, client_name: str) -> None:
        self._directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = self._directory / f"{name}.json"
        temporary = path.with_name(path.name + ".tmp")
        content = json.dumps({"name": client_name, "token": token, "mdns": name})
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w") as file:
            file.write(content)
        os.replace(temporary, path)
        self._devices[name] = Device(name, token)
        self._paths[name] = path

    def remove(self, name: str) -> None:
        path = self._paths.pop(name, None)
        self._devices.pop(name, None)
        if path:
            path.unlink(missing_ok=True)
