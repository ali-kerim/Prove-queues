"""Тесты эталонного расчёта на ручных расчётах. Расчёт рядом с каждым тестом.

Обозначения: время — секунды от T0 (12:00:00); позиция — метры к северу от разгрузки;
S1 = 5000, S2 = 7980, S3 = -5000, S4 = -7980 (generator/FORMAT.md). Скорость расчёта — 10 м/с, обслуживание 230 с.
Машины T-01…T-10 закреплены за S1, T-11…T-20 за S2.
"""
import json
import re
import unittest

from gen_helpers import ROOT, SCENARIOS  # noqa: F401  (добавляет корень в sys.path)
from generator.gen import reference
from generator.gen.builder import Scenario
from generator.gen.geo import STATION_M
from generator.gen.reference import fill_check, iso, run

T0 = 1789473600
SITE = json.loads((ROOT / "generator" / "base-site.json").read_text(encoding="utf-8"))
S1, S2, S3, S4 = (STATION_M[k] for k in ("S1", "S2", "S3", "S4"))


def lines_of(*rows):
    """rows: (машина, секунды от T0, позиция, скорость км/ч) — строки входа в заданном порядке."""
    s = Scenario("t")
    return [s._line(unit, T0 + dt, m, v) for unit, dt, m, v in rows]


def model(*rows, site=SITE, n=None):
    return run(site, lines_of(*rows), n)


def q(m, sid):
    """Очередь станции: (машина, eta, service_start, free_at, wait) — время в секундах от T0, округлено до 0,1."""
    r = lambda x: None if x is None else round(x - T0, 1)
    return [(e["unit"], r(e["eta"]), r(e["start"]), r(e["free"]), round(e["wait"], 1)) for e in m.entries(sid)]


class StateTest(unittest.TestCase):
    def test_st_at_speed_below_1(self):
        # ST-AT: T-01 в 40 м от S1 (< 50 м), скорость 0,9 < 1 км/ч — на станции, станция свободна:
        # занимает её в 0 с, держит 230 с (Q-OCCUPANT)
        self.assertEqual(q(model(("T-01", 0, S1 - 40, 0.9)), "S1"), [("T-01", None, 0, 230, 0)])

    def test_st_at_speed_exactly_1_is_not_still(self):
        # ST-AT: скорость 1,0 — не «меньше 1 км/ч»: машина «к станции», приезд 40 / 10 = 4 с
        self.assertEqual(q(model(("T-01", 0, S1 - 40, 1.0)), "S1"), [("T-01", 4.0, 4.0, 234.0, 0)])

    def test_st_at_outside_radius(self):
        # ST-AT: 60 м от станции (> 50 м) при скорости 0 — не на станции, приезд 60 / 10 = 6 с
        self.assertEqual(q(model(("T-01", 0, S1 - 60, 0)), "S1"), [("T-01", 6.0, 6.0, 236.0, 0)])

    def test_st_speed_is_constant_10(self):
        # ST-SPEED, ST-DIST: до S1 1000 м по прямой, скорость в телеметрии 90 км/ч не используется:
        # приезд 1000 / 10 = 100 с (а не 40 с)
        self.assertEqual(q(model(("T-01", 0, S1 - 1000, 90)), "S1")[0][1], 100.0)  # внутри 1500 м: первое
        # сообщение рекомендацию считает, но на очередь S1 это не влияет (одна машина, S1 свободна)

    def test_st_unload_and_st_to(self):
        rows = [("T-01", 0, S1 - 20, 0),  # занимает S1 в 0 с
                ("T-01", 10, S1 + 60, 36),  # 60 м от S1 (> 50 м): вышла из радиуса — «к разгрузке»
                ("T-01", 20, 30, 36),  # в 30 м от разгрузки: в её радиусе, ещё «к разгрузке»
                ("T-01", 21, 60, 36)]  # 60 м от разгрузки: вышла из радиуса — «к станции»
        # ST-UNLOAD: после выхода в 10 с до разгрузки 5060 м, от неё до S1 5000 м: (5060 + 5000) / 10 = 1006 с,
        # приезд 10 + 1006 = 1016 с (Q-ETA-UNLOAD); S1 свободна давно (вышла раньше 230 с — OC-FREE-EXIT),
        # service_start = приезд
        self.assertEqual(q(model(*rows, n=2), "S1"), [("T-01", 1016.0, 1016.0, 1246.0, 0)])
        # в радиусе разгрузки (30 м): (30 + 5000) / 10 = 503 с, приезд 20 + 503 = 523 с
        self.assertEqual(q(model(*rows, n=3), "S1"), [("T-01", 523.0, 523.0, 753.0, 0)])
        # ST-TO: вышла из радиуса разгрузки (60 м): до S1 5000 − 60 = 4940 м, 494 с, приезд 21 + 494 = 515 с
        self.assertEqual(q(model(*rows), "S1"), [("T-01", 515.0, 515.0, 745.0, 0)])


