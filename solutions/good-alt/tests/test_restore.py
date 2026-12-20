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

    position: число, функция от числа poll или None — тогда как у клиента Kafka: до первой
    записи позиция неизвестна (-1001), после записи — её офсет + 1, а когда все записи
    отданы — `end` (офсет за маркером фиксации: маркер клиент пропускает сам).
    """
    def __init__(self, items, position=None, end=None):
        self.items = list(items); self.assigned = None; self.polls = 0; self.pos = position
        self.end = end; self.next = -1001
    def assign(self, tps): self.assigned = tps
    def poll(self, t):
        self.polls += 1
        m = self.items.pop(0) if self.items else None
        if m is not None and isinstance(m.offset(), int):
            self.next = m.offset() + 1
        return m
    def position(self, tps):
        if callable(self.pos):
            p = self.pos(self.polls)
        elif self.pos is not None:
            p = self.pos
        elif not self.items and self.end is not None and self.polls:
            p = self.end
        else:
            p = self.next
        return [Pos(p)]


class Restore(unittest.TestCase):
    def test_marker_at_end_is_skipped(self):
        # офсеты 0,1 — снимки, 2 — маркер фиксации (consumer его не отдаёт), hi=3
        c = StubConsumer([Msg(0, b"old"), Msg(1, b"new")], end=3)
        self.assertEqual(last_state_record(c, "tp", 0, 3), b"new")

    def test_last_element_is_error_or_empty_value(self):
        c = StubConsumer([Msg(0, b"a"), Msg(1, b"b"), Msg(2, None), Msg(3, b"x", err="boom")], end=5)
        self.assertEqual(last_state_record(c, "tp", 0, 5), b"b")

    def test_empty_polls_then_data(self):
        c = StubConsumer([None, None, Msg(0, b"s")], end=2)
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

    def test_position_unknown_until_idle_limit_is_an_error(self):
        # прежде здесь возвращалось b"a": не дочитали до hi=5, но стартовали бы с ним
        c = StubConsumer([Msg(0, b"a")], position=-1001)
        with self.assertRaises(RuntimeError):
            last_state_record(c, "tp", 0, 5, max_idle_polls=3)
        self.assertEqual(c.polls, 4)

    def test_nothing_delivered_from_nonempty_topic_is_an_error(self):
        # прежде здесь возвращалось None: старт с пустым состоянием при снимках в топике
        with self.assertRaises(RuntimeError):
            last_state_record(StubConsumer([]), "tp", 0, 2, max_idle_polls=3)

    def test_empty_topic(self):
        c = StubConsumer([])
        self.assertIsNone(last_state_record(c, "tp", 0, 0))
        self.assertEqual(c.polls, 0)

    def test_newer_snapshot_after_ten_empty_polls(self):
        # ревью yar2_rev: old на 0, затем 10 пустых poll, затем new на 1, маркер на 2, hi=3
        items = [Msg(0, b"old")] + [None] * 10 + [Msg(1, b"new")]
        c = StubConsumer(items, position=lambda n: 1 if n < 12 else 3)
        self.assertEqual(last_state_record(c, "tp", 0, 3), b"new")

    def test_stream_of_errors_hits_idle_limit(self):
        # ревью PR #45: ошибки из poll не обнуляют счётчик пустых чтений
        c = StubConsumer([Msg(0, b"old")] + [Msg(None, None, err="x")] * 100, position=1)
        with self.assertRaises(RuntimeError):
            last_state_record(c, "tp", 0, 3, max_idle_polls=5)
        self.assertEqual(c.polls, 6)

    def test_never_reaching_high_watermark_does_not_return_old(self):
        c = StubConsumer([Msg(0, b"old")], position=1)
        with self.assertRaises(RuntimeError):
            last_state_record(c, "tp", 0, 3, max_idle_polls=5)


if __name__ == "__main__":
    unittest.main()
