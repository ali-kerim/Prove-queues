"""Тесты правил ТЗ без брокера: python3 -m unittest discover -s tests (из solutions/good)."""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))

from vq.config import Site  # noqa: E402
from vq.engine import make_engine  # noqa: E402

DEG = 1 / 111194.9266   # градусов широты на метр (R = 6371 км)
S_LAT = {"S1": 49.1737661, "S2": 49.2005659, "S3": 49.0838339, "S4": 49.0570341}
LON = 142.6601
UNLOAD_LAT = 49.1288
T0 = 1_757_930_400


def site(units=None):
    return Site.from_dict({
        "stations": [{"station_uuid": k, "lat": v, "lon": LON} for k, v in S_LAT.items()],
        "unload": {"lat": UNLOAD_LAT, "lon": LON},
        "units": units or {"A": "S1", "B": "S1", "C": "S1", "D": "S2"},
    })


def at(station, north_m):
    return S_LAT[station] + north_m * DEG


def msg(uid, ts, lat, speed=36.0):
    return {"unit_uuid": uid, "ts": ts, "lat": lat, "lon": LON, "speed_kmh": speed}


class Run:
    """Прогон: накапливает публикации по топикам."""

    def __init__(self, units=None):
        self.e = make_engine(site(units))
        self.queues, self.decisions = [], []

    def feed(self, *msgs):
        for m in msgs:
            for topic, _key, value in self.e.handle(m):
                (self.queues if topic == "queue.v1" else self.decisions).append(value)
        return self

    def last(self, station):
        return [q for q in self.queues if q["station_uuid"] == station][-1]


def parse_iso(s):
    import calendar
    import time
    return calendar.timegm(time.strptime(s, "%Y-%m-%dT%H:%M:%SZ"))


class StateTests(unittest.TestCase):
    def test_at_station_stopped_within_50m_occupies(self):
        r = Run().feed(msg("A", T0, at("S1", 49), 0.9))
        q = r.last("S1")["queue"]
        self.assertEqual(q[0]["unit_uuid"], "A")
        self.assertIsNone(q[0]["eta"])

    def test_speed_1_kmh_is_not_stopped(self):
        r = Run().feed(msg("A", T0, at("S1", 10), 1.0))
        e = r.last("S1")["queue"][0]
        self.assertIsNotNone(e["eta"])  # едет к станции, а не занимает её

    def test_50m_is_outside_radius(self):
        r = Run().feed(msg("A", T0, at("S1", 51), 0))
        self.assertIsNotNone(r.last("S1")["queue"][0]["eta"])

    def test_first_message_not_at_station_is_to_station(self):
        r = Run().feed(msg("A", T0, at("S1", 1000)))
        e = r.last("S1")["queue"][0]
        self.assertEqual(parse_iso(e["eta"]), T0 + 100)  # 1000 м / 10 м/с

    def test_to_unload_after_service_then_to_station(self):
        r = Run().feed(msg("A", T0, at("S1", 0), 0), msg("A", T0 + 10, at("S1", 60)))
        e = r.last("S1")["queue"][0]
        d_unl = (S_LAT["S1"] - UNLOAD_LAT) / DEG
        expect = T0 + 10 + (d_unl + 60 + d_unl) / 10
        self.assertAlmostEqual(parse_iso(e["eta"]), expect, delta=1.5)
        # прошла разгрузку и вышла из её радиуса -> снова к станции
        r.feed(msg("A", T0 + 400, UNLOAD_LAT + 10 * DEG),
               msg("A", T0 + 410, UNLOAD_LAT + 100 * DEG))
        e = r.last("S1")["queue"][0]
        self.assertAlmostEqual(parse_iso(e["eta"]), T0 + 410 + (d_unl - 100) / 10, delta=1.5)