class OccupancyTest(unittest.TestCase):
    def test_oc_occupy_at_first_message_on_station(self):
        # OC-OCCUPY: в 0 с машина едет в 200 м от S1 (не «на станции»); в 20 с стоит в 20 м — занимает станцию
        # в 20 с (а не в 0 с): service_start 20, free_at 20 + 230 = 250
        m = model(("T-01", 0, S1 - 200, 36), ("T-01", 20, S1 - 20, 0))
        self.assertEqual(q(m, "S1"), [("T-01", None, 20, 250, 0)])

    def test_oc_wait(self):
        # OC-WAIT: T-01 заняла S1 в 0 с (до 230). T-02 в 50 с стоит в 30 м — станция занята, ждёт.
        # Приезд T-02 — момент входа, 50 с; service_start = 230, free_at = 460, ожидание 230 − 50 = 180
        m = model(("T-01", 0, S1 - 20, 0), ("T-02", 50, S1 - 30, 0))
        self.assertEqual(q(m, "S1"), [("T-01", None, 0, 230, 0), ("T-02", 50.0, 230.0, 460.0, 180.0)])

    def test_oc_free_230(self):
        # OC-FREE-230: T-01 заняла S1 в 0 с и замолчала (Q-STALE-OCC: из очереди не выпадает). T-02 ждёт с 50 с.
        waits = [("T-02", t, S1 - 30, 0) for t in (50, 80, 110, 140, 170, 200, 229)]
        m = model(("T-01", 0, S1 - 20, 0), *waits)
        # в 229 с станция ещё занята (освободится в 230 с): T-02 ждёт
        self.assertEqual(m.occupant["S1"], ("T-01", T0, False))  # заняла свободную станцию сама, не передача
        self.assertEqual(q(m, "S1")[1][2], 230.0)
        # в 231 с станция свободна по времени: T-02 занимает её в 231 с (OC-OCCUPY), free_at = 461
        m = model(("T-01", 0, S1 - 20, 0), *waits, ("T-02", 231, S1 - 30, 0))
        self.assertEqual(m.occupant["S1"], ("T-02", T0 + 231, True))  # ждала в радиусе: передача станции
        self.assertEqual(q(m, "S1"), [("T-02", None, 231, 461, 0)])

    def test_oc_free_230_no_waiter(self):
        # OC-FREE-230: T-01 заняла S1 в 0 с и замолчала; «сейчас» уходит на 231 с (T-11). Станция свободна с 230 с:
        # в очереди S1 никого (в 229 с T-01 ещё в очереди)
        until_229 = [("T-11", t, S2 - 1600, 36) for t in [*range(10, 221, 10), 229]]
        self.assertEqual(q(model(("T-01", 0, S1 - 20, 0), *until_229), "S1"), [("T-01", None, 0, 230, 0)])
        self.assertEqual(q(model(("T-01", 0, S1 - 20, 0), *until_229, ("T-11", 231, S2 - 1600, 36)), "S1"), [])

    def test_oc_free_exit(self):
        # OC-FREE-EXIT: T-01 заняла S1 в 0 с, в 100 с вышла из радиуса (60 м) — станция свободна с 100 с,
        # хотя 230 с не прошли. T-02 ждала с 50 с и в 101 с занимает станцию
        rows = [("T-01", 0, S1 - 20, 0), ("T-02", 50, S1 - 30, 0), ("T-02", 80, S1 - 30, 0),
                ("T-01", 100, S1 + 60, 36), ("T-02", 101, S1 - 30, 0)]
        self.assertIsNone(model(*rows, n=4).occupant["S1"])
        m = model(*rows)
        self.assertEqual(m.occupant["S1"], ("T-02", T0 + 101, True))  # передача после выезда
        # T-01 «к разгрузке»: приезд 100 + (5060 + 5000) / 10 = 1106 с, станция свободна с 331 с -> start = 1106
        self.assertEqual(q(m, "S1"), [("T-02", None, 101, 331, 0), ("T-01", 1106.0, 1106.0, 1336.0, 0)])


