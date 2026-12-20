"""Очередь к станции и совет машине — чистые расчёты по текущему состоянию парка."""
from typing import NamedTuple, Optional

from .geo import metres, travel_s
from .rules import FRESH_S, HOLD_S, HORIZON_S, MIN_GAIN_S
from .unit import TO_STATION


class Slot(NamedTuple):
    unit: str
    eta: Optional[int]
    start: int
    free_at: int
    wait: int


def eta_of(fleet, u, station):
    """Приезд машины к станции `station` из последней известной позиции."""
    st = fleet.site.stations[station]
    if u.leg == TO_STATION:
        if u.at_station and station == u.target:
            return u.entered_ts
        return u.ts + travel_s(metres(u.pos, st))
    path = metres(u.pos, fleet.site.unload) + metres(fleet.site.unload, st)
    return u.ts + travel_s(path)


def queue_of(fleet, station, skip=None):
    now = fleet.now
    holder = fleet.yard.holder[station]
    slots = []
    free = None
    if holder is not None and holder is not skip:
        free = holder.occupied_at + HOLD_S
        slots.append(Slot(holder.uuid, None, holder.occupied_at, free, 0))
    waiting = []
    for u in fleet.units.values():
        if u is skip or u is holder or not u.seen or u.target != station:
            continue
        if u.served and u.leg == TO_STATION:
            continue   # обслужена и ещё в радиусе станции; «к разгрузке» остаётся в очереди
        if now - u.ts > FRESH_S:
            continue
        eta = eta_of(fleet, u, station)
        if eta > now + HORIZON_S:
            continue
        waiting.append((eta, u.uuid))
    for eta, uuid in sorted(waiting):
        start = eta if free is None else max(eta, free)
        free = start + HOLD_S
        slots.append(Slot(uuid, eta, start, free, start - eta))
    return slots


def advise(fleet, u):
    """Решение decision.v1 (без полей unit_uuid и at) для машины, которой пора считать."""
    if fleet.now - u.ts > FRESH_S:
        return {"result": "rejected", "reason": "stale_telemetry"}
    waits = {}
    for s, pos in fleet.site.stations.items():
        mine = u.ts + travel_s(metres(u.pos, pos))
        release = None
        for slot in queue_of(fleet, s, skip=u):
            if slot.eta is None or slot.eta < mine:
                release = slot.free_at
        waits[s] = 0 if release is None else max(0, release - mine)
    best = min(waits, key=lambda s: (waits[s], s != u.home,
                                     metres(u.pos, fleet.site.stations[s])))
    gain = waits[u.home] - waits[best]
    if gain < MIN_GAIN_S:
        return {"result": "rejected", "reason": "no_gain"}
    u.redirect = best
    return {"result": "recommended", "from_station": u.home, "to_station": best,
            "gain_seconds": gain}