class OccupancyTests(unittest.TestCase):
    def test_free_at_is_occupy_plus_230(self):
        r = Run().feed(msg("A", T0, at("S1", 5), 0))
        e = r.last("S1")["queue"][0]
        self.assertEqual(parse_iso(e["service_start"]), T0)
        self.assertEqual(parse_iso(e["free_at"]), T0 + 230)
        self.assertEqual(e["wait_seconds"], 0)

    def test_station_released_after_230_s(self):
        r = Run().feed(msg("A", T0, at("S1", 5), 0),
                       msg("B", T0 + 229, at("S1", 600)))
        self.assertEqual([x["unit_uuid"] for x in r.last("S1")["queue"]], ["A", "B"])
        r.feed(msg("B", T0 + 230, at("S1", 590)))
        self.assertEqual([x["unit_uuid"] for x in r.last("S1")["queue"]], ["B"])

    def test_station_released_when_occupant_leaves_radius(self):
        r = Run().feed(msg("A", T0, at("S1", 5), 0),
                       msg("B", T0 + 20, at("S1", 1600)),
                       msg("A", T0 + 40, at("S1", 60)))
        q = r.last("S1")["queue"]
        self.assertEqual(q[0]["unit_uuid"], "B")      # A уехала к разгрузке: далеко позади B
        self.assertEqual(q[0]["wait_seconds"], 0)     # станция уже свободна

    def test_waiting_in_radius_arrival_is_entry_moment(self):
        r = Run().feed(msg("A", T0, at("S1", 5), 0),
                       msg("B", T0 + 10, at("S1", 40), 5),   # вошла в радиус, станция занята
                       msg("B", T0 + 20, at("S1", 20), 0))
        b = r.last("S1")["queue"][1]
        self.assertEqual(parse_iso(b["eta"]), T0 + 10)
        self.assertEqual(parse_iso(b["service_start"]), T0 + 230)
        self.assertEqual(b["wait_seconds"], 220)

    def test_waiting_vehicle_occupies_after_release(self):
        r = Run().feed(msg("A", T0, at("S1", 5), 0),
                       msg("B", T0 + 10, at("S1", 20), 0),
                       msg("B", T0 + 229, at("S1", 20), 0),
                       msg("B", T0 + 230, at("S1", 20), 0))
        q = r.last("S1")["queue"]
        self.assertEqual(q[0]["unit_uuid"], "B")
        self.assertIsNone(q[0]["eta"])
        self.assertEqual(parse_iso(q[0]["service_start"]), T0 + 230)


class QueueTests(unittest.TestCase):
    def test_order_by_eta_and_chain(self):
        r = Run().feed(msg("A", T0, at("S1", 2000)), msg("B", T0, at("S1", 2010)),
                       msg("C", T0, at("S1", 2500)))
        q = r.last("S1")["queue"]
        self.assertEqual([x["unit_uuid"] for x in q], ["A", "B", "C"])
        a, b, c = q
        self.assertEqual(parse_iso(a["eta"]), T0 + 200)
        self.assertEqual(parse_iso(b["service_start"]), T0 + 430)  # a: 200..430
        self.assertEqual(b["wait_seconds"], 430 - 201)
        self.assertEqual(parse_iso(c["service_start"]), parse_iso(b["free_at"]))
        self.assertEqual(c["wait_seconds"], parse_iso(b["free_at"]) - parse_iso(c["eta"]))

    def test_no_wait_when_arrival_after_previous_free(self):
        r = Run().feed(msg("A", T0, at("S1", 1600)), msg("B", T0, at("S1", 3000)))
        b = r.last("S1")["queue"][1]  # A: 160..390, B приезжает в 300 -> ждёт 90 с
        self.assertEqual(b["wait_seconds"], 90)
        r2 = Run().feed(msg("A", T0, at("S1", 1600)), msg("B", T0, at("S1", 4000)))
        self.assertEqual(r2.last("S1")["queue"][1]["wait_seconds"], 0)  # 400 > 390

    def test_to_unload_eta_is_path_via_unload(self):
        r = Run().feed(msg("A", T0, at("S1", 0), 0), msg("A", T0 + 5, at("S1", 70)))
        d = (S_LAT["S1"] - UNLOAD_LAT) / DEG
        e = r.last("S1")["queue"][0]
        self.assertAlmostEqual(parse_iso(e["eta"]), T0 + 5 + ((d + 70) + d) / 10, delta=1.5)

    def test_horizon_30_min(self):
        # eta ровно через 1800 с попадает, позже — нет; «сейчас» — T0
        r = Run({"A": "S1", "B": "S1"}).feed(msg("A", T0, at("S1", 18000)),
                                              msg("B", T0, at("S1", 18010)))
        self.assertEqual([x["unit_uuid"] for x in r.last("S1")["queue"]], ["A"])

    def test_stale_position_excluded_but_occupant_stays(self):
        r = Run().feed(msg("A", T0, at("S1", 5), 0), msg("B", T0, at("S1", 2000)))
        self.assertEqual(len(r.last("S1")["queue"]), 2)
        r.feed(msg("C", T0 + 30, at("S1", 3000)))   # B старше «сейчас» на 30 с — ещё свежая
        self.assertEqual(len(r.last("S1")["queue"]), 3)
        r.feed(msg("C", T0 + 31, at("S1", 2990)))   # 31 с — B выпадает, A (занявшая) остаётся
        self.assertEqual([x["unit_uuid"] for x in r.last("S1")["queue"]], ["A", "C"])
        r.feed(msg("B", T0 + 32, at("S1", 1900)))   # свежая позиция — возвращается
        self.assertIn("B", [x["unit_uuid"] for x in r.last("S1")["queue"]])