class QueueTest(unittest.TestCase):
    def test_q_order_start_free_wait(self):
        # Q-ETA-TO: T-03 в 1550 м (155 с), T-01 в 1600 м (160 с), T-02 в 1700 м (170 с); все сообщения в 0 с.
        # Q-ORDER: T-03, T-01, T-02 (по приезду, не по номеру). Q-START/Q-FREE/Q-WAIT:
        #   T-03: start 155, free 385, wait 0
        #   T-01: start max(160, 385) = 385, free 615, wait 385 − 160 = 225
        #   T-02: start max(170, 615) = 615, free 845, wait 615 − 170 = 445
        m = model(("T-01", 0, S1 - 1600, 36), ("T-02", 0, S1 - 1700, 36), ("T-03", 0, S1 - 1550, 36))
        self.assertEqual(q(m, "S1"), [("T-03", 155.0, 155.0, 385.0, 0), ("T-01", 160.0, 385.0, 615.0, 225.0),
                                      ("T-02", 170.0, 615.0, 845.0, 445.0)])

    def test_q_occupant_first(self):
        # Q-OCCUPANT: занявшая станцию — первая (eta = null,
        # wait 0). T-01 на станции с 0 с; T-02 в 1550 м, приезд 155 с, станция занята до 230 с:
        # start 230, free 460, wait 230 − 155 = 75
        m = model(("T-01", 0, S1 - 20, 0), ("T-02", 0, S1 - 1550, 36))
        self.assertEqual(q(m, "S1"), [("T-01", None, 0, 230, 0), ("T-02", 155.0, 230.0, 460.0, 75.0)])

    def test_q_stale_boundary(self):
        # Q-STALE: T-01 прислала сообщение в 0 с (1600 м от S1, приезд 160 с). «Сейчас» двигает T-11
        # (машина S2, 1600 м от S2, дальше 1500 м — рекомендации нет).
        far = [("T-11", t, S2 - 1600, 36) for t in (10, 20, 30)]
        # в 30 с T-01 старше «сейчас» ровно на 30 с — ещё свежая (ТЗ: «больше чем на 30 с»)
        self.assertEqual([e[0] for e in q(model(("T-01", 0, S1 - 1600, 36), *far), "S1")], ["T-01"])
        # в 31 с — старше на 31 с: исключена из очереди S1
        self.assertEqual(q(model(("T-01", 0, S1 - 1600, 36), *far, ("T-11", 31, S2 - 1600, 36)), "S1"), [])

    def test_q_stale_occupant(self):
        # Q-STALE-OCC: T-01 заняла S1 в 0 с; в 100 с «сейчас» ушло на 100 с вперёд, а она молчит —
        # но станция занята до 230 с: остаётся в очереди
        far = [("T-11", t, S2 - 1600, 36) for t in range(10, 101, 10)]
        self.assertEqual(q(model(("T-01", 0, S1 - 20, 0), *far), "S1"), [("T-01", None, 0, 230, 0)])

    def test_q_horizon(self):
        # Q-HORIZON: 18 500 м от S1 — приезд через 1850 с > 1800 с: в очередь не попадает;
        # 17 900 м — 1790 с: попадает
        self.assertEqual(q(model(("T-01", 0, S1 - 18500, 36)), "S1"), [])
        self.assertEqual(q(model(("T-01", 0, S1 - 17900, 36)), "S1"), [("T-01", 1790.0, 1790.0, 2020.0, 0)])

    def test_q_members_unit_of_other_station_not_in_queue(self):
        # Q-MEMBERS: в очередь S1 попадают только её машины (и рекомендованные ей); T-11 (машина S2) в S1 не попадает
        m = model(("T-01", 0, S1 - 1600, 36), ("T-11", 0, S2 - 1600, 36))
        self.assertEqual([e[0] for e in q(m, "S1")], ["T-01"])
        self.assertEqual([e[0] for e in q(m, "S2")], ["T-11"])


