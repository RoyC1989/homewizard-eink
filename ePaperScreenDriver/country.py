"""What differs per country (EINK_COUNTRY): the names of the meter's two tariffs and
whether the Belgian capacity tariff (monthly peak of quarter-hour averages) applies."""
from dataclasses import dataclass
from typing import Mapping


@dataclass(frozen=True)
class Country:
    code: str
    capacity_tariff: bool  # show the monthly peak and the quarter-hour budget
    tariffs: Mapping[int, str]  # the meter's tariff number -> text key; empty: not shown


COUNTRIES = {country.code: country for country in (
    Country("BE", True, {1: "tariff_day", 2: "tariff_night"}),  # Belgian meters: 1 = day
    Country("NL", False, {1: "tariff_low", 2: "tariff_normal"}),  # Dutch meters: 1 = low
    Country("none", False, {}),
)}
DEFAULT_COUNTRY = "none"


def country(code: str) -> Country:
    if code not in COUNTRIES:
        raise ValueError(f"unknown country {code!r}; supported: {', '.join(COUNTRIES)}")
    return COUNTRIES[code]
