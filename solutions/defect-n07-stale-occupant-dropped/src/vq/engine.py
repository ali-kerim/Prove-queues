"""Обработка телеметрии: состояние машин, очереди станций, рекомендации.

Модуль не знает ни про Kafka, ни про часы компьютера: «сейчас» — наибольший
`ts` среди учтённых сообщений. Вся обработка — метод Engine.handle().
"""
from __future__ import annotations

import json
import math
import time
from typing import Any

from .config import Site, distance_m

TOPIC_QUEUE = "queue.v1"
TOPIC_DECISION = "decision.v1"

TO_STATION, WAITING, SERVING, TO_UNLOAD = "to_station", "waiting", "serving", "to_unload"


def iso(t: int) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def parse_message(raw: Any) -> dict | None:
    """Проверяет объект telemetry.v1; None — сообщение непригодно."""
    if not isinstance(raw, dict):
        return None
    uid = raw.get("unit_uuid")
    if not isinstance(uid, str):
        return None
    vals = {}
    for k in ("ts", "lat", "lon", "speed_kmh"):
        v = raw.get(k)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            return None
        vals[k] = v
    if not (-90 <= vals["lat"] <= 90 and -180 <= vals["lon"] <= 180):
        return None
    return {"unit_uuid": uid, **vals}


class Unit:
    __slots__ = ("uid", "own", "last_ts", "state", "target", "at", "entry_ts",
                 "in_unload", "evaluated", "eta", "qst")

    def __init__(self, uid: str, own: int):
        self.uid = uid
        self.own = own
        self.last_ts: int | None = None
        self.state: str | None = None
        self.target = own          # станция, к которой едет (своя или рекомендованная)
        self.at: int | None = None  # станция, в радиусе которой стоит
        self.entry_ts: int | None = None  # момент входа в радиус (приезд ожидающей)
        self.in_unload = False
        self.evaluated = False     # рекомендация за этот заезд уже считалась
        self.eta: int | None = None
        self.qst = own             # в очереди какой станции учитывается


