import json
import unittest

from gen_helpers import ROOT, SCENARIOS  # noqa: F401  (добавляет корень в sys.path)
from generator.gen import geo
from generator.gen.builder import Scenario
from generator.gen.regen import regenerate, render
from generator.gen.definitions import SCENARIOS as DEFS


class GeoTest(unittest.TestCase):
    def test_station_latitudes_match_base_site(self):
        base = json.loads((ROOT / "generator" / "base-site.json").read_text(encoding="utf-8"))
        for s in base["stations"]:
            self.assertEqual(geo.lat_from_m(geo.STATION_M[s["station_uuid"]]), s["lat"])

    def test_single_rounding(self):
        # 1600 м от S1 к югу: округление один раз даёт 49.1593769, а не 49.1593770
        self.assertEqual(geo.lat_from_m(geo.STATION_M["S1"] - 1600), 49.1593769)

    def test_tolerance(self):
        self.assertEqual(geo.tolerance_s(160), 2.32)


class BuilderTest(unittest.TestCase):
    def test_drive_one_message_per_second(self):
        s = Scenario("x")
        s.drive("T-01", 100, 0, 30, 36)  # 10 м/с, 30 м -> 4 сообщения
        s.flush()
        lines = [json.loads(l) for l in s.lines]
        self.assertEqual([m["ts"] for m in lines], [100, 101, 102, 103])
        self.assertEqual(lines[-1]["lat"], geo.lat_from_m(30))

    def test_dup_late_bad(self):
        s = Scenario("x")
        s.msg("T-01", 100, 0)
        s.msg("T-02", 130, 0)
        s.dup(1)
        s.late("T-03", 20, 0)
        s.bad("truncated")
        s.bad("empty")
        self.assertEqual(s.lines[2], s.lines[0])
        self.assertEqual(json.loads(s.lines[3])["ts"], 110)
        self.assertEqual(s.lines[5], "")

    def test_sorted_by_ts_stable(self):
        s = Scenario("x")
        s.msg("T-02", 5, 0)
        s.msg("T-01", 4, 0)
        s.msg("T-03", 5, 0)
        s.flush()
        self.assertEqual([json.loads(l)["unit_uuid"] for l in s.lines], ["T-01", "T-02", "T-03"])


class RegenTest(unittest.TestCase):
    def test_repository_matches_generator(self):
        self.assertEqual(regenerate(check=True), [], "забыта перегенерация: python3 -m generator.gen")

    def test_changed_generator_is_detected(self):
        orig = DEFS["tz-example"]

        def changed():
            s = orig()
            s.msg("T-02", 1789473601, 0, 36)
            return s
        old = dict(DEFS)
        DEFS["tz-example"] = changed
        try:
            self.assertIn("tz-example/telemetry.jsonl", regenerate(check=True))
        finally:
            DEFS.clear()
            DEFS.update(old)

    def test_bytes_are_lf_utf8(self):
        for name, build in DEFS.items():
            for data in render(build()).values():
                self.assertNotIn(b"\r", data)
                data.decode("utf-8")


if __name__ == "__main__":
    unittest.main()
