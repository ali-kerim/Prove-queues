"""Передача освободившейся станции ждущей машине и устаревание её позиции (Q-STALE).

ТЗ, «Очередь», п. 5: машина, чья последняя позиция старше «сейчас» больше чем на 30 с,
исключается из очереди до свежей позиции; ровно 30 с — ещё свежая. good-alt передаёт
станцию ждущей машине в момент освобождения (прочтение 1 в README), поэтому такая
машина не должна получать станцию: иначе она стала бы занявшей, а на занявшую
устаревание не действует (Q-STALE-OCC), и машина без свежей позиции попала бы в очередь.
"""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))

from vqueue.engine import Engine  # noqa: E402
from vqueue.projection import queue_of  # noqa: E402
from vqueue.site import Site  # noqa: E402

LON = 142.6601
S1 = (49.1000, LON)
IN = S1[0] + 0.0001      # ~11 м от S1: в радиусе
OUT = S1[0] + 0.001      # ~111 м: вне радиуса
UNLOAD = (49.1100, LON)
T0 = 1_000_000


def msg(unit, ts, lat, speed=0):
    return json.dumps({"unit_uuid": unit, "ts": ts, "lat": lat, "lon": LON, "speed_kmh": speed})


def engine(units=("T-01", "T-02")):
    return Engine(Site({"S1": S1}, UNLOAD, {u: "S1" for u in units}))


def holder(e):
    h = e.fleet.yard.holder["S1"]
    return None if h is None else (h.uuid, h.occupied_at)


def members(e):
    return [s.unit for s in queue_of(e.fleet, "S1")]


class ExitRelease(unittest.TestCase):
    """T-01 занимает S1 в T0, T-02 ждёт в радиусе с T0+1 и молчит; T-01 уезжает в `exit_ts`."""

    def run_exit(self, exit_ts):
        e = engine()
        e.handle(msg("T-01", T0, IN))
        e.handle(msg("T-02", T0 + 1, IN))
        for ts in range(T0 + 1, exit_ts):
            e.handle(msg("T-01", ts, IN))
        e.handle(msg("T-01", exit_ts, OUT, 36))
        return e

    def test_stale_waiter_does_not_get_station(self):
        e = self.run_exit(T0 + 36)            # позиция T-02 старше «сейчас» на 35 с
        self.assertIsNone(holder(e))
        self.assertNotIn("T-02", members(e))

    def test_waiter_exactly_30s_old_gets_station(self):
        e = self.run_exit(T0 + 31)            # ровно 30 с — ещё свежая
        self.assertEqual(holder(e), ("T-02", T0 + 31))
        self.assertEqual(members(e)[0], "T-02")

    def test_stale_waiter_occupies_on_its_fresh_message(self):
        e = self.run_exit(T0 + 36)
        e.handle(msg("T-02", T0 + 40, IN))    # свежая позиция: станция свободна, OC-OCCUPY
        self.assertEqual(holder(e), ("T-02", T0 + 40))
        self.assertEqual(members(e)[0], "T-02")


class TimeRelease(unittest.TestCase):
    """Освобождение по времени (230 с), пока T-01 продолжает стоять в радиусе."""

    def run_linger(self, waiter_ts):
        e = engine()
        e.handle(msg("T-01", T0, IN))
        e.handle(msg("T-02", T0 + 1, IN))
        if waiter_ts != T0 + 1:
            e.handle(msg("T-02", waiter_ts, IN))
        e.handle(msg("T-01", T0 + 231, IN))   # «сейчас» T0+231: станция освободилась в T0+230
        return e

    def test_stale_waiter_not_handed_station(self):
        e = self.run_linger(T0 + 1)           # возраст 230 с
        self.assertIsNone(holder(e))
        self.assertNotIn("T-02", members(e))

    def test_fresh_waiter_handed_station_at_release_moment(self):
        e = self.run_linger(T0 + 225)         # возраст 6 с
        self.assertEqual(holder(e), ("T-02", T0 + 230))


class FreshnessAtReleaseMoment(unittest.TestCase):
    """Ревью PR #45: свежесть ждущей — на момент освобождения, а не на «сейчас».

    T-02 встала в очередь первой и была свежей в момент освобождения (T0+230); то, что
    освобождение обнаружено её же сообщением в T0+256, не должно отдать станцию T-03.
    """

    def test_first_waiter_fresh_at_release_keeps_station_whoever_reports(self):
        for reporter in ("T-02", "T-03"):
            with self.subTest(reporter=reporter):
                e = engine(("T-01", "T-02", "T-03"))
                e.handle(msg("T-01", T0, IN))
                e.handle(msg("T-02", T0 + 1, IN))
                e.handle(msg("T-03", T0 + 5, IN))
                e.handle(msg("T-02", T0 + 225, IN))
                e.handle(msg("T-03", T0 + 228, IN))
                e.handle(msg(reporter, T0 + 256, IN))
                self.assertEqual(holder(e), ("T-02", T0 + 230))
                self.assertEqual(members(e)[:2], ["T-02", "T-03"])


class TwoWaiters(unittest.TestCase):
    def test_station_goes_to_first_fresh_waiter(self):
        e = engine(("T-01", "T-02", "T-03"))
        e.handle(msg("T-01", T0, IN))
        e.handle(msg("T-02", T0 + 1, IN))     # вошла первой, потом замолчала
        e.handle(msg("T-03", T0 + 6, IN))
        for ts in range(T0 + 7, T0 + 40):
            e.handle(msg("T-03", ts, IN))
        e.handle(msg("T-01", T0 + 40, OUT, 36))
        self.assertEqual(holder(e), ("T-03", T0 + 40))
        self.assertNotIn("T-02", members(e))


if __name__ == "__main__":
    unittest.main()
