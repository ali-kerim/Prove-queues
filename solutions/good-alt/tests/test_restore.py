import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from vqueue.service import last_state_record  # noqa: E402


class Msg:
    def __init__(self, off, value, err=None):
        self._o, self._v, self._e = off, value, err

    def offset(self): return self._o
    def value(self): return self._v
    def error(self): return self._e


class StubConsumer:
    """Заглушка: отдаёт заданные элементы по очереди; None — пустой poll."""
    def __init__(self, items): self.items = list(items); self.assigned = None
    def assign(self, tps): self.assigned = tps
    def poll(self, t): return self.items.pop(0) if self.items else None


class Restore(unittest.TestCase):
    def test_marker_at_end_is_skipped(self):
        # офсеты 0,1 — снимки, 2 — маркер фиксации (consumer его не отдаёт), hi=3
        c = StubConsumer([Msg(0, b"old"), Msg(1, b"new")])
        self.assertEqual(last_state_record(c, "tp", 0, 3), b"new")

    def test_last_element_is_error_or_empty_value(self):
        c = StubConsumer([Msg(0, b"a"), Msg(1, b"b"), Msg(2, None), Msg(3, b"x", err="boom")])
        self.assertEqual(last_state_record(c, "tp", 0, 5), b"b")

    def test_empty_polls_then_data(self):
        c = StubConsumer([None, None, Msg(0, b"s")])
        self.assertEqual(last_state_record(c, "tp", 0, 2), b"s")

    def test_error_message_with_none_offset(self):
        c = StubConsumer([Msg(None, None, err="eof"), Msg(0, b"a"), Msg(None, b"z", err="x")])
        self.assertEqual(last_state_record(c, "tp", 0, 1), b"a")

    def test_nothing(self):
        self.assertIsNone(last_state_record(StubConsumer([]), "tp", 0, 2))


if __name__ == "__main__":
    unittest.main()
