"""Константы сервиса и разбор конфигурации площадки (site.json)."""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Constants:
    service_s: int = 200          # обслуживание
    maneuver_s: int = 30          # манёвр между машинами
    speed_kmh: float = 36.0       # расчётная скорость
    radius_m: float = 50.0        # радиус станции и точки разгрузки
    stopped_kmh: float = 1.0      # «стоит» — скорость меньше
    decision_radius_m: float = 1500.0
    horizon_s: int = 30 * 60
    fresh_s: int = 30             # позиция свежая, если не старше
    min_gain_s: int = 60

    @property
    def speed_ms(self) -> float:
        return self.speed_kmh / 3.6

    @property
    def occupy_s(self) -> int:
        """Сколько станция занята одной машиной: обслуживание + манёвр (230 с)."""
        return self.service_s + self.maneuver_s


@dataclass(frozen=True)
class Site:
    stations: tuple  # ((station_uuid, lat, lon), ...) в порядке конфигурации
    unload: tuple    # (lat, lon)
    units: dict      # unit_uuid -> индекс своей станции
    constants: Constants = field(default_factory=Constants)

    @staticmethod
    def from_dict(d: dict, constants: Constants | None = None) -> "Site":
        stations = tuple((s["station_uuid"], float(s["lat"]), float(s["lon"]))
                         for s in d["stations"])
        index = {s[0]: i for i, s in enumerate(stations)}
        units = {u: index[s] for u, s in d["units"].items()}
        unload = (float(d["unload"]["lat"]), float(d["unload"]["lon"]))
        return Site(stations, unload, units, constants or Constants())

    @staticmethod
    def load(path: str, constants: Constants | None = None) -> "Site":
        with open(path, encoding="utf-8") as f:
            return Site.from_dict(json.load(f), constants)


_R = 6371000.0


def distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Расстояние по прямой (гаверсинус), метры."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * _R * math.asin(min(1.0, math.sqrt(a)))