class DecisionTests(unittest.TestCase):
    def scenario(self, occupy_ts):
        # A занимает S1 в occupy_ts; B в 1600 м -> в T0+20 в 1400 м от S1; S2 свободна
        r = Run({"A": "S1", "B": "S1", "D": "S2"})
        r.feed(msg("A", occupy_ts, at("S1", 5), 0))
        r.feed(msg("B", T0, at("S1", 1600)))
        self.assertEqual(r.decisions, [])        # дальше 1500 м — расчёта нет
        r.feed(msg("B", T0 + 20, at("S1", 1400)))
        return r

    def test_recommended_when_gain_is_60(self):
        r = self.scenario(T0 - 10)  # free_at = T0+220; приезд B = T0+160; ожидание 60
        d = r.decisions
        self.assertEqual(len(d), 1)
        self.assertEqual((d[0]["result"], d[0]["from_station"], d[0]["to_station"],
                          d[0]["gain_seconds"]), ("recommended", "S1", "S2", 60))
        self.assertEqual(parse_iso(d[0]["at"]), T0 + 20)

    def test_no_gain_below_60(self):
        r = self.scenario(T0 - 11)  # ожидание 59
        self.assertEqual(r.decisions[0]["result"], "rejected")
        self.assertEqual(r.decisions[0]["reason"], "no_gain")

    def test_calculation_once_per_trip(self):
        r = self.scenario(T0 - 11)
        r.feed(msg("B", T0 + 30, at("S1", 1300)), msg("B", T0 + 40, at("S1", 1200)))
        self.assertEqual(len(r.decisions), 1)

    def test_after_recommendation_unit_in_target_queue_only(self):
        r = self.scenario(T0 - 10)
        self.assertEqual([x["unit_uuid"] for x in r.last("S1")["queue"]], ["A"])
        self.assertIn("B", [x["unit_uuid"] for x in r.last("S2")["queue"]])

    def test_tie_prefers_own_station(self):
        r = Run({"A": "S1", "B": "S1"}).feed(msg("B", T0, at("S1", 1400)))
        self.assertEqual(r.decisions[0]["reason"], "no_gain")

    def test_stale_telemetry(self):
        r = Run({"A": "S1", "B": "S1"}).feed(msg("A", T0 + 100, at("S1", 3000)),
                                              msg("B", T0 + 69, at("S1", 1400)))
        self.assertEqual(r.decisions[0]["reason"], "stale_telemetry")
        r2 = Run({"A": "S1", "B": "S1"}).feed(msg("A", T0 + 100, at("S1", 3000)),
                                               msg("B", T0 + 70, at("S1", 1400)))
        self.assertEqual(r2.decisions[0]["reason"], "no_gain")  # ровно 30 с — не старше

    def test_next_recommendation_only_after_visiting_station(self):
        r = self.scenario(T0 - 10)
        # едет к S2 и ближе 1500 м к своей станции снова — расчёта нет
        r.feed(msg("B", T0 + 30, at("S1", 1300)))
        self.assertEqual(len(r.decisions), 1)
        # побывала на станции S2, разгрузилась, едет к S1: новый заезд
        r.feed(msg("B", T0 + 100, at("S2", 3), 0), msg("B", T0 + 120, at("S2", 60)),
               msg("B", T0 + 700, UNLOAD_LAT + 5 * DEG), msg("B", T0 + 720, UNLOAD_LAT + 80 * DEG),
               msg("B", T0 + 1000, at("S1", 1400)))
        self.assertEqual(len(r.decisions), 2)


class StreamTests(unittest.TestCase):
    def test_duplicate_and_out_of_order_ignored(self):
        r = Run().feed(msg("A", T0 + 10, at("S1", 1000)))
        n = len(r.queues)
        r.feed(msg("A", T0 + 10, at("S1", 500)), msg("A", T0 + 5, at("S1", 500)))
        self.assertEqual(len(r.queues), n)

    def test_late_but_newer_ts_is_accepted(self):
        r = Run().feed(msg("A", T0 + 10, at("S1", 1000)), msg("B", T0 + 50, at("S1", 3000)),
                       msg("A", T0 + 20, at("S1", 900)))   # опоздала, но новее предыдущей A
        a = [x for x in r.last("S1")["queue"] if x["unit_uuid"] == "A"][0]
        self.assertEqual(parse_iso(a["eta"]), T0 + 20 + 90)
        self.assertEqual(parse_iso(r.last("S1")["at"]), T0 + 50)  # «сейчас» не откатилось

    def test_identical_queue_not_republished(self):
        r = Run().feed(msg("A", T0, at("S1", 5), 0))
        n = len(r.queues)
        r.feed(msg("A", T0 + 1, at("S1", 5), 0), msg("A", T0 + 2, at("S1", 5), 0))
        self.assertEqual(n, len(r.queues))

    def test_at_is_event_time(self):
        r = Run().feed(msg("A", 1789473570, at("S1", 15), 0))
        self.assertEqual(r.queues[0]["at"], "2026-09-15T11:59:30Z")

    def test_unknown_unit_ignored(self):
        self.assertEqual(Run().feed(msg("ZZ", T0, at("S1", 10))).queues, [])

    def test_bad_lines_skipped(self):
        e = make_engine(site())
        for line in ['{"unit_uuid": "A", "ts": 1', "", "мусор", "[]", "null",
                     '{"unit_uuid": "A", "ts": "x", "lat": 1, "lon": 1, "speed_kmh": 0}',
                     '{"unit_uuid": "A", "ts": 5, "lat": 99, "lon": 1, "speed_kmh": 0}']:
            self.assertEqual(e.handle_raw(line), [])
        good = json.dumps(msg("A", T0, at("S1", 5), 0))
        self.assertEqual(len(e.handle_raw(good)), 1)


