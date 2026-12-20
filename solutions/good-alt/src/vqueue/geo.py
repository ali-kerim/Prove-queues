import math

from .rules import SPEED_MS

EARTH_R = 6371008.8


def metres(a, b):
    """Расстояние по прямой между (lat, lon) и (lat, lon), формула гаверсинусов."""
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dphi = p2 - p1
    dlam = math.radians(b[1] - a[1])
    h = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlam / 2) ** 2
    return 2 * EARTH_R * math.asin(min(1.0, math.sqrt(h)))


def travel_s(distance_m):
    """Время в пути в целых секундах при расчётной скорости."""
    return int(round(distance_m / SPEED_MS))
