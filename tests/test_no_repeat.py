"""Проверка P-NO-REPEAT (kind no_repeat) в proof/compare.py: точное сравнение подряд идущих очередей."""
import json
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from proof.compare import check_no_repeat, compare_scenario  # noqa: E402

SPEC = {"id": "P-NO-REPEAT:x:y", "rules": ["P-NO-REPEAT"], "kind": "no_repeat", "station_uuid": "*",
        "after_line": 1, "checkpoint": "2026-09-15T12:05:00Z", "why": []}


def pub(at, queue, station="S1"):
    return {"station_uuid": station, "at": at, "queue": queue}


def entry(unit="T-01", eta=None, start="2026-09-15T12:00:00Z", free="2026-09-15T12:03:50Z", wait=0):
    return {"unit_uuid": unit, "eta": eta, "service_start": start, "free_at": free, "wait_seconds": wait}


class NoRepeat(unittest.TestCase):
    def status(self, pubs, **spec):
        return check_no_repeat(dict(SPEC, **spec), pubs)

    def test_same_queue_twice_fails_even_with_other_at(self):
        st, detail = self.status([pub("2026-09-15T12:00:01Z", [entry()]), pub("2026-09-15T12:00:09Z", [entry()])])
        self.assertEqual(st, "fail")
        self.assertIn("S1", detail)

    def test_changed_time_is_not_a_repeat_even_by_a_second(self):
        # допуска нет: сдвиг на 1 с — уже другая очередь
        st, _ = self.status([pub("2026-09-15T12:00:01Z", [entry()]),
                             pub("2026-09-15T12:00:02Z", [entry(free="2026-09-15T12:03:51Z")])])
        self.assertEqual(st, "pass")

    def test_fractions_of_second_are_not_a_repeat(self):
        st, _ = self.status([pub("2026-09-15T12:00:01Z", [entry(eta="2026-09-15T12:01:00.000Z")]),
                             pub("2026-09-15T12:00:02Z", [entry(eta="2026-09-15T12:01:00.300Z")])])
        self.assertEqual(st, "pass")

    def test_time_forms_are_the_same_moment(self):
        st, _ = self.status([pub("2026-09-15T12:00:01Z", [entry()]),
                             pub("2026-09-15T12:00:02Z", [entry(start="2026-09-15T12:00:00+00:00",
                                                                free="2026-09-15T12:03:50.000Z")])])
        self.assertEqual(st, "fail")

    def test_naive_time_is_utc(self):
        st, _ = self.status([pub("2026-09-15T12:00:01Z", [entry()]),
                             pub("2026-09-15T12:00:02Z", [entry(start="2026-09-15T12:00:00",
                                                                free="2026-09-15T12:03:50")])])
        self.assertEqual(st, "fail")

    def test_wait_seconds_exact(self):
        st, _ = self.status([pub("2026-09-15T12:00:01Z", [entry(wait=40)]),
                             pub("2026-09-15T12:00:02Z", [entry(wait=40.5)])])
        self.assertEqual(st, "pass")
        st, _ = self.status([pub("2026-09-15T12:00:01Z", [entry(wait=40)]),
                             pub("2026-09-15T12:00:02Z", [entry(wait=40.0)])])
        self.assertEqual(st, "fail")

    def test_null_only_equals_null(self):
        st, _ = self.status([pub("2026-09-15T12:00:01Z", [entry(eta=None)]),
                             pub("2026-09-15T12:00:02Z", [entry(eta="2026-09-15T12:00:00Z")])])
        self.assertEqual(st, "pass")

    def test_order_and_composition_matter(self):
        a, b = entry("T-01"), entry("T-02", eta="2026-09-15T12:01:00Z")
        st, _ = self.status([pub("2026-09-15T12:00:01Z", [a, b]), pub("2026-09-15T12:00:02Z", [b, a])])
        self.assertEqual(st, "pass")
        st, _ = self.status([pub("2026-09-15T12:00:01Z", [a, b]), pub("2026-09-15T12:00:02Z", [a])])
        self.assertEqual(st, "pass")

    def test_only_consecutive_pairs_of_one_station(self):
        # A, B, A одной станции: подряд одинаковых нет; другая станция между ними не мешает
        a, b = [entry(wait=0)], [entry(wait=5)]
        pubs = [pub("2026-09-15T12:00:01Z", a), pub("2026-09-15T12:00:02Z", [entry("T-09")], "S2"),
                pub("2026-09-15T12:00:03Z", b), pub("2026-09-15T12:00:04Z", a)]
        self.assertEqual(self.status(pubs)[0], "pass")
        pubs = [pub("2026-09-15T12:00:01Z", a), pub("2026-09-15T12:00:02Z", [entry("T-09")], "S2"),
                pub("2026-09-15T12:00:03Z", a)]
        self.assertEqual(self.status(pubs)[0], "fail")

    def test_publications_after_checkpoint_not_counted(self):
        pubs = [pub("2026-09-15T12:00:01Z", [entry()]), pub("2026-09-15T12:06:00Z", [entry()])]
        self.assertEqual(self.status(pubs)[0], "pass")

    def test_single_station_spec_ignores_others(self):
        pubs = [pub("2026-09-15T12:00:01Z", [entry()], "S2"), pub("2026-09-15T12:00:02Z", [entry()], "S2")]
        self.assertEqual(self.status(pubs, station_uuid="S1")[0], "pass")
        self.assertEqual(self.status(pubs, station_uuid="S2")[0], "fail")

    def test_no_publications_passes(self):
        self.assertEqual(self.status([])[0], "pass")


class ThroughCompareScenario(unittest.TestCase):
    def test_in_scenario(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        with open(os.path.join(tmp, "in.jsonl"), "w") as f:
            f.write(json.dumps({"unit_uuid": "T-01", "ts": 1789473720, "lat": 49.0, "lon": 142.0, "speed_kmh": 0}) + "\n")
        rows = [pub("2026-09-15T12:00:01Z", [entry()]), pub("2026-09-15T12:00:02Z", [entry()])]
        with open(os.path.join(tmp, "queue.v1.jsonl"), "w") as f:
            f.write("".join(json.dumps(r) + "\n" for r in rows))
        exp = {"scenario": "x", "checks": [dict(SPEC, id="P-NO-REPEAT:x:y")]}
        out = compare_scenario(exp, os.path.join(tmp, "in.jsonl"), tmp)
        self.assertEqual(out[0][0], "P-NO-REPEAT:x:y")
        self.assertEqual(out[0][1], "fail")


if __name__ == "__main__":
    unittest.main()