class ContractTests(unittest.TestCase):
    def test_run_on_bad_lines_and_tz_example(self):
        ex = os.path.join(ROOT, "..", "..", "generator", "scenarios", "tz-example")
        if not os.path.isdir(ex):
            self.skipTest("нет образца из ТЗ")
        with tempfile.TemporaryDirectory() as d:
            inp = os.path.join(d, "in.jsonl")
            with open(inp, "w", encoding="utf-8") as f:
                f.write('{"unit_uuid": "T-01", "ts": 1789473570, "lat": 49.1736312,\n\n###\n')
                with open(os.path.join(ex, "telemetry.jsonl"), encoding="utf-8") as g:
                    f.write(g.read())
            out = os.path.join(d, "out")
            rc = subprocess.run([sys.executable, os.path.join(ROOT, "run"), "--config",
                                 os.path.join(ex, "site.json"), "--input", inp, "--out", out]).returncode
            self.assertEqual(rc, 0)
            with open(os.path.join(out, "queue.v1.jsonl"), encoding="utf-8") as f:
                last = json.loads(f.read().splitlines()[-1])
            self.assertEqual(last["at"], "2026-09-15T12:00:00Z")
            self.assertEqual(last["queue"][1], {
                "unit_uuid": "T-02", "eta": "2026-09-15T12:02:40Z",
                "service_start": "2026-09-15T12:03:20Z", "free_at": "2026-09-15T12:07:10Z",
                "wait_seconds": 40})
            with open(os.path.join(out, "decision.v1.jsonl"), encoding="utf-8") as f:
                self.assertEqual(f.read(), "")

    def test_no_wall_clock_in_src(self):
        pat = re.compile(r"time\.time\b|datetime\.now|utcnow|time\.monotonic|perf_counter|time\.sleep")
        for dirpath, _d, files in os.walk(os.path.join(ROOT, "src")):
            for fn in files:
                if fn.endswith(".py"):
                    with open(os.path.join(dirpath, fn), encoding="utf-8") as f:
                        self.assertIsNone(pat.search(f.read()), fn)

    def test_engine_does_not_import_kafka(self):
        for fn in ("engine.py", "config.py", "runner.py", "__init__.py"):
            with open(os.path.join(ROOT, "src", "vq", fn), encoding="utf-8") as f:
                self.assertIsNone(re.search(r"^\s*(import|from)\s+\S*kafka", f.read(), re.M | re.I), fn)


class HandoverTests(unittest.TestCase):
    def test_waiting_unit_starts_when_station_is_freed_not_when_it_arrived(self):
        # A занимает S1, B приезжает на 10-й секунде и ждёт; A уезжает на 65-й секунде.
        # До следующего сообщения B станция уже свободна, но начало обслуживания B —
        # не раньше выхода A (а не её приезд на 10-й секунде).
        r = Run().feed(msg("A", T0, at("S1", 10), 0), msg("B", T0 + 10, at("S1", 20), 0),
                       msg("A", T0 + 30, at("S1", 10), 0), msg("B", T0 + 50, at("S1", 20), 0))
        r.feed(msg("A", T0 + 65, at("S1", 200), 30))
        for q in r.queues:  # в публикациях после выхода A старт B не раньше этого выхода
            if q["station_uuid"] == "S1" and parse_iso(q["at"]) >= T0 + 65:
                for e in q["queue"]:
                    if e["unit_uuid"] == "B":
                        self.assertGreaterEqual(parse_iso(e["service_start"]), T0 + 65, q)
        b = [e for e in r.last("S1")["queue"] if e["unit_uuid"] == "B"][0]
        self.assertEqual(parse_iso(b["service_start"]), T0 + 65)


if __name__ == "__main__":
    unittest.main()
