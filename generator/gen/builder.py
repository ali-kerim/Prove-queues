"""Построение сценария из короткого описания (generator/FORMAT.md)."""
import json
from pathlib import Path

from .geo import STATION_M, lat_from_m, lon_from_m, LON
from .reference import fill_check

BASE_SITE_PATH = Path(__file__).resolve().parent.parent / "base-site.json"

BAD_LINES = {
    "truncated": '{"unit_uuid": "T-01", "ts": 17',
    "garbage": "@@@###",
    "empty": "",
}


class Scenario:
    """Накапливает строки telemetry.jsonl.

    Сообщения, добавленные msg/drive/stand, ждут в пачке и при flush() встают
    по возрастанию ts (при равных ts — в порядке добавления). dup/late/bad
    сначала делают flush и дописываются в конец, как пришедшие позже.
    """

    def __init__(self, name, title="", source=""):
        self.name = name
        self.title = title
        self.source = source
        self.checks = []  # описания проверок для expected.json (см. check())
        self.lines = []  # готовые строки без перевода строки
        self._pending = []  # (ts, порядковый номер, строка)
        self._now = None  # наибольший ts среди учтённых сообщений по уже записанным строкам
        self.max_travel_s = 0

    # --- координаты ---
    @staticmethod
    def m_at(station=None, north=0.0, unload_north=None):
        """Метры от разгрузки: либо `unload_north`, либо `north` м к северу от станции."""
        if unload_north is not None:
            return unload_north
        return STATION_M[station] + north

    # --- сообщения ---
    def _line(self, unit, ts, m, speed_kmh, east=0):
        lat = lat_from_m(m)
        return json.dumps({"unit_uuid": unit, "ts": ts, "lat": lat,
                           "lon": lon_from_m(east, lat) if east else LON, "speed_kmh": speed_kmh})

    def msg(self, unit, ts, m, speed_kmh=0, east=0):
        """Отдельное сообщение: машина в `m` метрах к северу от разгрузки и в `east` м к востоку от меридиана
        станций (east ≠ 0 — только для сценария на долготу: допуск в нём шире, A-ROUNDING)."""
        self._pending.append((ts, len(self._pending), self._line(unit, ts, m, speed_kmh, east)))

    def stand(self, unit, t0, m, until=None, speed_kmh=0):
        """Стоит: сообщения раз в секунду с t0 до `until` включительно (без until — одно)."""
        for ts in range(t0, (t0 if until is None else until) + 1):
            self.msg(unit, ts, m, speed_kmh)

    def drive(self, unit, t0, from_m, to_m, speed_kmh, until=None):
        """Едет из from_m к to_m: сообщения раз в секунду с t0, пока не доехала
        (последнее — не дальше to_m) или до `until` включительно."""
        v = speed_kmh / 3.6
        sign = 1 if to_m >= from_m else -1
        total = abs(to_m - from_m)
        self.max_travel_s = max(self.max_travel_s, total / v if v else 0)
        k = 0
        while k * v <= total + 1e-9:
            ts = t0 + k
            if until is not None and ts > until:
                break
            self.msg(unit, ts, from_m + sign * k * v, speed_kmh)
            k += 1

    def flush(self):
        for ts, _, line in sorted(self._pending, key=lambda p: (p[0], p[1])):
            self.lines.append(line)
        self._pending = []

    # --- отступления от «раз в секунду» ---
    def dup(self, k):
        """Дубль строки k (с 1)."""
        self.flush()
        self.lines.append(self.lines[k - 1])

    def now(self):
        """Наибольший ts среди уже записанных сообщений."""
        self.flush()
        best = None
        for line in self.lines:
            try:
                ts = json.loads(line)["ts"]
            except (ValueError, KeyError, TypeError):
                continue
            best = ts if best is None else max(best, ts)
        return best

    def late(self, unit, seconds, m, speed_kmh=0):
        """Опоздание на `seconds` с: ts на столько меньше «сейчас» к этому месту входа."""
        now = self.now()
        self.lines.append(self._line(unit, now - seconds, m, speed_kmh))

    def bad(self, kind):
        """Битая строка разрешённого вида: truncated, garbage, empty."""
        self.flush()
        self.lines.append(BAD_LINES[kind])

    # --- проверки ---
    def check(self, **spec):
        """Описание проверки: id, rules, kind, station_uuid или unit_uuid, after_line, compare, why
        (fill_check в reference.py). Контрольную точку, допуск и ожидаемый ответ даёт расчёт."""
        self.checks.append(spec)

    # --- запись ---
    def telemetry_bytes(self):
        self.flush()
        return "".join(l + "\n" for l in self.lines).encode("utf-8")

    def expected_bytes(self):
        """expected.json: описание сценария + расчёт (generator/gen/reference.py). Площадка — базовая."""
        self.flush()
        site = json.loads(BASE_SITE_PATH.read_text(encoding="utf-8"))
        checks = [fill_check(site, self.lines, spec)[0] for spec in self.checks]
        doc = {"format": 1, "scenario": self.name, "title": self.title, "source": self.source,
               "site": "base", "checks": checks}
        return (json.dumps(doc, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def site_bytes():
    return BASE_SITE_PATH.read_bytes()