class TimeAndDuplicatesTest(unittest.TestCase):
    def test_nan_and_infinity_are_bad_lines(self):
        # NaN и Infinity python разбирает как числа, но сообщением telemetry.v1 это не считается (как в валидаторе)
        m = reference.Model(SITE)
        self.assertFalse(m.feed('{"unit_uuid": "T-01", "ts": 5, "lat": NaN, "lon": 142.6601, "speed_kmh": 0}'))
        self.assertFalse(m.feed('{"unit_uuid": "T-02", "ts": 5, "lat": 49.1, "lon": 142.6601, "speed_kmh": Infinity}'))
        self.assertIsNone(m.now)

    def test_t_now_and_dd_ignore(self):
        # T-NOW, DD-IGNORE: пример из каталога. «Сейчас» после каждой строки (секунды от T0):
        #  1 T-01 ts 0 -> 0;  2 T-02 ts 5 -> 5;  3 T-01 ts 0 (дубль) -> 5;
        #  4 T-03 ts −10 (первое от T-03, учтено, но «сейчас» не уменьшает) -> 5;  5 битая строка -> 5;  6 T-01 ts 10 -> 10
        far = lambda u, t: json.dumps({"unit_uuid": u, "ts": T0 + t, "lat": 49.1, "lon": 142.6601, "speed_kmh": 36})
        m = reference.Model(SITE)
        accepted = [m.feed(x) for x in (far("T-01", 0), far("T-02", 5), far("T-01", 0), far("T-03", -10),
                                        "@@@###", far("T-01", 10))]
        self.assertEqual(accepted, [True, True, False, True, False, True])
        self.assertEqual([x - T0 for x in m.now_after], [0, 5, 5, 5, 5, 10])

    def test_dd_ignore_same_ts_other_coordinates(self):
        # DD-IGNORE: сообщение с тем же ts, но другими координатами игнорируется целиком (позиция не меняется,
        # расчёт рекомендации не запускается): T-02 в 0 с в 1600 м, потом в 0 с «в 1490 м» и в −5 с «в 1490 м»
        m = model(("T-02", 0, S1 - 1600, 36), ("T-02", 0, S1 - 1490, 36), ("T-02", -5, S1 - 1490, 36))
        self.assertEqual(m.decisions, [])
        self.assertEqual(q(m, "S1"), [("T-02", 160.0, 160.0, 390.0, 0)])

    def test_dd_late_newer(self):
        # DD-LATE-NEWER: T-01 прислала ts 5, затем T-11 — ts 40; опоздавшее сообщение T-01 с ts 20 (> 5) учитывается:
        # позиция обновляется (приезд 20 + 1550 / 10 = 175 с), а «сейчас» остаётся 40 с
        lines = lines_of(("T-01", 5, S1 - 1600, 36), ("T-11", 40, S2 - 1600, 36))
        lines.append(lines_of(("T-01", 20, S1 - 1550, 36))[0])
        m = run(SITE, lines)
        self.assertEqual(m.now - T0, 40)
        self.assertEqual(q(m, "S1"), [("T-01", 175.0, 175.0, 405.0, 0)])


def rec_rows(extra=(), t01_start=0):
    """T-01 занимает S1 и держит до t01_start + 230; T-02 (S1) в 0 с в 1600 м, в 11 с — в 1490 м от S1."""
    return [("T-01", t01_start, S1 - 20, 0), ("T-02", 0, S1 - 1600, 36), *extra, ("T-02", 11, S1 - 1490, 36)]


