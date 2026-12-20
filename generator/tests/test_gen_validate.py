import json
import shutil
import unittest

from gen_helpers import SCENARIOS, copy_scenario, write
from generator.gen import geo
from generator.gen.validate import validate_scenario

T0 = 1789473600


def line(unit, ts, m, speed=0):
    return json.dumps({"unit_uuid": unit, "ts": ts, "lat": geo.lat_from_m(m), "lon": geo.LON, "speed_kmh": speed})


class ValidateTest(unittest.TestCase):
    def setUp(self):
        self.d = copy_scenario()
        self.addCleanup(shutil.rmtree, self.d.parent, True)

    def codes(self):
        return {p.code for p in validate_scenario(self.d)}

    def append(self, *lines):
        p = self.d / "telemetry.jsonl"
        write(p, p.read_text(encoding="utf-8") + "".join(l + "\n" for l in lines))

    def test_all_repo_scenarios_pass(self):
        for d in sorted(p for p in SCENARIOS.iterdir() if p.is_dir()):
            self.assertEqual(validate_scenario(d), [], d.name)

    def test_foreign_station_radius(self):
        self.append(line("T-02", T0 + 1, geo.STATION_M["S2"] - 20, 36))
        self.assertIn("FOREIGN-RADIUS", self.codes())

    def test_threshold_1495(self):
        self.append(line("T-03", T0 + 1, geo.STATION_M["S1"] - 1495, 36))
        probs = validate_scenario(self.d)
        self.assertTrue(any(p.code == "THRESHOLD" and "1500" in p.message for p in probs), probs)

    def test_checkpoint_guarantee(self):
        self.append(line("T-03", T0, geo.STATION_M["S1"] - 3000, 36))  # ts == checkpoint
        self.assertIn("CHECKPOINT", self.codes())

    def test_site_extra_field(self):
        p = self.d / "site.json"
        site = json.loads(p.read_text(encoding="utf-8"))
        site["extra"] = 1
        write(p, json.dumps(site, indent=2) + "\n")
        self.assertIn("SITE-DIFF", self.codes())

    def test_site_override_allowed_with_reason(self):
        p = self.d / "site.json"
        site = json.loads(p.read_text(encoding="utf-8"))
        site["units"]["T-99"] = "S1"
        write(p, json.dumps(site, indent=2) + "\n")
        e = self.d / "expected.json"
        exp = json.loads(e.read_text(encoding="utf-8"))
        exp["site"] = "custom"
        exp["site_override_reason"] = "нужна лишняя машина"
        write(e, json.dumps(exp, ensure_ascii=False, indent=2) + "\n")
        self.assertEqual(validate_scenario(self.d), [])

    def test_now_jump_40s(self):
        self.append(line("T-01", T0 + 40, geo.STATION_M["S1"] - 15, 0))
        self.assertIn("FUTURE-TS", self.codes())

    def test_unknown_unit(self):
        self.append(line("X-99", T0 + 1, geo.STATION_M["S1"] - 3000, 36))
        self.assertIn("UNKNOWN-UNIT", self.codes())

    def test_first_message_1400(self):
        self.append(line("T-03", T0 + 1, geo.STATION_M["S1"] - 1400, 36))
        self.assertIn("FIRST-INSIDE", self.codes())

    def test_first_message_on_station_is_fine(self):
        self.append(line("T-03", T0 + 1, geo.STATION_M["S1"] - 15, 0))
        self.assertEqual(self.codes(), set())

    def test_late_over_60(self):
        self.append(line("T-02", T0 - 61, geo.STATION_M["S1"] - 1700, 36))
        self.assertIn("LATE", self.codes())

    def test_json_but_not_message_is_not_bad_line(self):
        self.append("[1, 2]")
        self.assertIn("LINE-KIND", self.codes())

    def test_allowed_bad_lines(self):
        self.append("@@@###", "", '{"unit_uuid": "T-01", "ts": 17')
        self.assertEqual(self.codes(), set())

    def test_expected_format(self):
        e = self.d / "expected.json"
        exp = json.loads(e.read_text(encoding="utf-8"))
        exp["format"] = 2
        del exp["checks"][0]["kind"]
        write(e, json.dumps(exp, ensure_ascii=False) + "\n")
        self.assertIn("EXPECTED-FORMAT", self.codes())


if __name__ == "__main__":
    unittest.main()
