"""Слепые места сценариев (повторное ревью): пороги 55/60, 1790/1800, 30/35 с, перенаправление на следующем
сообщении, очередь S4, долгота; точное ожидание у занявшей станцию и допуск выигрыша, не зависящего от формулы."""
import json
import unittest

from gen_helpers import SCENARIOS
from generator.gen import geo
from generator.gen.reference import Model, fill_check, iso, EXACT_GAIN_TOL_S
from generator.gen.validate import validate_scenario

NEW = ["q-horizon-1794", "r-stale-33", "r-stale-31", "r-no-gain-57", "r-move-next-fix", "st-dist-lon",
       "r-eta-recommended", "r-next-ride-own"]


def load(name):
    d = SCENARIOS / name
    site = json.loads((d / "site.json").read_text(encoding="utf-8"))
    lines = (d / "telemetry.jsonl").read_text(encoding="utf-8").split("\n")[:-1]
    return site, lines, json.loads((d / "expected.json").read_text(encoding="utf-8"))


def model(name):
    site, lines, _ = load(name)
    m = Model(site)
    for text in lines:
        m.feed(text)
    return m


def check(name, cid):
    return next(c for c in load(name)[2]["checks"] if c["id"] == cid)


class NewScenarios(unittest.TestCase):
    def test_validator_passes(self):
        for n in NEW:
            with self.subTest(n):
                self.assertEqual(validate_scenario(SCENARIOS / n), [])

    def test_horizon_1794_inside(self):
        # Q-HORIZON: приезд через 1794 с — внутри горизонта 1800 с; зазор 6 с больше допуска 5,59 с
        c = check("q-horizon-1794", "Q-HORIZON:q-horizon-1794:inside-6s")
        self.assertEqual([e["unit_uuid"] for e in c["expect"]["queue"]], ["T-01"])
        self.assertEqual(c["expect"]["queue"][0]["eta"], "2026-09-15T12:29:54Z")
        self.assertLess(c["tolerance_s"], 6)

    def test_stale_33_rejected(self):
        # R-STALE: опоздание 33 с — больше 30 с, отказ stale_telemetry
        d = model("r-stale-33").decisions
        self.assertEqual([x["record"].get("reason") for x in d], ["stale_telemetry"])
        self.assertEqual(d[0]["info"]["now"] - 33, json.loads(load("r-stale-33")[1][-1])["ts"])

    def test_stale_31_rejected(self):
        # R-STALE у самого порога: 31 с — больше 30 с, отказ (ловит «> 31» и «> 35»)
        d = model("r-stale-31").decisions
        self.assertEqual([x["record"].get("reason") for x in d], ["stale_telemetry"])
        self.assertEqual(d[0]["info"]["now"] - 31, json.loads(load("r-stale-31")[1][-1])["ts"])

    def test_no_gain_57_exact(self):
        # R-GAIN: выигрыш 57 с, от формулы не зависит — отказ no_gain, допуск 1 с
        d = model("r-no-gain-57").decisions
        self.assertEqual([x["record"].get("reason") for x in d], ["no_gain"])
        self.assertAlmostEqual(d[0]["info"]["gain"], 57, places=6)
        self.assertTrue(d[0]["info"]["exact_gain"])
        self.assertEqual(check("r-no-gain-57", "R-GAIN:r-no-gain-57:rejected-3s-below")["tolerance_s"],
                         EXACT_GAIN_TOL_S)

    def test_move_survives_next_message(self):
        # R-MOVE: после следующего сообщения T-03 по-прежнему в очереди S2 и не в очереди S1
        s2 = check("r-move-next-fix", "R-MOVE:r-move-next-fix:still-in-recommended")
        s1 = check("r-move-next-fix", "R-MOVE:r-move-next-fix:still-not-in-own")
        self.assertEqual([e["unit_uuid"] for e in s2["expect"]["queue"]], ["T-11", "T-03"])
        self.assertEqual([e["unit_uuid"] for e in s1["expect"]["queue"]], ["T-01"])
        site, lines, _ = load("r-move-next-fix")
        n = s2["after_line"]
        self.assertEqual(json.loads(lines[n - 1])["unit_uuid"], "T-03")  # точка — после следующего сообщения T-03
        self.assertGreater(json.loads(lines[n - 1])["ts"], json.loads(lines[n - 2])["ts"])
        self.assertEqual(len(model("r-move-next-fix").decisions), 1)

    def test_eta_to_recommended_not_own(self):
        # R-MOVE, Q-ETA-TO: сразу после расчёта приезд к S2 — 447 с, к своей S1 было бы 149 с
        c = check("r-eta-recommended", "R-MOVE:r-eta-recommended:eta-to-recommended")
        site, lines, _ = load("r-eta-recommended")
        last = json.loads(lines[c["after_line"] - 1])
        self.assertEqual(last["unit_uuid"], "T-03")  # контрольная точка — строка, вызвавшая расчёт
        self.assertEqual([(e["unit_uuid"], e["eta"]) for e in c["expect"]["queue"]], [("T-03", iso(last["ts"] + 447))])

    def test_eta_scenario_both_readings_of_gain(self):
        # A-GAIN-PATH: расстояния разные, поэтому S2 обязана выигрывать с запасом и с учётом дороги
        info = model("r-eta-recommended").decisions[0]["info"]
        site, lines, _ = load("r-eta-recommended")
        t03 = json.loads(lines[info["line"] - 1])
        wait = {s: w for s, w, _ in info["waits"]}
        start = {s["station_uuid"]: wait[s["station_uuid"]]
                 + geo.distance_m(t03["lat"], t03["lon"], s["lat"], s["lon"]) / 10 for s in site["stations"]}
        self.assertEqual(min(wait, key=wait.get), "S2")
        self.assertEqual(min(start, key=start.get), "S2")
        self.assertAlmostEqual(wait["S1"] - wait["S2"], 501, delta=0.01)
        self.assertAlmostEqual(start["S1"] - start["S2"], 203, delta=0.01)
        self.assertNotIn("gain_seconds", check("r-eta-recommended", "R-CHOOSE:r-eta-recommended:recommended")["compare"])

    def test_next_ride_starts_to_own_station(self):
        # R-MOVE: обслужена на S1 по совету, после разгрузки — в очереди своей S2 и не в очереди S1
        q = {k: [e["unit_uuid"] for e in check("r-next-ride-own", "R-MOVE:r-next-ride-own:" + k)["expect"]["queue"]]
             for k in ("served-at-recommended", "own-queue", "not-in-recommended")}
        self.assertEqual(q, {"served-at-recommended": ["T-12"], "own-queue": ["T-12"], "not-in-recommended": ["T-01"]})
        m = model("r-next-ride-own")
        self.assertEqual([d["record"]["result"] for d in m.decisions], ["recommended"])
        self.assertEqual(m.units["T-12"].phase, "to_station")

    def test_s4_queue_checked(self):
        # P-ON-CHANGE: контрольная точка очереди S4
        ids = {c["station_uuid"] for n in NEW for c in load(n)[2]["checks"] if c["kind"] == "queue"}
        self.assertIn("S4", ids)

    def test_longitude_scenario(self):
        # ST-DIST: T-32 в 2000 м к востоку от S4 — приезд через 200 с; допуск 2 с + 0,5 %
        site, lines, _ = load("st-dist-lon")
        t32 = json.loads(next(l for l in lines if '"T-32"' in l))
        s4 = next(s for s in site["stations"] if s["station_uuid"] == "S4")
        self.assertEqual(t32["lat"], s4["lat"])
        self.assertNotEqual(t32["lon"], s4["lon"])
        self.assertAlmostEqual(geo.distance_m(t32["lat"], t32["lon"], s4["lat"], s4["lon"]), 2000, delta=0.01)
        c = check("st-dist-lon", "ST-DIST:st-dist-lon:east-of-s4")
        self.assertEqual(c["tolerance_s"], 3.0)  # 2 + 0,005 × 200
        self.assertEqual(c["expect"]["queue"][1]["eta"], "2026-09-15T12:03:30Z")
        self.assertEqual(check("st-dist-lon", "R-TRIGGER:st-dist-lon:far-no-decision")["expect"], [])


