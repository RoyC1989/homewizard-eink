"""The screen's texts in the chosen language, from lang/<code>.json (section "panel").

A language is one file holding both the panel's and the web dashboard's texts; adding
one is adding a file. Values use str.format placeholders: "peak {kw:.1f} kW".
"""
import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping, Optional

DEFAULT_LANGUAGE = "en"
HERE = Path(__file__).resolve().parent


def lang_dir() -> Path:
    """Next to the app once installed; in the repository one folder up."""
    return HERE / "lang" if (HERE / "lang").is_dir() else HERE.parent / "lang"


def languages(folder: Optional[Path] = None):
    return sorted(path.stem for path in (folder or lang_dir()).glob("*.json"))


class Texts:
    def __init__(self, strings: Mapping[str, Any]):
        self._strings = strings

    def __call__(self, key: str, **values) -> str:
        return self._strings[key].format(**values)

    def items(self, key: str):
        """A list value, such as the weekday names."""
        return self._strings[key]


@lru_cache(maxsize=None)
def load(code: str = DEFAULT_LANGUAGE, folder: Optional[Path] = None) -> Texts:
    folder = folder or lang_dir()
    path = folder / f"{code}.json"
    if not path.exists():
        raise ValueError(f"unknown language {code!r}; available: {', '.join(languages(folder))}")
    return Texts(json.loads(path.read_text(encoding="utf-8"))["panel"])
