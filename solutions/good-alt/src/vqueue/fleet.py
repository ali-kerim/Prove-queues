"""Переходы состояния машины по телеметрии."""
from .geo import metres
from .rules import ADVICE_RADIUS_M, RADIUS_M, STOPPED_KMH
from .unit import TO_STATION, TO_UNLOAD, Unit
from .yard import Yard


class Fleet:
    def __init__(self, site):
        self.site = site
        self.units = {u: Unit(u, st) for u, st in site.home.items()}
        self.yard = Yard(site.stations, self.units)
        self.now = 0

    def ingest(self, fix):
        """Учесть сообщение. Возвращает машину, если для неё пора считать рекомендацию."""
        u = self.units[fix.unit]
        if u.seen and fix.ts <= u.ts:
            return None   # дубль или опоздавшее: ts не новее последнего учтённого
        self.now = max(self.now, fix.ts)
        self.yard.settle(self.now)
        u.seen, u.ts, u.pos, u.speed = True, fix.ts, fix.pos, fix.speed_kmh
        if u.leg == TO_STATION:
            self._near_station(u)
        else:
            self._near_unload(u)
        self.yard.settle(self.now)
        return u if self._due(u) else None

    def _near_station(self, u):
        inside = metres(u.pos, self.site.stations[u.target]) < RADIUS_M
        if not inside:
            u.entered_ts = None
        elif u.entered_ts is None:
            u.entered_ts = u.ts
        if not inside and (u.occupied_at is not None or u.served):
            if u.occupied_at is not None:
                self.yard.release(u.target, u.ts, self.now)
            u.leg, u.redirect = TO_UNLOAD, None
            u.at_station, u.seen_unload = False, False
            return
        if u.occupied_at is not None:
            u.at_station = True
            return
        u.at_station = inside and u.speed < STOPPED_KMH and not u.served
        if u.at_station:
            u.armed = False
            self.yard.try_occupy(u, u.ts)

    def _near_unload(self, u):
        if metres(u.pos, self.site.unload) < RADIUS_M:
            u.seen_unload = True
        elif u.seen_unload:
            u.leg, u.armed, u.served = TO_STATION, True, False
            u.seen_unload, u.at_station, u.entered_ts = False, False, None

    def _due(self, u):
        if u.leg != TO_STATION or u.at_station or u.occupied_at is not None or not u.armed:
            return False
        if metres(u.pos, self.site.stations[u.home]) < ADVICE_RADIUS_M:
            u.armed = False
            return True
        return False
