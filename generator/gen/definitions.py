"""Описания сценариев. Добавить сценарий — написать функцию и внести её в SCENARIOS."""
from .builder import Scenario

T0 = 1789473600  # 2026-09-15T12:00:00Z


def tz_example():
    """Пример из ТЗ. Отступления от «раз в секунду»: у T-01 пауза 30 с (11:59:30 -> 12:00:00),
    T-02 шлёт одно сообщение."""
    s = Scenario(
        "tz-example",
        title="Пример из ТЗ: машина в радиусе занимает станцию, вторая едет и ждёт её освобождения",
        source="test-task.md, раздел «Пример»: вход run, ожидаемая последняя публикация queue.v1 для S1, "
               "decision.v1 пуст")
    s.msg("T-01", T0 - 30, s.m_at("S1", -15), 0)  # на станции, в 15 м
    s.msg("T-01", T0, s.m_at("S1", -15), 0)
    s.msg("T-02", T0, s.m_at("S1", -1600), 36)  # к станции, 1600 м, 10 м/с
    s.check(
        id="Q-WAIT:tz-example:after-occupant",
        rules=["ST-AT", "ST-TO", "OC-OCCUPY", "Q-OCCUPANT", "Q-ETA-TO", "Q-ORDER", "Q-START", "Q-FREE", "Q-WAIT",
               "T-NOW", "T-AT"],
        kind="queue", station_uuid="S1", after_line=3,
        compare={"entry": ["unit_uuid", "eta", "service_start", "free_at", "wait_seconds"]},
        why=[
            "T-01 в 15 м от S1 со скоростью 0 — состояние «на станции» (ST-AT: меньше 1 км/ч и ближе 50 м), "
            "станция свободна. T-01 занимает её в 11:59:30 (ts 1789473570) и держит 230 с, до 12:03:20 "
            "(OC-OCCUPY, Q-OCCUPANT).",
            "Второе сообщение T-01 (ts 1789473600) — та же позиция: занятие не повторяется, очередь S1 не меняется.",
            "T-02 в 1600 м от S1, её первое сообщение не «на станции» — состояние «к станции» (ST-TO). "
            "Приезд через 1600 / 10 = 160 с, в 12:02:40 (Q-ETA-TO).",
            "Станция занята до 12:03:20: T-02 начинает обслуживание в 12:03:20, ждёт 40 с и освобождает станцию "
            "в 12:07:10 (Q-START, Q-WAIT, Q-FREE).",
            "«Сейчас» — 12:00:00, наибольший ts среди учтённых сообщений (T-NOW); at последней публикации S1 — "
            "12:00:00 (T-AT).",
        ])
    s.check(
        id="R-TRIGGER:tz-example:far-no-decision",
        rules=["R-TRIGGER", "R-PUBLISH"],
        kind="decisions", unit_uuid="*", after_line=3,
        why=[
            "Рекомендация считается, когда машина «к станции» впервые оказывается ближе 1500 м к своей станции "
            "(R-TRIGGER).",
            "T-02 в 1600 м от S1 и других сообщений не шлёт — границу 1500 м не пересекает; T-01 «на станции». "
            "Расчётов нет, значит, публикаций decision.v1 нет (R-PUBLISH).",
        ])
    return s


SCENARIOS = {"tz-example": tz_example}

from .defs_state import SCENARIOS as _STATE_SCENARIOS  # noqa: E402  (сценарии на ST/OC/Q/T/DD/IN/RUN)

SCENARIOS.update(_STATE_SCENARIOS)
from .defs_rec_pub import SCENARIOS as _REC_PUB  # noqa: E402  (R-*, P-*)

SCENARIOS.update(_REC_PUB)
