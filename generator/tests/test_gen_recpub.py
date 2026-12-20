"""Сценарии r-* и p-*: ответы по расчёту, оба прочтения выигрыша, чувствительность к порогу, вид no_repeat."""
import json
import shutil
import unittest

from gen_helpers import SCENARIOS, copy_scenario, write
from generator.gen import geo
from generator.gen.reference import Model, SPEED_MS, fill_check
from generator.gen.validate import validate_scenario

NAMES = ["r-gain-exact-60", "r-no-gain-below-60", "r-tie-nearest", "r-wait-last-before-us", "r-once-per-ride",
         "r-stale-telemetry", "p-on-change", "p-no-repeat"]


def load(name, root=SCENARIOS):
    d = root / name
    site = json.loads((d / "site.json").read_text(encoding="utf-8"))
    lines = (d / "telemetry.jsonl").read_text(encoding="utf-8").split("\n")[:-1]
    expected = json.loads((d / "expected.json").read_text(encoding="utf-8"))
    return site, lines, expected


def decisions(name):
    site, lines, _ = load(name)
    m = Model(site)
    for text in lines:
        m.feed(text)
    return site, lines, m.decisions


class RecPubScenarios(unittest.TestCase):
    def test_validator_passes(self):
        for n in NAMES:
            with self.subTest(n):
                self.assertEqual(validate_scenario(SCENARIOS / n), [])

    def test_rules_covered(self):
        ids = {r for n in NAMES for c in load(n)[2]["checks"] for r in c["rules"]}
        for rule in ("R-TRIGGER", "R-WAIT", "R-CHOOSE", "R-GAIN", "R-MOVE", "R-ONCE", "R-STALE", "R-PUBLISH",
                     "P-ON-CHANGE", "P-NO-REPEAT"):
            self.assertIn(rule, ids)

    def test_expected_answers(self):
        want = {
            "r-gain-exact-60": [("recommended", "S2", 60)],
            "r-no-gain-below-60": [("rejected", None, None)],
            "r-tie-nearest": [("recommended", "S1", 70)],
            "r-wait-last-before-us": [("recommended", "S2", 100)],
            "r-once-per-ride": [("rejected", None, None), ("rejected", None, None)],
            "r-stale-telemetry": [("rejected", None, None)],
            "p-on-change": [],
            "p-no-repeat": [],
        }
        for n, exp in want.items():
            with self.subTest(n):
                got = [(d["record"]["result"], d["record"].get("to_station"), d["record"].get("gain_seconds"))
                       for d in decisions(n)[2]]
                self.assertEqual(got, exp)
        self.assertEqual([d["record"].get("reason") for d in decisions("r-stale-telemetry")[2]], ["stale_telemetry"])
        self.assertEqual([d["record"].get("reason") for d in decisions("r-no-gain-below-60")[2]], ["no_gain"])

    def test_both_readings_of_gain_agree(self):
        """Буквально (по ожиданию) и с учётом пути (начало обслуживания = приезд + ожидание) — один ответ."""
        for n in NAMES:
            site, lines, decs = decisions(n)
            stations = {s["station_uuid"]: s for s in site["stations"]}
            for d in decs:
                info, rec = d["info"], d["record"]
                if rec.get("reason") == "stale_telemetry":
                    continue
                m = Model(site)
                for text in lines[:info["line"]]:
                    m.feed(text)
                u = m.units[info["unit"]]
                arr = {sid: geo.distance_m(u.lat, u.lon, st["lat"], st["lon"]) / SPEED_MS
                       for sid, st in stations.items()}
                wait = {s: w for s, w, _ in info["waits"]}
                own = u.own
                start = {s: arr[s] + wait[s] for s in stations}  # с учётом пути
                best_path = min(stations, key=lambda s: (round(start[s], 6), s != own, arr[s]))
                gain_path = start[own] - start[best_path]
                with self.subTest(n, unit=info["unit"]):
                    if rec["result"] == "recommended":
                        self.assertEqual(best_path, rec["to_station"])
                        self.assertAlmostEqual(gain_path, rec["gain_seconds"], delta=0.01)
                    else:
                        self.assertLess(gain_path, 60 - 0.01 if best_path != own else 60)

    def test_tie_scenario_has_two_exact_zero_waits(self):
        _, _, decs = decisions("r-tie-nearest")
        waits = {s: (w, raw) for s, w, raw in decs[0]["info"]["waits"]}
        self.assertEqual((waits["S1"], waits["S3"]), ((0.0, None), (0.0, None)))
        self.assertGreater(waits["S2"][0], 60)
        self.assertGreater(waits["S4"][0], 60)

    def test_gain_scenario_sits_on_the_threshold(self):
        """Сдвиг занятия S2 на секунду в любую сторону меняет ответ: данные стоят ровно на пороге 60 с."""
        site, lines, _ = load("r-gain-exact-60")
        rows = [json.loads(l) for l in lines]
        first = min(i for i, r in enumerate(rows) if r["unit_uuid"] == "T-11")
        for shift, result in ((1, "rejected"), (-1, "recommended")):  # выигрыш 59 и 61 с
            alt = [dict(r) for r in rows]
            alt[first]["ts"] += shift  # T-11 занимает S2 на shift с позже: S2 освобождается позже, выигрыш меньше
            text = [json.dumps(r) for r in alt]
            m = Model(site)
            for t in text:
                m.feed(t)
            with self.subTest(shift=shift):
                self.assertEqual(m.decisions[-1]["record"]["result"], result)


