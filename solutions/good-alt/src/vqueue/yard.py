"""Занятость станций: кто держит станцию и когда она освободилась."""
from .rules import FRESH_S, HOLD_S


class Yard:
    def __init__(self, station_ids, units):
        self.units = units
        self.holder = {s: None for s in station_ids}
        self.released_at = {}

    def try_occupy(self, unit, ts):
        s = unit.target
        if self.holder[s] is not None:
            return False
        unit.occupied_at = max(ts, self.released_at.get(s, ts))
        self.holder[s] = unit
        return True

    def release(self, station, moment, now):
        """Станция свободна с момента `moment`; первая ждавшая машина занимает её сразу.

        Только машина со свежей позицией — не старше «сейчас» (`now`) больше чем на 30 с.
        Устаревшая исключена из очереди (Q-STALE), а занявшую станцию устаревание уже
        не касается (Q-STALE-OCC): отдать станцию ей значило бы вернуть в очередь машину
        без свежей позиции. Она займёт станцию своим следующим сообщением (`try_occupy`).
        """
        h = self.holder[station]
        if h is not None:
            h.occupied_at = None
            h.served = True
            self.holder[station] = None
        self.released_at[station] = moment
        waiting = [u for u in self.units.values()
                   if u.target == station and u.at_station and not u.served
                   and u.occupied_at is None and u.entered_ts is not None
                   and u.entered_ts <= moment and now - u.ts <= FRESH_S]
        if waiting:
            nxt = min(waiting, key=lambda u: (u.entered_ts, u.uuid))
            nxt.occupied_at = moment
            self.holder[station] = nxt

    def settle(self, now):
        """Освободить станции, где 230 с занявшей машины истекли к моменту `now`."""
        for station in self.holder:
            while True:
                h = self.holder[station]
                if h is None or h.occupied_at + HOLD_S > now:
                    break
                self.release(station, h.occupied_at + HOLD_S, now)