class RecommendationTest(unittest.TestCase):
    def recs(self, m):
        return [d["record"] for d in m.decisions]

    def test_r_trigger_and_wait_gain_choose(self):
        # R-TRIGGER: в 0 с T-02 в 1600 м от S1 (дальше 1500 м) — расчёта нет; в 11 с она в 1490 м — первый расчёт.
        self.assertEqual(model(*rec_rows()[:2], n=None).decisions, [])
        m = model(*rec_rows())
        # R-WAIT: приезд T-02 к S1 = 11 + 1490 / 10 = 160 с; S1 занята T-01 до 230 с: ожидание 230 − 160 = 70 с.
        #   S2, S3, S4 свободны: ожидание 0. T-02 в 3510 м к северу от разгрузки.
        # R-CHOOSE: наименьшее ожидание 0 у S2, S3, S4 — равенство, своей среди них нет; ближайшая к машине:
        #   до S2 7980 − 3510 = 4470 м, до S3 3510 + 5000 = 8510 м, до S4 11 490 м — S2
        # R-GAIN: 70 − 0 = 70 ≥ 60 — рекомендация. T-AT: at = «сейчас» = 11 с
        self.assertEqual(self.recs(m), [{"unit_uuid": "T-02", "at": iso(T0 + 11), "result": "recommended",
                                         "from_station": "S1", "to_station": "S2", "gain_seconds": 70}])

    def test_r_wait_only_earlier_arrivals(self):
        # R-WAIT: очередь S2 (без T-02): T-11 занимает S2 с 0 до 230; T-12 (приезд 11 + 160 = 171) —
        # start 230, free 460; T-13 (приезд 11 + 170 = 181) — start 460, free 690; T-14 (приезд 11 + 499 = 510) —
        # start 690, free 920. T-02 приедет к S2 в 11 + 4470 / 10 = 458 с: раньше неё приезжают T-11, T-12, T-13
        # (T-14 приедет позже, 510 > 458, и в счёт не идёт): станция свободна с 690 с, ожидание 690 − 458 = 232 с
        extra = [("T-11", 0, S2 - 20, 0), ("T-12", 11, S2 - 1600, 36), ("T-13", 11, S2 - 1700, 36),
                 ("T-14", 11, S2 - 4990, 36)]
        m = model(*rec_rows(extra))
        waits = {s: round(w, 1) for s, w, _ in m.decisions[0]["info"]["waits"]}
        self.assertEqual(waits, {"S1": 70.0, "S2": 232.0, "S3": 0.0, "S4": 0.0})
        # R-CHOOSE: S2 хуже; из S3 и S4 ближе S3 (8510 м против 11 490 м); выигрыш 70
        self.assertEqual(self.recs(m)[0]["to_station"], "S3")
        self.assertEqual(self.recs(m)[0]["gain_seconds"], 70)

    def test_r_choose_own_wins_tie(self):
        # R-CHOOSE: все станции свободны, ожидание везде 0 — равенство, выбирается своя; выигрыш 0 < 60: no_gain
        m = model(("T-02", 0, S1 - 1600, 36), ("T-02", 11, S1 - 1490, 36))
        self.assertEqual(self.recs(m), [{"unit_uuid": "T-02", "at": iso(T0 + 11), "result": "rejected",
                                         "reason": "no_gain"}])

    def test_r_choose_own_before_nearest(self):
        # R-CHOOSE: T-02 в 1495 м к северу от S1 (1495 м до S1, 1485 м до S2 — S2 ближе к машине); все станции
        # свободны, ожидание везде 0 — равенство, своя станция выигрывает у ближайшей
        m = model(("T-02", 0, S1 + 1700, 36), ("T-02", 1, S1 + 1495, 36))
        self.assertEqual(m.decisions[0]["info"]["best"], "S1")
        self.assertEqual(self.recs(m)[0]["reason"], "no_gain")

    def test_r_gain_below_60(self):
        # R-GAIN: T-02 в 25 с в 1490 м, приезд 25 + 149 = 174 с; S1 занята до 230 с: ожидание 56 с, у остальных 0;
        # выигрыш 56 < 60 — отказ no_gain
        m = model(("T-01", 0, S1 - 20, 0), ("T-02", 14, S1 - 1600, 36), ("T-02", 25, S1 - 1490, 36))
        self.assertEqual(self.recs(m), [{"unit_uuid": "T-02", "at": iso(T0 + 25), "result": "rejected",
                                         "reason": "no_gain"}])
        self.assertAlmostEqual(m.decisions[0]["info"]["gain"], 56, places=1)

    def test_r_gain_exactly_60_symmetric(self):
        # R-GAIN / A-THRESHOLD: площадка из двух станций; T-02 строго посередине между S1 и S2 (1490 м до каждой).
        site = {"stations": [s for s in SITE["stations"] if s["station_uuid"] in ("S1", "S2")],
                "unload": SITE["unload"], "units": {"T-01": "S1", "T-02": "S1", "T-11": "S2"}}
        mid = (S1 + S2) // 2
        self.assertEqual(mid, 6490)
        m = model(("T-11", 110, S2 - 20, 0), ("T-01", 170, S1 - 20, 0), ("T-02", 171, mid + 110, 36),
                  ("T-02", 172, mid, 36), site=site)
        # T-02: в 171 с в 1600 м от S1 (расчёта нет), в 172 с — посередине. Приезд к любой из станций 172 + 149 = 321 с.
        # S1 занята до 170 + 230 = 400: ожидание 79; S2 занята до 110 + 230 = 340: ожидание 19; выигрыш 60 —
        # разность free_at, от приезда не зависит
        d = m.decisions[0]["record"]
        self.assertEqual((d["result"], d["to_station"], d["gain_seconds"]), ("recommended", "S2", 60))

    def test_r_stale(self):
        # R-STALE: T-02 в 60 с в 1600 м; «сейчас» уходит на 100 с (T-11); затем приходит опоздавшее сообщение
        # T-02 с ts 62 — в 1490 м. Оно старше «сейчас» на 38 с > 30: отказ stale_telemetry, at = 100 с
        lines = lines_of(("T-02", 60, S1 - 1600, 36), ("T-11", 100, S2 - 1600, 36))
        lines.append(lines_of(("T-02", 62, S1 - 1490, 36))[0])
        m = run(SITE, lines)
        self.assertEqual(self.recs(m), [{"unit_uuid": "T-02", "at": iso(T0 + 100), "result": "rejected",
                                         "reason": "stale_telemetry"}])

    def test_r_move_once_publish(self):
        m = model(*rec_rows())
        # R-MOVE: T-02 до конца обслуживания в очереди S2 и не в очереди S1.
        # Приезд к S2: 11 + 447 = 458 с, S2 свободна — start 458, free 688
        self.assertEqual(q(m, "S2"), [("T-02", 458.0, 458.0, 688.0, 0)])
        self.assertEqual([e[0] for e in q(m, "S1")], ["T-01"])
        # R-ONCE: ещё ближе к своей станции (1000 м) — новой рекомендации нет, пока не побывала на станции
        m = model(*rec_rows(), ("T-02", 12, S1 - 1000, 36))
        self.assertEqual(len(m.decisions), 1)
        # T-02 встаёт у S2 (12 с), занимает её; уходит (20 с, 60 м от S2): снова «к разгрузке» своей станции S1:
        # приезд 20 + (8040 + 5000) / 10 = 1324 с, в очереди S1 после T-01 (free 230): start 1324, free 1554
        rows = [*rec_rows(), ("T-02", 12, S2 - 20, 0), ("T-02", 20, S2 + 60, 36)]
        m = model(*rows)
        self.assertEqual(m.occupant["S2"], None)
        self.assertEqual(q(m, "S1")[1], ("T-02", 1324.0, 1324.0, 1554.0, 0))
        self.assertEqual(q(m, "S2"), [])
        # разгрузка (30, 31 с) и снова «к станции»; в 32 с — 1600 м, в 33 с — 1490 м: второй расчёт (R-ONCE разрешён
        # после занятия станции). Приезд 33 + 149 = 182 с, S1 занята до 230: ожидание 48; у остальных 0;
        # выигрыш 48 < 60 — no_gain. R-PUBLISH: всего две публикации — по одной на расчёт
        rows += [("T-02", 30, 10, 36), ("T-02", 31, 60, 36), ("T-02", 32, S1 - 1600, 36), ("T-02", 33, S1 - 1490, 36)]
        m = model(*rows)
        self.assertEqual([r["result"] for r in self.recs(m)], ["recommended", "rejected"])
        self.assertEqual(self.recs(m)[1], {"unit_uuid": "T-02", "at": iso(T0 + 33), "result": "rejected",
                                           "reason": "no_gain"})


