"""Координаты и расстояния базовой карты (generator/FORMAT.md, «Базовая карта»)."""
import math

BASE_LAT = 49.1288  # широта разгрузки
LON = 142.6601  # все точки на одном меридиане
M_PER_DEG = 111194.92664  # сфера R = 6371 км
EARTH_R = 6371000.0

# метров к северу от разгрузки
STATION_M = {"S1": 5000, "S2": 7980, "S3": -5000, "S4": -7980}


def lat_from_m(meters_north_of_unload):
    """Широта точки; округление до 7 знаков делается здесь один раз."""
    return round(BASE_LAT + meters_north_of_unload / M_PER_DEG, 7)


def distance_m(lat1, lon1, lat2, lon2):
    """Расстояние по прямой между координатами (сфера R = 6371 км)."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_R * math.asin(math.sqrt(a))


def tolerance_s(max_travel_s):
    """Допуск проверки времени: 2 с + 0,2 % наибольшего времени в пути (A-ROUNDING)."""
    return round(2 + 0.002 * max_travel_s, 2)