class Engine:
    def __init__(self, site: Site):
        self.site = site
        self.c = site.constants
        n = len(site.stations)
        self.now: int | None = None
        self.units: dict[str, Unit] = {}
        # состояние станции: кто занял, когда, когда вышел из радиуса
        self.occ: list[list] = [[None, None, None] for _ in range(n)]
        self.last_pub: list[tuple] = [() for _ in range(n)]
        # путь «точка разгрузки → станция», нужен для машин «к разгрузке»
        self.unl_to_st = [distance_m(site.unload[0], site.unload[1], s[1], s[2])
                          for s in site.stations]

    # ---- вход ---------------------------------------------------------

    def handle_raw(self, line: str | bytes) -> list[tuple[str, str, dict]]:
        """Строка JSON -> публикации. Битая строка даёт пустой результат."""
        try:
            raw = json.loads(line)
        except (ValueError, TypeError):
            return []
        msg = parse_message(raw)
        if msg is None:
            return []
        return self.handle(msg)

    def handle(self, msg: dict) -> list[tuple[str, str, dict]]:
        """Одно сообщение telemetry.v1 -> список (топик, ключ, значение)."""
        u = self.units.get(msg["unit_uuid"])
        if u is None:
            return []
        ts = int(msg["ts"])
        if u.last_ts is not None and ts <= u.last_ts:
            return []  # дубль или нарушение порядка
        if self.now is None or ts > self.now:
            self.now = ts
        out: list[tuple[str, str, dict]] = []
        first = u.last_ts is None
        u.last_ts = ts
        speed = msg["speed_kmh"]
        stopped = speed < self.c.stopped_kmh
        site = self.site
        d_st = [distance_m(msg["lat"], msg["lon"], s[1], s[2]) for s in site.stations]
        d_unl = distance_m(msg["lat"], msg["lon"], site.unload[0], site.unload[1])
        r = self.c.radius_m
        near = min(range(len(d_st)), key=d_st.__getitem__)
        near = near if d_st[near] < r else None

        if first:
            u.state = TO_STATION

        if u.state == SERVING:
            if d_st[u.at] >= r:
                self._leave_station(u, ts)
        elif u.state == WAITING:
            if d_st[u.at] >= r:
                u.state, u.at, u.entry_ts = TO_STATION, None, None
            elif stopped and not self._busy(u.at, ts):
                self._occupy(u, u.at, ts)
        if u.state == TO_UNLOAD:
            if d_unl < r:
                u.in_unload = True
            elif u.in_unload:
                u.state, u.in_unload, u.target = TO_STATION, False, u.own
        if u.state == TO_STATION and near is not None:
            if not self._busy(near, ts):
                if stopped:
                    self._occupy(u, near, ts)
            else:
                u.state, u.at, u.entry_ts = WAITING, near, ts

        # расчётный приезд
        v = self.c.speed_ms
        if u.state == TO_STATION:
            u.qst = u.target
            u.eta = round(ts + d_st[u.target] / v)
        elif u.state == WAITING:
            u.qst, u.eta = u.at, u.entry_ts
        elif u.state == TO_UNLOAD:
            u.qst = u.own
            u.eta = round(ts + (d_unl + self.unl_to_st[u.own]) / v)
        else:
            u.qst, u.eta = u.at, None

        if u.state == TO_STATION and not u.evaluated and d_st[u.own] < self.c.decision_radius_m:
            out.append(self._decide(u, d_st, ts))

        out.extend(self._publish_queues())
        return out

    # ---- станции ------------------------------------------------------

    def _free_time(self, s: int) -> int | None:
        occupant, t, exit_ts = self.occ[s]
        if occupant is None:
            return None
        end = t + self.c.occupy_s
        return end if exit_ts is None else min(end, exit_ts)

    def _busy(self, s: int, t: int) -> bool:
        f = self._free_time(s)
        return f is not None and t < f

    def _occupy(self, u: Unit, s: int, ts: int) -> None:
        self.occ[s] = [u.uid, ts, None]
        u.state, u.at, u.entry_ts = SERVING, s, None

    def _leave_station(self, u: Unit, ts: int) -> None:
        st = self.occ[u.at]
        if st[0] == u.uid and st[2] is None:
            st[2] = ts
        u.state, u.at, u.in_unload = TO_UNLOAD, None, False
        u.target = u.own
        u.evaluated = False  # побывала на станции: следующая рекомендация разрешена

    # ---- очереди ------------------------------------------------------

    def _queues(self, now: int, exclude: str | None = None) -> list[list[tuple]]:
        """Очередь каждой станции: [(unit, eta|None, service_start, free_at, wait)]."""
        c = self.c
        per: list[list[tuple[int, str]]] = [[] for _ in self.site.stations]
        for u in self.units.values():
            if u.last_ts is None or u.uid == exclude or u.state == SERVING:
                continue
            if now - u.last_ts > c.fresh_s or u.eta > now + c.horizon_s:
                continue
            per[u.qst].append((u.eta, u.uid))
        result = []
        for s, lst in enumerate(per):
            lst.sort()
            entries = []
            prev_free = None
            occupant, t, _ = self.occ[s]
            if occupant is not None and occupant != exclude:
                if self._busy(s, now):
                    if now - self.units[occupant].last_ts <= c.fresh_s:
                        prev_free = t + c.occupy_s
                        entries.append((occupant, None, t, prev_free, 0))
                else:
                    # Станция уже свободна, но ждущая машина ещё не заняла её (сообщения от неё
                    # не было): начало обслуживания не раньше освобождения, а не её приезда.
                    prev_free = self._free_time(s)
            for eta, uid in lst:
                start = eta if prev_free is None else max(eta, prev_free)
                prev_free = start + c.occupy_s
                entries.append((uid, eta, start, prev_free, start - eta))
            result.append(entries)
        return result

    def _publish_queues(self) -> list[tuple[str, str, dict]]:
        out = []
        for s, entries in enumerate(self._queues(self.now)):
            key = tuple(entries)
            if key == self.last_pub[s]:
                continue
            self.last_pub[s] = key
            sid = self.site.stations[s][0]
            out.append((TOPIC_QUEUE, sid, {
                "station_uuid": sid, "at": iso(self.now),
                "queue": [{"unit_uuid": uid,
                           "eta": None if eta is None else iso(eta),
                           "service_start": iso(start), "free_at": iso(free),
                           "wait_seconds": wait}
                          for uid, eta, start, free, wait in entries]}))
        return out

    # ---- рекомендация -------------------------------------------------

    def _decide(self, u: Unit, d_st: list[float], ts: int) -> tuple[str, str, dict]:
        u.evaluated = True
        base = {"unit_uuid": u.uid, "at": iso(self.now)}
        if self.now - ts > self.c.fresh_s:
            return (TOPIC_DECISION, u.uid, {**base, "result": "rejected",
                                            "reason": "stale_telemetry"})
        queues = self._queues(self.now, exclude=u.uid)
        v = self.c.speed_ms
        waits = []
        for s, entries in enumerate(queues):
            arrive = round(ts + d_st[s] / v)
            release = None
            for _uid, eta, _start, free, _w in entries:
                if eta is None or eta < arrive:
                    release = free
            waits.append(0 if release is None else max(0, release - arrive))
        best = min(range(len(waits)), key=lambda s: (waits[s], s != u.own, d_st[s]))
        gain = waits[u.own] - waits[best]
        if gain < self.c.min_gain_s:
            return (TOPIC_DECISION, u.uid, {**base, "result": "rejected", "reason": "no_gain"})
        u.target = best
        u.qst = best
        u.eta = round(ts + d_st[best] / v)
        return (TOPIC_DECISION, u.uid, {
            **base, "result": "recommended",
            "from_station": self.site.stations[u.own][0],
            "to_station": self.site.stations[best][0], "gain_seconds": gain})

    # ---- снимок состояния (для рестарта сервиса) ----------------------

    def snapshot(self) -> dict:
        return {
            "now": self.now,
            "occ": self.occ,
            "last_pub": [[list(e) for e in q] for q in self.last_pub],
            "units": {k: {s: getattr(u, s) for s in Unit.__slots__}
                      for k, u in self.units.items() if u.last_ts is not None},
        }

    def restore(self, snap: dict) -> None:
        self.now = snap["now"]
        self.occ = [list(o) for o in snap["occ"]]
        self.last_pub = [tuple(tuple(e) for e in q) for q in snap["last_pub"]]
        for k, d in snap["units"].items():
            u = self.units[k]
            for s, v in d.items():
                setattr(u, s, v)


def make_engine(site: Site) -> Engine:
    e = Engine(site)
    for uid, own in site.units.items():
        e.units[uid] = Unit(uid, own)
    return e