class FillCheckTest(unittest.TestCase):
    TZ = (SCENARIOS / "tz-example" / "telemetry.jsonl").read_text(encoding="utf-8").split("\n")[:-1]

    def queue_check(self, lines, n, station="S1"):
        spec = {"id": "Q-WAIT:t:x", "rules": ["Q-WAIT"], "kind": "queue", "station_uuid": station, "after_line": n,
                "compare": {"entry": reference.ENTRY_FIELDS}, "why": ["w"]}
        return fill_check(SITE, lines, spec)[0]

    def test_tz_example_tolerance(self):
        # допуск: 2 + 0,002 × 160 = 2,32 (T-02: 1600 м / 10 м/с)
        c = self.queue_check(self.TZ, 3)
        self.assertEqual(c["tolerance_s"], 2.32)
        self.assertEqual(c["compare"]["publication"], ["at"])

    def test_decision_tolerance(self):
        # допуск рекомендации: наибольшее время в пути — T-02 до S4: 11 490 м / 10 = 1149 с -> 2 + 0,002 × 1149 = 4,298 ≈ 4,3
        lines = lines_of(*rec_rows())
        spec = {"id": "R-GAIN:t:x", "rules": ["R-GAIN"], "kind": "decisions", "unit_uuid": "*",
                "after_line": len(lines), "compare": ["result", "to_station", "gain_seconds"], "why": ["w"]}
        c = fill_check(SITE, lines, spec)[0]
        self.assertEqual(c["tolerance_s"], 4.3)
        self.assertEqual(c["expect"][0]["gain_seconds"], 70)

    def test_p_on_change_unchanged_composition(self):
        # P-ON-CHANGE: строка 4 — ещё одно сообщение T-01 (ts + 1) с той же позицией: состав и порядок очереди S1
        # те же (T-01, T-02) -> последняя публикация могла остаться прежней, at не сравниваем
        t01 = json.loads(self.TZ[0])
        t01["ts"] = T0 + 1
        lines = self.TZ + [json.dumps(t01)]
        c = self.queue_check(lines, 4)
        self.assertEqual(c["compare"]["publication"], [])
        self.assertEqual(c["expect"]["at"], iso(T0 + 1))

    def test_p_on_change_new_member_and_order(self):
        # строка 4 — T-03 в 1550 м от S1 (приезд 1 + 155 = 156 < 160 у T-02): состав и порядок меняются
        # (T-01, T-03, T-02) -> at сравниваем
        extra = lines_of(("T-03", 1, S1 - 1550, 36))
        c = self.queue_check(self.TZ + extra, 4)
        self.assertEqual(c["compare"]["publication"], ["at"])
        self.assertEqual([e["unit_uuid"] for e in c["expect"]["queue"]], ["T-01", "T-03", "T-02"])

    def test_p_on_change_member_leaves_by_staleness(self):
        # строка 4 — сообщение T-11 в 31 с: T-02 (ts 0) старше «сейчас» на 31 с — выпадает из очереди S1:
        # состав меняется сообщением другой станции, at сравниваем; в очереди остаётся занявшая T-01
        c = self.queue_check(self.TZ + lines_of(("T-11", 31, S2 - 1600, 36)), 4)
        self.assertEqual(c["compare"]["publication"], ["at"])
        self.assertEqual([e["unit_uuid"] for e in c["expect"]["queue"]], ["T-01"])

    def test_waiter_starts_not_before_release_by_exit(self):
        # Q-START: T-01 занимает S1 в 0 с, T-02 ждёт в радиусе с 10 с (сообщения в 10 и 60 с: не устарела). В 65 с T-01 в 55 м — станция свободна,
        # но T-02 её ещё не заняла (сообщения нет): старт T-02 = 65 с (освобождение), а не 10 с (приезд);
        # free_at = 65 + 230 = 295 с. Раньше расчёт забывал о прежнем владельце и давал старт 10 с.
        m = model(("T-01", 0, S1 + 15, 0), ("T-02", 10, S1 + 10, 0), ("T-02", 60, S1 + 10, 0),
                  ("T-01", 65, S1 + 55, 36))
        self.assertEqual(q(m, "S1")[0], ("T-02", 10.0, 65.0, 295.0, 55.0))

    def test_waiter_fields_skipped(self):
        # A-WAITER-ETA: у ждущей в радиусе машины eta и wait_seconds не сравниваются
        lines = lines_of(("T-01", 0, S1 - 20, 0), ("T-02", 50, S1 - 30, 0))
        c = self.queue_check(lines, 2)
        self.assertEqual(c["expect"]["queue"][1]["skip"], ["eta", "wait_seconds"])
        self.assertNotIn("skip", c["expect"]["queue"][0])

    def test_deterministic_and_no_clock(self):
        self.assertEqual(self.queue_check(self.TZ, 3), self.queue_check(self.TZ, 3))
        src = (ROOT / "generator" / "gen" / "reference.py").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"\b(import (time|random)|from (time|random)|\.now\(|utcnow|today\(|time\.time)", src))

    def test_empty_queue_is_refused(self):
        # A-EMPTY-QUEUE: пустую ожидаемую очередь не строим
        with self.assertRaises(ValueError):
            self.queue_check(lines_of(("T-01", 0, S1 - 18500, 36)), 1)


if __name__ == "__main__":
    unittest.main()
