"""Обработка одного сообщения: общая для консьюмера и для офлайн-прогона."""
from dataclasses import asdict
from datetime import datetime, timezone

from .fleet import Fleet
from .message import parse_fix
from .projection import advise, queue_of
from .unit import Unit

QUEUE_TOPIC = "queue.v1"
DECISION_TOPIC = "decision.v1"


def iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _slot_json(s):
    return {"unit_uuid": s.unit, "eta": None if s.eta is None else iso(s.eta),
            "service_start": iso(s.start), "free_at": iso(s.free_at), "wait_seconds": s.wait}


class Engine:
    def __init__(self, site):
        self.site = site
        self.fleet = Fleet(site)
        self.published = {s: () for s in site.stations}

    def handle(self, raw):
        """Сообщение -> список (топик, ключ, значение). Битое сообщение даёт пустой список."""
        fix = parse_fix(raw, self.site.home)
        if fix is None:
            return []
        before = self.fleet.units[fix.unit].ts
        due = self.fleet.ingest(fix)
        out = []
        if due is not None:
            verdict = advise(self.fleet, due)
            value = {"unit_uuid": due.uuid, "at": iso(self.fleet.now), **verdict}
            out.append((DECISION_TOPIC, due.uuid, value))
        if self.fleet.units[fix.unit].ts == before:
            return out   # сообщение проигнорировано, состояние не менялось
        for station in self.site.stations:
            slots = tuple(queue_of(self.fleet, station))
            if slots != self.published[station]:
                self.published[station] = slots
                out.append((QUEUE_TOPIC, station, {
                    "station_uuid": station, "at": iso(self.fleet.now),
                    "queue": [_slot_json(s) for s in slots]}))
        return out

    def snapshot(self):
        """Всё состояние процессора одним JSON-совместимым словарём (для changelog-топика)."""
        f = self.fleet
        return {"now": f.now,
                "units": [asdict(u) for u in f.units.values()],
                "holder": {s: (h.uuid if h else None) for s, h in f.yard.holder.items()},
                "released_at": f.yard.released_at,
                "published": {s: [list(x) for x in q] for s, q in self.published.items()}}

    def restore(self, snap):
        from .projection import Slot
        f = self.fleet
        f.now = snap["now"]
        for d in snap["units"]:
            d["pos"] = tuple(d["pos"])
            f.units[d["uuid"]] = Unit(**d)
        f.yard.units = f.units
        f.yard.holder = {s: (f.units[u] if u else None) for s, u in snap["holder"].items()}
        f.yard.released_at = dict(snap["released_at"])
        self.published = {s: tuple(Slot(*x) for x in q) for s, q in snap["published"].items()}