class ReferenceRules(unittest.TestCase):
    def test_occupant_wait_exact_only(self):
        # Q-OCCUPANT: у занявшей станцию точным сравнивается только wait_seconds = 0 (момент занятия при передаче
        # станции — A-WHO-OCCUPIES); у едущей пометки нет
        q = check("tz-example", "Q-WAIT:tz-example:after-occupant")["expect"]["queue"]
        self.assertEqual(q[0]["exact"], ["wait_seconds"])
        self.assertNotIn("exact", q[1])

    def test_exact_gain_only_when_formula_independent(self):
        # симметричная машина и ожидания по занявшим станции — 1 с; иначе — 2 с + 0,2 %
        self.assertEqual(check("r-gain-exact-60", "R-GAIN:r-gain-exact-60:rec-on-threshold")["tolerance_s"], 1)
        self.assertGreater(check("r-wait-last-before-us", "R-WAIT:r-wait-last-before-us:recommended")["tolerance_s"], 2)
        # r-move-next-fix: машина посередине, но ожидание у S2 всего 1 с (меньше допуска) — выигрыш от формулы зависит
        d = model("r-move-next-fix").decisions[0]["info"]
        self.assertTrue(d["symmetric"])
        self.assertFalse(d["exact_gain"])

    def test_handover_occupant_not_exact_gain(self):
        # Ревью PR #46: S2 заняла машина, ждавшая в радиусе (передача станции по OC-FREE-230). Момент занятия —
        # её следующее сообщение (X-65) или момент освобождения (X-70): A-WHO-OCCUPIES. Выигрыш от прочтения
        # зависит, поэтому допуск 1 с не ставится, хотя машина посередине и обе станции заняты.
        from generator.gen.builder import Scenario
        from generator.gen.defs_rec_pub import T0, MID12, V_FAST, _occupy, _block_far, _at, _mark
        s = Scenario("handover-pair")
        X = T0 + 300
        _occupy(s, "T-01", "S1", X - 2, X)
        _occupy(s, "T-12", "S2", X - 300, X - 71)  # освобождает S2 по времени в X-70
        for ts in range(X - 295, X + 1, 10):  # T-11 ждёт в радиусе, сообщения раз в 10 с: …, X-75, X-65, …
            s.msg("T-11", ts, _at("S2", -20), 0)
        _block_far(s, "S3", ["T-21", "T-22", "T-23", "T-24", "T-25", "T-26", "T-27"], X - 40, X)
        _block_far(s, "S4", ["T-31", "T-32", "T-33", "T-34", "T-35", "T-36", "T-37", "T-38"], X - 40, X)
        s.msg("T-03", X - 1, MID12 + 18, V_FAST)
        s.msg("T-03", X, MID12, V_FAST)
        n = _mark(s)
        m = Model(json.loads((SCENARIOS / "tz-example" / "site.json").read_text(encoding="utf-8")))
        for t in s.lines[:n]:
            m.feed(t)
        self.assertEqual(m.occupant["S2"], ("T-11", X - 65, True))
        self.assertEqual(m.occupant["S1"][2], False)
        d = [x for x in m.decisions if x["record"]["unit_uuid"] == "T-03"][0]
        self.assertEqual(d["record"]["result"], "recommended")
        self.assertEqual(d["record"]["gain_seconds"], 63)
        self.assertTrue(d["info"]["symmetric"])
        self.assertFalse(d["info"]["exact_gain"])
        # без передачи (r-gain-exact-60) — допуск 1 с остаётся
        self.assertTrue(model("r-gain-exact-60").decisions[0]["info"]["exact_gain"])

    def test_off_meridian_tolerance(self):
        self.assertEqual(geo.tolerance_s(200), 2.4)
        self.assertEqual(geo.tolerance_s(200, off_meridian=True), 3.0)
        lat = geo.lat_from_m(0)
        self.assertAlmostEqual(geo.distance_m(lat, geo.LON, lat, geo.lon_from_m(1000, lat)), 1000, delta=0.01)
        # прежние сценарии все на меридиане: допуск не изменился
        site, lines, exp = load("tz-example")
        m = Model(site)
        for t in lines:
            m.feed(t)
        self.assertFalse(m.off_meridian)
        spec = dict(exp["checks"][0])
        self.assertEqual(fill_check(site, lines, spec)[0]["tolerance_s"], 2.32)


if __name__ == "__main__":
    unittest.main()