class NoRepeatKind(unittest.TestCase):
    def setUp(self):
        self.d = copy_scenario("p-no-repeat")
        self.addCleanup(shutil.rmtree, self.d.parent, True)

    def test_check_shape(self):
        c = [c for c in load("p-no-repeat")[2]["checks"] if c["kind"] == "no_repeat"][0]
        self.assertEqual(c["station_uuid"], "*")
        for k in ("expect", "compare", "tolerance_s"):
            self.assertNotIn(k, c)
        self.assertTrue(c["id"].startswith("P-NO-REPEAT:p-no-repeat:"))

    def test_vacuous_check_is_reported(self):
        # по одному сообщению T-01 и T-02: каждое меняет очередь S1, повторить её нечему
        p = self.d / "telemetry.jsonl"
        lines = p.read_text(encoding="utf-8").split("\n")[:-1]
        seen, keep = set(), []
        for l in lines:
            u = json.loads(l)["unit_uuid"]
            if u not in seen and u != "T-21":
                seen.add(u)
                keep.append(l)
        write(p, "".join(l + "\n" for l in keep))
        e = self.d / "expected.json"
        exp = json.loads(e.read_text(encoding="utf-8"))
        for c in exp["checks"]:
            c["after_line"] = len(keep)
        write(e, json.dumps(exp, ensure_ascii=False, indent=2) + "\n")
        self.assertIn("NO-REPEAT-VACUOUS", {pr.code for pr in validate_scenario(self.d)})

    def test_extra_fields_rejected(self):
        e = self.d / "expected.json"
        exp = json.loads(e.read_text(encoding="utf-8"))
        for c in exp["checks"]:
            if c["kind"] == "no_repeat":
                c["tolerance_s"] = 2
        write(e, json.dumps(exp, ensure_ascii=False, indent=2) + "\n")
        self.assertIn("EXPECTED-FORMAT", {pr.code for pr in validate_scenario(self.d)})

    def test_unknown_station(self):
        site, lines, exp = load("p-no-repeat")
        spec = dict([c for c in exp["checks"] if c["kind"] == "no_repeat"][0], station_uuid="S9")
        with self.assertRaises(ValueError):
            fill_check(site, lines, spec)


if __name__ == "__main__":
    unittest.main()
