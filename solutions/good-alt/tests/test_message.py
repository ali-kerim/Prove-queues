import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))

from vqueue.message import parse_fix  # noqa: E402


class DeepJson(unittest.TestCase):
    def test_deeply_nested_is_skipped(self):
        self.assertIsNone(parse_fix("[" * 100000, {"T-01"}))

    def test_deeply_nested_objects_is_skipped(self):
        self.assertIsNone(parse_fix('{"a":' * 100000, {"T-01"}))

    def test_run_survives(self):
        run = os.path.join(HERE, "..", "run")
        site = os.path.join(HERE, "..", "..", "..", "generator", "scenarios", "tz-example", "site.json")
        with tempfile.TemporaryDirectory() as d:
            inp = os.path.join(d, "in.jsonl")
            with open(inp, "w") as f:
                f.write("[" * 100000 + "\n")
                f.write('{"unit_uuid": "T-01", "ts": 1789473570, "lat": 49.1736312, "lon": 142.6601, "speed_kmh": 0}\n')
            r = subprocess.run(["bash", run, "--config", site, "--input", inp, "--out", d])
            self.assertEqual(r.returncode, 0)
            self.assertEqual(len(open(os.path.join(d, "queue.v1.jsonl")).readlines()), 1)


if __name__ == "__main__":
    unittest.main()
