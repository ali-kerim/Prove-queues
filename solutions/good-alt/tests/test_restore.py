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


class Pos:
    def __init__(self, offset): self.offset = offset


class StubConsumer:
    """Заглушка: отдаёт заданные элементы по очереди; None — пустой poll.

    position: либо число, либо None (позиция «ещё не известна»), либо функция от числа poll.
    """
    def __init__(self, items, position=None):
        self.items = list(items); self.assigned = None; self.polls = 0; self.pos = position
    def assign(self, tps): self.assigned = tps
    def poll(self, t):
        self.polls += 1
        return self.items.pop(0) if self.items else None
    def position(self, tps):
        p = self.pos(self.polls) if callable(self.pos) else self.pos
        return [Pos(p)]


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

    def test_marker_at_end_returns_without_idle_wait(self):
        # данные на 0,1; 2 — маркер: poll отдаёт None, но позиция уже дошла до hi=3
        c = StubConsumer([Msg(0, b"a"), Msg(1, b"b")], position=lambda n: 1 if n < 3 else 3)
        self.assertEqual(last_state_record(c, "tp", 0, 3), b"b")
        self.assertEqual(c.polls, 3)   # а не 2 + max_idle_polls

    def test_error_message_with_none_offset(self):
        c = StubConsumer([Msg(None, None, err="eof"), Msg(0, b"a"), Msg(None, b"z", err="x")],
                         position=lambda n: 1 if n >= 3 else -1001)
        self.assertEqual(last_state_record(c, "tp", 0, 1), b"a")
        self.assertEqual(c.polls, 3)

    def test_position_none_or_special_falls_back_to_idle_limit(self):
        c = StubConsumer([Msg(0, b"a")], position=-1001)
        self.assertEqual(last_state_record(c, "tp", 0, 5, max_idle_polls=3), b"a")
        self.assertEqual(c.polls, 4)

    def test_nothing(self):
        self.assertIsNone(last_state_record(StubConsumer([]), "tp", 0, 2))


if __name__ == "__main__":
    unittest.main()
