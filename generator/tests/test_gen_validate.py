import json
import shutil
import tempfile
import unittest
from pathlib import Path

from gen_helpers import SCENARIOS, copy_scenario, write
from generator.gen import geo
from generator.gen.builder import Scenario, site_bytes
from generator.gen.validate import _check_times, validate_scenario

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

    def _next_ride(self, *lines):
        """r-next-ride-own (T-12 своей S2 получила совет на S1) с дописанными в конец строками."""
        d = copy_scenario("r-next-ride-own")
        self.addCleanup(shutil.rmtree, d.parent, True)
        p = d / "telemetry.jsonl"
        write(p, p.read_text(encoding="utf-8") + "".join(l + "\n" for l in lines))
        return validate_scenario(d)

    def _cut_after_advice(self, *lines):
        """То же, но вход обрезан на строке совета, дальше — lines(ts совета). Возвращает (код, строка входа)."""
        d = copy_scenario("r-next-ride-own")
        self.addCleanup(shutil.rmtree, d.parent, True)
        rows = (d / "telemetry.jsonl").read_text(encoding="utf-8").split("\n")[:-1]
        k = max(i for i, l in enumerate(rows) if json.loads(l)["unit_uuid"] == "T-12"
                and json.loads(l)["ts"] == T0 + 300)
        write(d / "telemetry.jsonl", "".join(l + "\n" for l in rows[:k + 1] + list(lines)))
        return [(p.code, p.message) for p in validate_scenario(d) if p.code in ("FOREIGN-RADIUS", "THRESHOLD")]

    def test_recommended_station_allowed(self):
        # R-MOVE: после совета на S1 машина S2 стоит в радиусе S1 — не замечание
        self.assertEqual(self._next_ride(), [])
        self.assertEqual(self._cut_after_advice(line("T-12", T0 + 301, geo.STATION_M["S1"] + 20)), [])

    def test_other_foreign_station_still_forbidden_after_advice(self):
        got = self._cut_after_advice(line("T-12", T0 + 301, geo.STATION_M["S3"] + 20))
        self.assertEqual([c for c, _ in got], ["FOREIGN-RADIUS"])
        self.assertIn("S3", got[0][1])

    def test_recommended_station_allowed_only_to_advised_unit(self):
        # совет дан T-12; другой машине S2 радиус S1 по-прежнему закрыт
        got = self._cut_after_advice(line("T-13", T0 + 301, geo.STATION_M["S1"] + 20))
        self.assertEqual([c for c, _ in got], ["FOREIGN-RADIUS"])

    def test_recommended_station_forbidden_again_after_exit(self):
        s1 = geo.STATION_M["S1"]
        got = self._cut_after_advice(line("T-12", T0 + 301, s1 + 20), line("T-12", T0 + 302, s1 - 60, 36),
                                     line("T-12", T0 + 303, s1 - 20))
        self.assertEqual([c for c, _ in got], ["FOREIGN-RADIUS"])
        # и в следующем заезде, после разгрузки
        last = json.loads((SCENARIOS / "r-next-ride-own" / "telemetry.jsonl").read_text(
            encoding="utf-8").split("\n")[-2])["ts"]
        self.assertIn("FOREIGN-RADIUS", {p.code for p in self._next_ride(line("T-12", last + 1, s1 - 20, 36))})

    def test_recommended_station_forbidden_before_advice(self):
        d = copy_scenario("r-next-ride-own")
        self.addCleanup(shutil.rmtree, d.parent, True)
        p = d / "telemetry.jsonl"
        write(p, line("T-12", T0 + 280, geo.STATION_M["S1"] + 20) + "\n" + p.read_text(encoding="utf-8"))
        self.assertIn("FOREIGN-RADIUS", {x.code for x in validate_scenario(d)})

    def test_recommended_station_keeps_50m_margin(self):
        # A-THRESHOLD: у границы 50 м рекомендованной станции — тот же запас 0,25 м, что у своей
        s1 = geo.STATION_M["S1"]
        for off in (49.9, 50.1):
            with self.subTest(off):
                got = self._cut_after_advice(line("T-12", T0 + 301, s1 + off, 36))
                self.assertEqual([c for c, _ in got], ["THRESHOLD"])
                self.assertIn("рекомендованной станции S1", got[0][1])
        self.assertEqual(self._cut_after_advice(line("T-12", T0 + 301, s1 + 49.5, 36)), [])

    def test_broken_scenario_gives_problems_not_exception(self):
        # Ревью PR #50: эталон внутри _check_stream падал на испорченном сценарии вместо списка замечаний
        def unknown_station(d):
            site = json.loads((d / "site.json").read_text(encoding="utf-8"))
            site["units"]["T-01"] = "S9"
            write(d / "site.json", json.dumps(site, indent=2) + "\n")
            exp = json.loads((d / "expected.json").read_text(encoding="utf-8"))
            exp.update(site="custom", site_override_reason="несуществующая станция")
            write(d / "expected.json", json.dumps(exp, ensure_ascii=False, indent=2) + "\n")

        def ts_in_ms(d):
            rows = [json.loads(l) for l in (d / "telemetry.jsonl").read_text(encoding="utf-8").split("\n")[:-1]]
            write(d / "telemetry.jsonl", "".join(json.dumps(dict(r, ts=r["ts"] * 1000)) + "\n" for r in rows))

        for spoil, want in ((unknown_station, {"REFERENCE"}), (ts_in_ms, {"CHECKPOINT", "FUTURE-TS", "REFERENCE"})):
            with self.subTest(spoil.__name__):
                d = copy_scenario("r-gain-exact-60")
                self.addCleanup(shutil.rmtree, d.parent, True)
                spoil(d)
                self.assertEqual({p.code for p in validate_scenario(d)}, want)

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


