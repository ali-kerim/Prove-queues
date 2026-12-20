import json
from dataclasses import dataclass


@dataclass(frozen=True)
class Site:
    stations: dict   # station_uuid -> (lat, lon), в порядке конфигурации
    unload: tuple    # (lat, lon)
    home: dict       # unit_uuid -> station_uuid


def load_site(path):
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    stations = {s["station_uuid"]: (float(s["lat"]), float(s["lon"])) for s in raw["stations"]}
    unload = (float(raw["unload"]["lat"]), float(raw["unload"]["lon"]))
    home = dict(raw["units"])
    unknown = set(home.values()) - set(stations)
    if unknown:
        raise ValueError(f"машины закреплены за неизвестными станциями: {sorted(unknown)}")
    return Site(stations, unload, home)
