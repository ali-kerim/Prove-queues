"""Разбор и проверка одного сообщения telemetry.v1."""
import json
import math
from typing import NamedTuple, Optional


class Fix(NamedTuple):
    unit: str
    ts: int
    pos: tuple
    speed_kmh: float


def _num(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise ValueError("не число")
    return v


def parse_fix(raw, known_units) -> Optional[Fix]:
    """None — сообщение битое или чужое; оно пропускается, обработка идёт дальше."""
    try:
        d = json.loads(raw)
        unit = d["unit_uuid"]
        if not isinstance(unit, str) or unit not in known_units:
            return None
        ts = _num(d["ts"])
        if ts != int(ts):
            return None
        lat, lon, speed = _num(d["lat"]), _num(d["lon"]), _num(d["speed_kmh"])
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            return None
        return Fix(unit, int(ts), (float(lat), float(lon)), float(speed))
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
        return None
