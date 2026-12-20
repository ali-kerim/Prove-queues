import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))

from vqueue.engine import Engine, iso  # noqa: E402
from vqueue.geo import metres  # noqa: E402
from vqueue.site import Site  # noqa: E402

LON = 142.6601
# широта = 111195 м на градус: 0.001 градуса ~ 111 м
S1 = (49.1000, LON)
UNLOAD = (49.1100, LON)       # ~1112 м севернее S1


def site(unload=UNLOAD):
    return Site({"S1": S1}, unload, {"T-01": "S1", "T-02": "S1"})


def msg(unit, ts, lat, speed=0):
    import json
    return json.dumps({"unit_uuid": unit, "ts": ts, "lat": lat, "lon": LON, "speed_kmh": speed})


def last_queue(outs, station="S1"):
    qs = [v for t, k, v in outs if t == "queue.v1" and k == station]
    return qs[-1] if qs else None


class ToUnloadStaysInQueue(unittest.TestCase):
    def run_leave(self, unload):
        e = Engine(site(unload))
        t0 = 1_000_000
        outs = e.handle(msg("T-01", t0, S1[0]))                 # занял станцию
        outs += e.handle(msg("T-01", t0 + 60, S1[0] + 0.001, 36))  # вышла из радиуса (~111 м)
        return e, outs, t0 + 60

    def test_in_own_queue_with_formula_eta(self):
        e, outs, ts = self.run_leave(UNLOAD)
        q = last_queue(outs)
        self.assertEqual([x["unit_uuid"] for x in q["queue"]], ["T-01"])
        pos = (S1[0] + 0.001, LON)
        path = metres(pos, UNLOAD) + metres(UNLOAD, S1)
        self.assertEqual(q["queue"][0]["eta"], iso(ts + int(round(path / 10))))
        self.assertEqual(q["queue"][0]["wait_seconds"], 0)

    def test_arrival_beyond_horizon_not_in_queue(self):
        far = (49.1000 + 0.2, LON)   # ~22 км до разгрузки: приезд позже 30 минут
        e, outs, ts = self.run_leave(far)
        q = last_queue(outs)
        self.assertEqual(q["queue"], [])

    def test_first_message_after_exit_keeps_unit(self):
        e = Engine(site())
        t0 = 1_000_000
        e.handle(msg("T-01", t0, S1[0]))
        e.handle(msg("T-01", t0 + 5, S1[0] + 0.001, 36))
        outs = e.handle(msg("T-02", t0 + 6, S1[0] + 0.01, 36))   # другая машина двигает «сейчас»
        q = last_queue(outs)
        self.assertEqual({x["unit_uuid"] for x in q["queue"]}, {"T-01", "T-02"})


if __name__ == "__main__":
    unittest.main()
