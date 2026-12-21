"""Сводка запуска: сколько проверено, сколько «не проверено» и почему. Нужна, чтобы
сбой всего этапа не прошёл незамеченным. Частичный пропуск не отказывает решению
(ложное отклонение корректного решения хуже), но сводка и stderr его показывают;
если не выполнено вообще ничего или сценарии были, но не выполнен ни один, prove отклоняет
решение (PROVE-COMPLETE)."""

WHY_TEXT = {
    "time": "не хватило времени",
    "scenario": "ошибка сценария",
    "scenario-or-prove": "ошибка сценария или prove",
    "prove": "ошибка prove",
    "llm-budget": "кончился бюджет LLM",
    "llm-time": "LLM не уложилась во время",
    "llm-ref": "модель сообщала о дефекте, ссылка не подтвердилась",
    "llm-partial": "ответ получен при сбое LLM, неполный",
    "llm-fail": "сбой LLM или ответ не разобрался",
}


def is_evidence(c):
    """Реальная проверка: fail, либо pass без пометки «не проверено» и не предупреждение.
    Сам отказ за неполноту (PROVE-COMPLETE) доказательством не считается."""
    if c["id"].startswith("PROVE-COMPLETE"):
        return False
    return c["status"] == "fail" or not (c.get("why") or c.get("warning"))


def has_evidence(checks):
    return any(is_evidence(c) for c in checks)


def scenarios_unchecked(checks):
    """Сценарные проверки были, но ни одна не выполнена (сбой этапа, время, ошибка prove).
    Ответ LLM этого не заменяет: поведение решения видят только сценарии. Пустой набор
    сценариев (прогон только проверок кода) сюда не относится."""
    sc = [c for c in checks if not c.get("llm") and not c.get("warning")
          and not c["id"].startswith("PROVE-COMPLETE")]
    return bool(sc) and not any(is_evidence(c) for c in sc)


# Причины «не проверено», при которых повторный вызов LLM может помочь: сбой или оборванный ответ,
# нехватка времени. Бюджет денег кончился или ссылка не подтвердилась — повтор не поможет.
RETRYABLE_WHY = ("llm-fail", "llm-partial", "llm-time")


def llm_gaps(checks):
    """id проверок кода (LLM), которые не выполнены и которые есть смысл повторить."""
    return [c["id"] for c in checks if c.get("llm") and c.get("why") in RETRYABLE_WHY]


def merge_llm(first, again):
    """Первая попытка, в которой пропуски заменены записями повтора. Настоящий результат первой
    попытки (pass с обоснованием или fail) не перезаписывается. Пропуск, который повтор не закрыл,
    получает запись повтора: в сводке видна причина последней попытки, а не устаревшая причина первой.
    fail повтора по id, которого в первой не было, добавляется."""
    latest = {c["id"]: c for c in again}
    out = []
    for c in first:
        if c.get("why") in RETRYABLE_WHY and c["id"] in latest:
            out.append(latest.pop(c["id"]))
        else:
            latest.pop(c["id"], None)
            out.append(c)
    out += [c for c in latest.values() if c["status"] == "fail"]
    return out


def reason(code):
    return WHY_TEXT.get(code, code)


def build_summary(checks, verdict, elapsed):
    """Текст сводки. checks — проверки со служебными ключами "scenario" и "why"."""
    lines = [f"Вердикт: {verdict}; время {elapsed:.1f} с."]
    fails = [c for c in checks if c["status"] == "fail"]
    lines.append(f"Проверок всего: {len(checks)}; fail: {len(fails)}.")

    scen = {}
    for c in checks:
        name = c.get("scenario")
        if name is not None:
            scen.setdefault(name, []).append(c)
    skipped = {n: sorted({c["why"] for c in cs if c.get("why")}) for n, cs in scen.items()}
    skipped = {n: w for n, w in skipped.items() if w}
    lines.append(f"Сценарии: проверено {len(scen) - len(skipped)}, не проверено {len(skipped)}.")
    for n, whys in sorted(skipped.items()):
        lines.append(f"  - {n}: " + ", ".join(reason(w) for w in whys))
    stage = [c for c in checks if c.get("why") and c.get("scenario") is None
             and not c.get("llm")]
    for c in stage:
        lines.append(f"  - весь этап сценариев: {reason(c['why'])}: {c['detail']}")

    llm = [c for c in checks if c.get("llm")]
    llm_skipped = [c for c in llm if c.get("why")]
    if llm:
        lines.append(f"Проверки LLM (статические и углы): проверено "
                     f"{len(llm) - len(llm_skipped)}, не проверено {len(llm_skipped)}.")
        for c in llm_skipped:
            lines.append(f"  - {c['id']}: {reason(c['why'])}")
    else:
        lines.append("Проверки LLM: нет.")

    unchecked = len(skipped) + len(llm_skipped) + len(stage)
    if not has_evidence(checks):
        lines.append("ВНИМАНИЕ: ни одной реальной проверки не выполнено: решение отклонено "
                     "как непроверенное (PROVE-COMPLETE).")
    elif scenarios_unchecked(checks):
        lines.append("ВНИМАНИЕ: не выполнен ни один сценарий: решение отклонено как непроверенное "
                     "(PROVE-COMPLETE:no-scenarios), проверки кода этого не заменяют.")
    elif unchecked:
        lines.append("ВНИМАНИЕ: часть проверок не выполнена, подробности выше.")
    open_code = [c["id"] for c in llm_skipped]
    if open_code and has_evidence(checks):
        lines.append(f"ВНИМАНИЕ: проверки кода не закрыты ({len(open_code)} из {len(llm)}): "
                     + ", ".join(open_code) + ". Дефекты Kafka и поведения сценарии не видят: "
                     "accept здесь значит «в выполненных проверках дефектов не найдено».")
    return "\n".join(lines) + "\n"
