"""Транзакция консьюмера и рестарт: без брокера, на подставных продюсере и консьюмере."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from vqueue.engine import Engine  # noqa: E402
from vqueue.service import STATE_TOPIC, process_batch  # noqa: E402
from vqueue.site import Site  # noqa: E402

SITE = Site({"S1": (55.0, 37.0), "S2": (55.2, 37.2)}, (55.1, 37.1), {"T1": "S1", "T2": "S2"})


def fix(unit, ts, lat, lon=37.0, speed=30):
    return json.dumps({"unit_uuid": unit, "ts": ts, "lat": lat, "lon": lon, "speed_kmh": speed})


def stream(n=450):
    """Две машины: подъезжают к своим станциям, стоят, уезжают, возвращаются."""
    out = []
    for i in range(n):
        ts = 1000 + 10 * i
        phase = (i // 15) % 4
        lat1 = 55.0 + (0.0003 if phase in (1, 2) else 0.04 - 0.002 * (i % 15))
        speed = 0 if phase == 1 else 30
        out.append(fix("T1", ts, lat1, speed=speed))
        out.append(fix("T2", ts + 1, 55.2 + 0.001 * (i % 15), 37.2, speed=0 if phase == 2 else 25))
    return out


class Msg:
    def __init__(self, off, value): self._o, self._v = off, value
    def value(self): return self._v
    def offset(self): return self._o
    def topic(self): return "telemetry.v1"
    def partition(self): return 0


class Cluster:
    """Минимум Kafka: транзакция либо целиком в журнале, либо её нет; офсет входа едет с ней."""
    def __init__(self):
        self.log = []            # зафиксированные (topic, key, value)
        self.committed = 0       # зафиксированный офсет входа
        self.pending = None
        self.pos = 0

    def last_snapshot(self):
        recs = [v for t, _k, v in self.log if t == STATE_TOPIC]
        return json.loads(recs[-1]) if recs else None


class Producer:
    def __init__(self, c): self.c = c
    def begin_transaction(self): self.c.pending = []
    def produce(self, topic, key=None, value=None): self.c.pending.append((topic, key, value))
    def send_offsets_to_transaction(self, offsets, meta): self.c.pending_offset = offsets
    def commit_transaction(self):
        self.c.log.extend(self.c.pending)
        self.c.committed = self.c.pending_offset
        self.c.pending = None


class Consumer:
    def __init__(self, c): self.c = c
    def assignment(self): return ["tp"]
    def position(self, tps): return self.c.pos
    def consumer_group_metadata(self): return None


def run_batches(cluster, engine, msgs, start, sizes):
    off = start
    for size in sizes:
        part = msgs[off:off + size]
        if not part:
            break
        cluster.pos = off + len(part)
        process_batch(engine, Producer(cluster), Consumer(cluster),
                      [Msg(off + i, v) for i, v in enumerate(part)])
        off += len(part)
    return off


def outputs(cluster):
    return [(t, k, v) for t, k, v in cluster.log if t != STATE_TOPIC]


class Restart(unittest.TestCase):
    def test_crash_between_batches_loses_nothing_and_duplicates_nothing(self):
        msgs = stream()
        # эталон: без падений
        ref_cluster, ref = Cluster(), Engine(SITE)
        run_batches(ref_cluster, ref, msgs, 0, [100] * 20)
        self.assertTrue(outputs(ref_cluster), "сценарий должен что-то публиковать")

        # падение после каждого из нескольких офсетов (не кратных 200)
        for crash_after in range(20, 880, 30):
            with self.subTest(crash_after=crash_after):
                c, e1 = Cluster(), Engine(SITE)
                run_batches(c, e1, msgs, 0, [20] * (crash_after // 20))
                e2 = Engine(SITE)                   # рестарт: состояние из снимка, вход с офсета
                e2.restore(c.last_snapshot())
                run_batches(c, e2, msgs, c.committed, [100] * 20)
                self.assertEqual(outputs(c), outputs(ref_cluster))
                self.assertEqual(e2.snapshot(), ref.snapshot())

    def test_snapshot_matches_committed_offset_in_every_transaction(self):
        msgs = stream(30)
        c, e = Cluster(), Engine(SITE)
        for off, size in ((0, 7), (7, 13), (20, 5)):
            run_batches(c, e, msgs, off, [size])
            ref = Engine(SITE)
            for m in msgs[:c.committed]:
                ref.handle(m)
            self.assertEqual(c.last_snapshot(), json.loads(json.dumps(ref.snapshot())))

    def test_replay_over_restored_state_ignores_duplicates(self):
        msgs = stream(40)
        c, e = Cluster(), Engine(SITE)
        run_batches(c, e, msgs, 0, [20, 20, 20, 20])
        snap = e.snapshot()
        e2 = Engine(SITE)
        e2.restore(json.loads(json.dumps(snap)))
        for m in msgs:   # весь вход повторно: всё не новее учтённого ts
            self.assertEqual(e2.handle(m), [])
        self.assertEqual(e2.snapshot(), snap)


class Poison(unittest.TestCase):
    def test_absurd_ts_leaves_state_untouched(self):
        e = Engine(SITE)
        e.handle(fix("T1", 1000, 55.01))
        before = e.snapshot()
        self.assertEqual(e.handle(fix("T1", 10 ** 15, 55.0005)), [])
        self.assertEqual(e.snapshot(), before)

    def test_failing_message_is_skipped_by_batch(self):
        class Boom(Engine):
            def handle(self, raw):
                if raw == "boom":
                    raise RuntimeError("x")
                return super().handle(raw)
        c, e = Cluster(), Boom(SITE)
        c.pos = 2
        process_batch(e, Producer(c), Consumer(c), [Msg(0, "boom"), Msg(1, fix("T1", 5, 55.01))])
        self.assertEqual(c.committed, 2)
        self.assertEqual(e.fleet.units["T1"].ts, 5)


if __name__ == "__main__":
    unittest.main()