S1 = geo.STATION_M["S1"]


def decision_scenario(t01_start=0, name="dec"):
    """T-01 занимает S1 с t01_start; T-02 едет к S1 со скоростью 63 км/ч (17,5 м/с) из 1702 м и в 12 с оказывается
    в 1492 м (запас от порога 1500 м больше 7,5 м): первый расчёт рекомендации."""
    s = Scenario(name, title="проверка валидатора", source="тест")
    s.msg("T-01", T0 + t01_start, S1 - 15, 0)
    s.drive("T-02", T0, S1 - 1702, S1 - 1492, 63)
    s.flush()
    return s


def queue_scenario(extra, name="que"):
    s = Scenario(name, title="проверка валидатора", source="тест")
    s.msg("T-01", T0, S1 - 15, 0)
    extra(s)
    s.flush()
    s.check(id="Q-WAIT:%s:x" % name, rules=["Q-WAIT"], kind="queue", station_uuid="S1", after_line=len(s.lines),
            compare={"entry": ["unit_uuid", "eta", "service_start", "free_at", "wait_seconds"]}, why=["расчёт"])
    return s


class ReferenceValidationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def write(self, s):
        d = self.tmp / s.name
        d.mkdir()
        write(d / "site.json", site_bytes().decode("utf-8"))
        write(d / "telemetry.jsonl", s.telemetry_bytes().decode("utf-8"))
        write(d / "expected.json", s.expected_bytes().decode("utf-8"))
        return d

    def decision(self, t01_start=0):
        s = decision_scenario(t01_start)
        s.check(id="R-GAIN:dec:x", rules=["R-GAIN"], kind="decisions", unit_uuid="*", after_line=len(s.lines),
                compare=["result", "to_station", "gain_seconds"], why=["расчёт"])
        return self.write(s)

    def codes(self, d):
        return {p.code for p in validate_scenario(d)}

    def edit(self, d, fn):
        e = d / "expected.json"
        exp = json.loads(e.read_text(encoding="utf-8"))
        fn(exp)
        write(e, json.dumps(exp, ensure_ascii=False, indent=2) + "\n")

    def test_good_decision_scenario(self):
        # T-02 в 12 с в 1492 м: приезд к S1 12 + 149,2 = 161,2 с; S1 занята до 230 с — ожидание 68,8; остальные 0;
        # выигрыш 68,8 отстоит от 60 на 8,8 с (допуск 4,3 с, не меньше 5 с) — запас есть
        d = self.decision()
        self.assertEqual(validate_scenario(d), [])
        exp = json.loads((d / "expected.json").read_text(encoding="utf-8"))
        self.assertEqual(exp["checks"][0]["expect"][0]["gain_seconds"], 68.8)
        self.assertEqual(exp["checks"][0]["tolerance_s"], 4.3)  # 2 + 0,002 × 1148,8 с (T-02 до S4)

    def test_gain_close_to_60(self):
        # T-01 заняла S1 в −7 с: free_at 223, ожидание 223 − 161,2 = 61,8, выигрыш 61,8 — в пределах допуска 4,3 от 60
        self.assertIn("THRESHOLD", self.codes(self.decision(t01_start=-7)))

    def test_tolerance_formula(self):
        d = self.decision()
        self.edit(d, lambda e: e["checks"][0].update(tolerance_s=3.0))
        self.assertIn("TOLERANCE", self.codes(d))

    def test_expected_differs_from_calculation(self):
        d = self.decision()
        self.edit(d, lambda e: e["checks"][0]["expect"][0].update(gain_seconds=100))
        self.assertIn("REFERENCE", self.codes(d))

    def test_publication_compare_rule(self):
        s = queue_scenario(lambda s: s.drive("T-02", T0, S1 - 1702, S1 - 1632, 63))
        d = self.write(s)
        # последнее сообщение (T-02, 7-е) состав и порядок очереди не меняет — at не сравнивается
        self.assertEqual(json.loads((d / "expected.json").read_text(encoding="utf-8"))["checks"][0]["compare"]["publication"], [])
        self.assertEqual(validate_scenario(d), [])
        self.edit(d, lambda e: e["checks"][0]["compare"].update(publication=["at"]))
        self.assertIn("REFERENCE", self.codes(d))

    def test_horizon_margin(self):
        # T-03 в 17 960 м от S1: приезд 1796 с, до горизонта 1800 с — 4 с, меньше допуска 5,6 с
        def near(s):
            s.msg("T-03", T0, S1 - 17960, 36)
        self.assertIn("THRESHOLD", self.codes(self.write(queue_scenario(near, "que"))))

    def test_horizon_margin_ok(self):
        # 17 900 м: приезд 1790 с, запас 10 с больше допуска 5,6 с
        def near(s):
            s.msg("T-03", T0, S1 - 17900, 36)
        self.assertEqual(validate_scenario(self.write(queue_scenario(near, "que"))), [])

    def test_eta_base(self):
        # T-03 прислала сообщение в 0 с, «сейчас» ушло на 10 с: приезд T-03 зависит от старой позиции (A-ETA-BASE)
        def old(s):
            s.msg("T-03", T0, S1 - 1600, 36)
            s.msg("T-01", T0 + 10, S1 - 15, 0)
        self.assertIn("ETA-BASE", self.codes(self.write(queue_scenario(old, "que"))))

    def test_eta_base_unloading_unit(self):
        # A-ETA-BASE для машины «к разгрузке»: T-01 заняла S1 в 0 с, в 10 с вышла (60 м от S1) и больше не писала;
        # в 20 с «сейчас» двигает T-02 (1600 м от S1). Приезд T-01 считается от её позиции в 10 с, а не от «сейчас»
        def unloading(s):
            s.msg("T-01", T0 + 10, S1 + 60, 36)
            s.msg("T-02", T0 + 20, S1 - 1600, 36)
        probs = validate_scenario(self.write(queue_scenario(unloading, "que")))
        self.assertTrue(any(p.code == "ETA-BASE" and "T-01" in p.message for p in probs), probs)

    def test_tie_margin(self):
        # A-WAIT-TIE: ожидание у S3 — 3 с, у выбранной S4 — 0: разница 3 ≤ допуска 4,3, и S3 не «ровно нулевая»
        info = {"gaps": [], "base_issues": [], "tol": 4.3, "decisions": [{
            "unit": "T-02", "line": 3, "tol": 4.3, "gaps": [], "gain": 100.0, "symmetric": False, "best": "S4",
            "waits": [("S1", 100.0, 100.0), ("S2", 50.0, 50.0), ("S3", 3.0, 3.0), ("S4", 0.0, None)]}]}
        probs = []
        _check_times("x", info, lambda code, msg: probs.append(code))
        self.assertEqual(probs, ["TIE"])


if __name__ == "__main__":
    unittest.main()
