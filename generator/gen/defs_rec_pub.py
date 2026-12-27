"""Сценарии на правила R-* (рекомендация) и P-* (публикация). Имена — с префиксами r- и p-.

Карта и приёмы — generator/FORMAT.md, раздел «Базовая карта». Коротко: середина пары S1–S2 — 6490 м
к северу от разгрузки (1490 м от обеих станций), середина пары S3–S4 — минус 6490 м.
"""
import json

from .builder import Scenario
from .geo import STATION_M

T0 = 1789473600  # 2026-09-15T12:00:00Z
MID12 = 6490  # середина пары S1–S2
V_FAST = 64.8  # км/ч = 18 м/с: шаг больше 15 м, чтобы перепрыгнуть полосу 1492,5–1507,5 м у порога 1500 м
V_STOP = 36  # км/ч = 10 м/с


def _at(station, off=-15):
    """Метры к северу от разгрузки для точки в `off` м к северу от станции (в радиусе 50 м)."""
    return STATION_M[station] + off


def _occupy(s, unit, station, t0, until):
    """Машина занимает станцию в t0 и стоит до `until` (по сообщению в секунду)."""
    s.stand(unit, t0, _at(station), until=until)


def _waiters(s, station, units, first_entry, step, until, every=10):
    """Машины, ждущие в радиусе занятой станции: въезжают в first_entry, first_entry + step, …;
    дальше шлют по сообщению раз в `every` с (пауза стоящей машины не больше 30 с), чтобы не устареть."""
    for i, unit in enumerate(units):
        t = first_entry + i * step
        m = _at(station, -20 + i)  # разные точки внутри радиуса
        for ts in range(t, until + 1, every):
            s.msg(unit, ts, m, 0)


def _block_far(s, station, units, occ_ts, until):
    """Далёкая станция занята очередью из занявшей машины и ждущих в радиусе: освобождается позже,
    чем туда успеет приехать машина с середины пары (буквальное ожидание больше нуля при обоих прочтениях).
    Занявшая машина — units[0], остальные ждут; первые въезды — через 3 с после занятия, шаг 5 с."""
    _occupy(s, units[0], station, occ_ts, until)
    _waiters(s, station, units[1:], until - 37, 5, until)


def _mark(s):
    """Номер последней строки входа сейчас (контрольная точка для after_line)."""
    s.flush()
    return len(s.lines)


# --- рекомендации ---------------------------------------------------------------------------------

def _pair_scenario(name, title, source, o2_offset):
    """Машина T-03 (S1) в середине пары S1–S2; S1 занята T-01, S2 — T-11; S3 и S4 — длинные очереди.

    o2_offset — когда T-11 заняла S2 относительно X (X — сообщение T-03 в середине пары). T-01 заняла S1 в X-2.
    Приезд T-03 к S1 и S2 — через 1490 / 10 = 149 с. S1 освобождается в X+228 (ожидание 79 с), S2 — в
    X + 230 + o2_offset (ожидание 81 + o2_offset с). Выигрыш — разность освобождений.
    """
    s = Scenario(name, title=title, source=source)
    X = T0 + 300
    _occupy(s, "T-01", "S1", X - 2, X)
    _occupy(s, "T-11", "S2", X + o2_offset, X)
    _block_far(s, "S3", ["T-21", "T-22", "T-23", "T-24", "T-25", "T-26", "T-27"], X - 40, X)
    _block_far(s, "S4", ["T-31", "T-32", "T-33", "T-34", "T-35", "T-36", "T-37", "T-38"], X - 40, X)
    s.msg("T-03", X - 1, MID12 + 18, V_FAST)  # 1508 м от S1: первое сообщение дальше порога
    s.msg("T-03", X, MID12, V_FAST)  # 1490 м от S1 и от S2: расчёт
    n = _mark(s)
    return s, X, n


def r_gain_exact_60():
    s, X, n = _pair_scenario(
        "r-gain-exact-60",
        "Выигрыш ровно 60 с: машина строго посередине между своей занятой станцией и свободнее занятой соседней — рекомендация",
        "R-GAIN: «меньше 60 с — отказ»; ровно 60 с — рекомендация. A-THRESHOLD, A-GAIN-PATH: машина в середине пары",
        -62)
    s.check(
        id="R-GAIN:r-gain-exact-60:rec-on-threshold",
        rules=["R-TRIGGER", "R-WAIT", "R-CHOOSE", "R-GAIN", "R-PUBLISH", "T-AT", "ST-AT", "OC-OCCUPY", "OC-WAIT"],
        kind="decisions", unit_uuid="T-03", after_line=n,
        compare=["at", "result", "from_station", "to_station", "gain_seconds"],
        why=[
            "T-01 заняла S1 в X-2 и освободит её в X+228; T-11 заняла S2 в X-62 и освободит в X+168 (K-SERVICE: 230 с). "
            "Занявшие станции стоят: T-01 и T-11 в радиусе 50 м, скорость 0 (ST-AT, OC-OCCUPY).",
            "T-03 первым сообщением в 1508 м от своей S1 (дальше порога 1500 м) и вторым, в момент X, в 1490 м: "
            "расчёт один раз за заезд на втором сообщении (R-TRIGGER). Она строго посередине пары S1–S2: до обеих "
            "станций 1490 м, приезд к обеим X+149.",
            "Ожидание у S1: (X+228) − (X+149) = 79 с; у S2: (X+168) − (X+149) = 19 с (R-WAIT). Буквальное и "
            "учитывающее путь прочтения совпадают: пути равны (A-GAIN-PATH).",
            "S3 и S4 заняты очередями из семи и восьми машин: машина приедет к ним раньше, чем они освободятся, "
            "ожидание у S3 — 421 с, у S4 — 353 с, больше, чем у S2, при обоих прочтениях (R-WAIT, R-CHOOSE).",
            "Выбирается S2 с наименьшим ожиданием 19 с (R-CHOOSE). Выигрыш 79 − 19 = 60 с — ровно порог K-GAIN, "
            "значит, рекомендация, а не отказ (R-GAIN, A-THRESHOLD: выигрыш ровно 60 с строго посередине пары).",
            "decision.v1 публикуется на расчёт: одна запись с at = X (R-PUBLISH, T-AT).",
        ])
    s.check(
        id="R-MOVE:r-gain-exact-60:in-recommended-queue",
        rules=["R-MOVE", "Q-MEMBERS", "Q-ETA-TO", "Q-START", "Q-FREE", "Q-WAIT", "T-NOW", "T-AT"],
        kind="queue", station_uuid="S2", after_line=n,
        compare={"entry": ["unit_uuid", "eta", "service_start", "free_at", "wait_seconds"]},
        why=[
            "После рекомендации T-03 до конца обслуживания едет к S2: она в очереди S2 (R-MOVE, Q-MEMBERS).",
            "T-11 занимает S2 с X-62: eta null, начало X-62, free_at X+168, ожидание 0 (Q-OCCUPANT).",
            "T-03: приезд к S2 — 1490 м / 10 м/с = 149 с от последнего сообщения X, то есть X+149 (Q-ETA-TO; "
            "последнее сообщение — с ts = «сейчас», A-ETA-BASE). Начало обслуживания — освобождение S2, X+168; "
            "ожидание 19 с; free_at X+398 (Q-START, Q-WAIT, Q-FREE).",
        ])
    s.check(
        id="R-MOVE:r-gain-exact-60:not-in-own-queue",
        rules=["R-MOVE", "Q-MEMBERS", "Q-OCCUPANT", "T-NOW", "T-AT"],
        kind="queue", station_uuid="S1", after_line=n,
        compare={"entry": ["unit_uuid", "eta", "service_start", "free_at", "wait_seconds"]},
        why=[
            "T-03 порекомендована S2: из очереди своей S1 она выбывает (R-MOVE, Q-MEMBERS). В очереди S1 остаётся "
            "одна T-01, занявшая станцию в X-2: free_at X+228 (Q-OCCUPANT).",
        ])
    return s


def r_no_gain_below_60():
    s, X, n = _pair_scenario(
        "r-no-gain-below-60",
        "Выигрыш 50 с, меньше порога 60 с: отказ no_gain, машина остаётся в очереди своей станции",
        "R-GAIN: меньше 60 с — rejected, no_gain; R-MOVE: без рекомендации машина остаётся у своей станции",
        -52)
    s.check(
        id="R-GAIN:r-no-gain-below-60:rejected",
        rules=["R-TRIGGER", "R-WAIT", "R-CHOOSE", "R-GAIN", "R-PUBLISH", "T-AT", "ST-AT", "OC-OCCUPY", "OC-WAIT"],
        kind="decisions", unit_uuid="T-03", after_line=n,
        compare=["at", "result", "reason"],
        why=[
            "Как в r-gain-exact-60, но T-11 заняла S2 на 10 с позже, в X-52: освободит её в X+178.",
            "T-03 строго посередине пары S1–S2, приезд к обеим X+149. Ожидание у S1: (X+228) − (X+149) = 79 с; "
            "у S2: (X+178) − (X+149) = 29 с; у S3 — 421 с, у S4 — 353 с (R-WAIT).",
            "Выбирается S2 (R-CHOOSE), выигрыш 79 − 29 = 50 с меньше порога 60 с — отказ no_gain (R-GAIN). "
            "Расчёт один: одна запись decision.v1 (R-PUBLISH).",
        ])
    s.check(
        id="R-MOVE:r-no-gain-below-60:stays-in-own-queue",
        rules=["R-MOVE", "Q-MEMBERS", "Q-ETA-TO", "Q-START", "Q-FREE", "Q-WAIT", "T-NOW", "T-AT"],
        kind="queue", station_uuid="S1", after_line=n,
        compare={"entry": ["unit_uuid", "eta", "service_start", "free_at", "wait_seconds"]},
        why=[
            "Без рекомендации T-03 остаётся в очереди своей S1 (R-MOVE действует только после рекомендации).",
            "T-01 заняла S1 в X-2: free_at X+228. T-03: приезд X+149, начало обслуживания X+228, ожидание 79 с, "
            "free_at X+458 (Q-START, Q-WAIT, Q-FREE).",
        ])
    return s


def r_no_gain_57():
    s, X, n = _pair_scenario(
        "r-no-gain-57",
        "Выигрыш 57 с, на 3 с ниже порога 60 с, не зависит от формулы расстояния: отказ no_gain",
        "R-GAIN: меньше 60 с — rejected, no_gain. A-THRESHOLD: машина строго посередине пары — выигрыш равен "
        "разности free_at занявших станции машин при любой формуле, поэтому его можно ставить у самого порога",
        -59)
    s.check(
        id="R-GAIN:r-no-gain-57:rejected-3s-below",
        rules=["R-TRIGGER", "R-WAIT", "R-CHOOSE", "R-GAIN", "R-PUBLISH", "T-AT", "ST-AT", "OC-OCCUPY", "A-THRESHOLD"],
        kind="decisions", unit_uuid="T-03", after_line=n,
        compare=["at", "result", "reason"],
        why=[
            "Как в r-gain-exact-60, но T-11 заняла S2 в X-59: освободит её в X+171 (K-SERVICE: 230 с).",
            "T-03 строго посередине пары S1–S2, приезд к обеим X+149. Ожидание у S1: (X+228) − (X+149) = 79 с; "
            "у S2: (X+171) − (X+149) = 22 с; у S3 — 421 с, у S4 — 353 с (R-WAIT).",
            "Выбирается S2 (R-CHOOSE), выигрыш 79 − 22 = 57 с — разность free_at T-01 и T-11, от формулы "
            "расстояния не зависит (A-THRESHOLD). Меньше 60 с — отказ no_gain (R-GAIN); при пороге 55 с была бы "
            "рекомендация. Расчёт один — одна запись decision.v1 (R-PUBLISH).",
        ])
    return s


def r_move_next_fix():
    """После рекомендации машина присылает следующее сообщение: она всё ещё едет к рекомендованной станции."""
    s, X, n = _pair_scenario(
        "r-move-next-fix",
        "После рекомендации следующее сообщение машины не возвращает её в очередь своей станции",
        "R-MOVE: после рекомендации машина до конца обслуживания считается едущей к рекомендованной станции",
        -80)
    s.msg("T-03", X + 1, MID12 + 18, V_FAST)  # следующее сообщение: на 18 м севернее, к S2
    n2 = _mark(s)
    s.check(
        id="R-GAIN:r-move-next-fix:recommended",
        rules=["R-TRIGGER", "R-WAIT", "R-CHOOSE", "R-GAIN", "R-PUBLISH", "T-AT"],
        kind="decisions", unit_uuid="T-03", after_line=n2,
        compare=["at", "result", "from_station", "to_station", "gain_seconds"],
        why=[
            "Как в r-gain-exact-60, но T-11 заняла S2 в X-80 и освободит в X+150: ожидание у S2 — 1 с, у S1 — 79 с.",
            "Выигрыш 79 − 1 = 78 с не меньше 60: рекомендация S1 → S2 в момент X (R-GAIN, T-AT). Следующее "
            "сообщение T-03 в X+1 — тот же заезд, нового расчёта нет (R-TRIGGER): публикация одна (R-PUBLISH).",
        ])
    s.check(
        id="R-MOVE:r-move-next-fix:still-in-recommended",
        rules=["R-MOVE", "Q-MEMBERS", "Q-ETA-TO", "Q-START", "Q-FREE", "Q-WAIT", "T-NOW", "T-AT"],
        kind="queue", station_uuid="S2", after_line=n2,
        compare={"entry": ["unit_uuid", "eta", "service_start", "free_at", "wait_seconds"]},
        why=[
            "В X+1 T-03 присылает следующее сообщение: она в 18 м севернее середины пары, 1472 м от S2. После "
            "рекомендации она до конца обслуживания едет к S2 и остаётся в её очереди (R-MOVE, Q-MEMBERS).",
            "T-11 занимает S2 с X-80: free_at X+150 (Q-OCCUPANT). T-03: приезд (X+1) + 147,2 = X+148,2, раньше "
            "освобождения — начало X+150, ожидание 1,8 с, free_at X+380 (Q-ETA-TO, Q-START, Q-WAIT, Q-FREE).",
        ])
    s.check(
        id="R-MOVE:r-move-next-fix:still-not-in-own",
        rules=["R-MOVE", "Q-MEMBERS", "Q-OCCUPANT", "T-NOW", "T-AT"],
        kind="queue", station_uuid="S1", after_line=n2,
        compare={"entry": ["unit_uuid", "eta", "service_start", "free_at", "wait_seconds"]},
        why=[
            "Следующее сообщение T-03 не возвращает её к своей S1: в очереди S1 одна T-01, занявшая станцию в X-2, "
            "free_at X+228 (R-MOVE, Q-OCCUPANT). Решение, которое на новом сообщении снова считает целью свою "
            "станцию, поставит T-03 в очередь S1.",
        ])
    return s


def r_eta_recommended():
    """В момент расчёта приезд — к рекомендованной станции, а не к своей (третье ревью: rec_moving_unit_eta_own).

    Машина не в середине пары, а со стороны разгрузки: до S1 1490 м, до S2 4470 м. A-GAIN-PATH: S2 выбирается и по
    одному ожиданию (выигрыш 501 с), и с учётом дороги (203 с) — оба намного больше порога 60 с.
    """
    s = Scenario(
        "r-eta-recommended",
        title="Рекомендованная станция втрое дальше своей: приезд в её очереди считается по расстоянию до неё",
        source="R-MOVE, Q-ETA-TO: после рекомендации машина едет к рекомендованной станции, приезд — расстояние до "
               "неё / 10 м/с. A-GAIN-PATH: оба прочтения выигрыша выбирают S2 с запасом")
    X = T0 + 300
    _occupy(s, "T-01", "S1", X - 40, X)
    _waiters(s, "S1", ["T-02", "T-04"], X - 37, 5, X)
    _block_far(s, "S3", ["T-21", "T-22", "T-23", "T-24", "T-25", "T-26", "T-27"], X - 40, X)
    _block_far(s, "S4", ["T-31", "T-32", "T-33", "T-34", "T-35", "T-36", "T-37", "T-38"], X - 40, X)
    s.msg("T-03", X - 1, STATION_M["S1"] - 1508, V_FAST)  # со стороны разгрузки, дальше порога
    s.msg("T-03", X, STATION_M["S1"] - 1490, V_FAST)  # 1490 м от S1, 4470 м от S2: расчёт
    n = _mark(s)
    s.check(
        id="R-CHOOSE:r-eta-recommended:recommended",
        rules=["R-TRIGGER", "R-WAIT", "R-CHOOSE", "R-GAIN", "R-PUBLISH", "T-AT", "OC-WAIT", "A-GAIN-PATH"],
        kind="decisions", unit_uuid="T-03", after_line=n,
        compare=["at", "result", "from_station", "to_station"],
        why=[
            "T-03 (S1) едет со стороны разгрузки: в X-1 в 1508 м от S1, в X — в 1490 м: расчёт (R-TRIGGER). "
            "До S2 — 4470 м, до S3 — 8510 м, до S4 — 11490 м; приезды X+149, X+447, X+851, X+1149.",
            "S1: T-01 заняла в X-40 (free_at X+190), T-02 и T-04 ждут в радиусе: free_at последней X+650, ожидание "
            "650 − 149 = 501 с. S2 пуста: ожидание 0. S3 — семь машин, X+1570, ожидание 719 с; S4 — восемь машин, "
            "X+1800, ожидание 651 с (R-WAIT).",
            "По одному ожиданию лучшая S2, выигрыш 501 с. С учётом дороги обслуживание началось бы у S2 в X+447, у S1 "
            "в X+650, у S3 в X+1570, у S4 в X+1800: снова S2, выигрыш 203 с. Оба больше 60 с с запасом — "
            "рекомендация S1 → S2 при любом прочтении (R-CHOOSE, R-GAIN).",
            "gain_seconds не сравнивается: в двух прочтениях он разный (A-GAIN-PATH).",
        ])
    s.check(
        id="R-MOVE:r-eta-recommended:eta-to-recommended",
        rules=["R-MOVE", "Q-MEMBERS", "Q-ETA-TO", "Q-START", "Q-FREE", "Q-WAIT", "T-NOW", "T-AT"],
        kind="queue", station_uuid="S2", after_line=n,
        compare={"entry": ["unit_uuid", "eta", "service_start", "free_at", "wait_seconds"]},
        why=[
            "Сразу после расчёта T-03 — в очереди S2 (R-MOVE, Q-MEMBERS). Приезд — расстояние до S2, 4470 м / 10 м/с "
            "= 447 с, то есть X+447 (Q-ETA-TO). Станция свободна: начало X+447, ожидание 0, free_at X+677.",
            "Решение, оставившее приезд к своей S1 (1490 м), опубликует X+149. Следующее сообщение машины такую ошибку "
            "исправило бы, поэтому контрольная точка — строка, вызвавшая расчёт.",
        ])
    return s


def r_next_ride_own():
    """После обслуживания на рекомендованной станции следующий заезд — к своей (третье ревью: redirect_never_reset).

    T-12 (S2) получает совет на S1, обслуживается там, едет на разгрузку и выходит из её радиуса. Контрольная точка —
    задолго до S1, мимо которой лежит дорога к S2. V = 19 м/с: ни одно сообщение не ближе 0,25 м к границе 50 м и
    7,5 м к границе 1500 м (A-THRESHOLD).
    """
    s = Scenario(
        "r-next-ride-own",
        title="Обслужилась на рекомендованной станции, разгрузилась: следующий заезд снова к своей станции",
        source="R-MOVE: после рекомендации машина до конца обслуживания едет к рекомендованной станции; «следующий "
               "заезд снова начинается к своей станции»")
    v, step = 68.4, 19  # км/ч и метры за секунду
    s1 = STATION_M["S1"]
    X = T0 + 300
    _occupy(s, "T-11", "S2", X - 11, X)  # дальше молчит: S2 освобождается по времени в X+219
    s.msg("T-12", X - 1, MID12 - 18, V_FAST)  # 1508 м от S2
    s.drive("T-12", X, MID12, s1 + 46, v)  # 1490 м от S2 и от S1: расчёт, дальше — к S1; X+76 — в 46 м от неё
    t_occ = X + 77
    t_go = t_occ + 210  # стоит 210 с: обслуживание 200 с прошло, 230 с ещё нет (A-LINGER)
    s.stand("T-12", t_occ, s1 + 27, until=t_go - 1)
    n_served = _mark(s)
    # к разгрузке: в t_go в 8 м от S1, в t_go+4 — в 68 м (вышла из радиуса); последнее сообщение — в 11 м от разгрузки
    s.drive("T-12", t_go, s1 + 8, 11, v)
    t_back = t_go + (s1 + 8 - 11) // step + 1
    end = t_back + 7
    s.drive("T-12", t_back, 30, 30 + 7 * step, v)  # 30, 49 м — ещё в радиусе разгрузки, 68 м — вышла: «к станции»
    s.stand("T-01", end - 60, _at("S1"), until=end)  # своя машина S1: её очередь на контрольной точке не пуста
    n = _mark(s)
    s.check(
        id="R-CHOOSE:r-next-ride-own:recommended-once",
        rules=["R-TRIGGER", "R-WAIT", "R-CHOOSE", "R-GAIN", "R-ONCE", "R-PUBLISH", "T-AT", "A-WAIT-TIE"],
        kind="decisions", unit_uuid="T-12", after_line=n,
        compare=["at", "result", "from_station", "to_station", "gain_seconds"],
        why=[
            "T-12 (S2) в X в середине пары S1–S2, 1490 м до обеих. T-11 заняла S2 в X-11, free_at X+219: ожидание "
            "219 − 149 = 70 с. S1, S3 и S4 свободны: ожидание 0; ближайшая — S1, и с учётом дороги тоже она "
            "(R-CHOOSE, A-WAIT-TIE, A-GAIN-PATH). Выигрыш 70 с: рекомендация S2 → S1.",
            "До контрольной точки расчёт один: в новом заезде T-12 ещё далеко от S2 (R-TRIGGER, R-ONCE).",
        ])
    s.check(
        id="R-MOVE:r-next-ride-own:served-at-recommended",
        rules=["R-MOVE", "ST-AT", "OC-OCCUPY", "Q-OCCUPANT", "Q-FREE", "T-NOW"],
        kind="queue", station_uuid="S1", after_line=n_served,
        compare={"entry": ["unit_uuid", "eta", "service_start", "free_at", "wait_seconds"]},
        why=[
            "T-12 доехала до S1 и встала в 27 м от неё в X+77: занимает рекомендованную станцию (R-MOVE, ST-AT, "
            "OC-OCCUPY). eta null, начало X+77, free_at X+307, ожидание 0 (Q-OCCUPANT).",
        ])
    s.check(
        id="R-MOVE:r-next-ride-own:own-queue",
        rules=["R-MOVE", "ST-UNLOAD", "ST-TO", "Q-MEMBERS", "Q-ETA-TO", "Q-START", "Q-FREE", "Q-WAIT", "T-NOW"],
        kind="queue", station_uuid="S2", after_line=n,
        compare={"entry": ["unit_uuid", "eta", "service_start", "free_at", "wait_seconds"]},
        why=[
            "T-12 обслужилась, вышла из радиуса S1 (ST-UNLOAD), побывала у разгрузки и вышла из её радиуса (ST-TO): "
            "новый заезд, снова к своей S2 (R-MOVE). Она в 163 м к северу от разгрузки, до S2 7817 м: приезд через "
            "781,7 с, станция свободна (T-11 освободила её по времени), ожидание 0 (Q-ETA-TO, Q-START).",
            "Решение, не сбросившее рекомендацию, поставит T-12 в очередь S1.",
        ])
    s.check(
        id="R-MOVE:r-next-ride-own:not-in-recommended",
        rules=["R-MOVE", "Q-MEMBERS", "Q-OCCUPANT", "OC-OCCUPY", "OC-FREE-EXIT", "T-NOW"],
        kind="queue", station_uuid="S1", after_line=n,
        compare={"entry": ["unit_uuid", "eta", "service_start", "free_at", "wait_seconds"]},
        why=[
            "S1 освободилась, когда T-12 уехала (OC-FREE-EXIT); за 60 с до контрольной точки её заняла своя T-01. "
            "В очереди S1 одна T-01: T-12 в новом заезде едет к S2 (R-MOVE, Q-MEMBERS).",
        ])
    return s


def r_tie_nearest():
    """Машина S2 в середине пары S1–S2, своя станция занята, S1 и S3 свободны (ожидание 0 у обеих)."""
    s = Scenario(
        "r-tie-nearest",
        title="Две чужие свободные станции с нулевым ожиданием, своя занята: выбирается ближайшая",
        source="R-CHOOSE: при равенстве — своя, затем ближайшая к машине. A-WAIT-TIE: ожидание 0 у обеих "
               "с запасом, ближайшая — S1")
    X = T0 + 300
    _occupy(s, "T-11", "S2", X - 11, X)
    _block_far(s, "S4", ["T-31", "T-32", "T-33", "T-34", "T-35", "T-36", "T-37", "T-38"], X - 40, X)
    s.msg("T-12", X - 1, MID12 - 18, V_FAST)  # 1508 м от S2: первое сообщение дальше порога
    s.msg("T-12", X, MID12, V_FAST)  # 1490 м от S2 и от S1: расчёт
    n = _mark(s)
    s.check(
        id="R-CHOOSE:r-tie-nearest:nearest-of-two-free",
        rules=["R-TRIGGER", "R-WAIT", "R-CHOOSE", "R-GAIN", "R-PUBLISH", "T-AT", "ST-AT", "OC-OCCUPY", "A-WAIT-TIE"],
        kind="decisions", unit_uuid="T-12", after_line=n,
        compare=["at", "result", "from_station", "to_station", "gain_seconds"],
        why=[
            "T-11 заняла свою S2 в X-11 и освободит её в X+219. T-12 (тоже S2) — первым сообщением в 1508 м от S2, "
            "вторым, в момент X, в 1490 м: расчёт (R-TRIGGER). Она в середине пары S1–S2: 1490 м и до S1, и до S2; "
            "до S3 — 11490 м, до S4 — 14470 м.",
            "Приезд к S2 — X+149, ожидание (X+219) − (X+149) = 70 с. S1 и S3 свободны, на них ни одной машины: "
            "ожидание 0 у обеих, точно (R-WAIT; A-WAIT-TIE: нулевое с запасом). S4 занята очередью из восьми машин: "
            "приезд X+1447, освобождение X+1800, ожидание 353 с.",
            "Наименьшее ожидание 0 у S1 и S3 — равенство, своя станция в нём не участвует (у неё 70 с). Из двух "
            "выбирается ближайшая к машине, S1 (1490 м против 11490 м) (R-CHOOSE). Учёт пути делает S3 только хуже, "
            "так что оба прочтения выигрыша выбирают S1 (A-GAIN-PATH).",
            "Выигрыш 70 − 0 = 70 с не меньше 60 с: рекомендация S2 → S1 (R-GAIN).",
        ])
    s.check(
        id="R-MOVE:r-tie-nearest:in-nearest-queue",
        rules=["R-MOVE", "R-CHOOSE", "Q-MEMBERS", "Q-ETA-TO", "Q-START", "Q-FREE", "Q-WAIT", "T-NOW", "T-AT"],
        kind="queue", station_uuid="S1", after_line=n,
        compare={"entry": ["unit_uuid", "eta", "service_start", "free_at", "wait_seconds"]},
        why=[
            "В очереди рекомендованной S1 — одна T-12: приезд X+149 (1490 м / 10 м/с от X), станция свободна, "
            "начало X+149, free_at X+379, ожидание 0 (R-MOVE, Q-START, Q-FREE, Q-WAIT).",
        ])
    return s


def r_wait_last_before_us():
    """Ожидание у станции — по последней из машин, которые приедут раньше нашей; приехавшая позже не в счёт."""
    s = Scenario(
        "r-wait-last-before-us",
        title="Ожидание у станции считается по последней машине очереди, приезжающей раньше нашей; приезжающая позже не в счёт",
        source="R-WAIT: момент освобождения — free_at последней машины в очереди станции, которая приедет раньше нашей")
    X = T0 + 300
    # S1 (своя): T-01 заняла в X-30 (освободит X+200), T-02 ждёт в радиусе с X-15: её free_at X+430
    _occupy(s, "T-01", "S1", X - 30, X)
    _waiters(s, "S1", ["T-02"], X - 15, 5, X)
    # S2: T-11 заняла в X-130 (освободит X+100), T-12 ждёт с X-15 (free_at X+330), T-13 едет и приедет позже T-03
    _occupy(s, "T-11", "S2", X - 130, X)
    _waiters(s, "S2", ["T-12"], X - 15, 5, X)
    s.drive("T-13", X - 9, STATION_M["S2"] - 2090, STATION_M["S2"] - 2000, V_STOP, until=X)  # к X в 2000 м от S2
    _block_far(s, "S3", ["T-21", "T-22", "T-23", "T-24", "T-25", "T-26", "T-27"], X - 40, X)
    _block_far(s, "S4", ["T-31", "T-32", "T-33", "T-34", "T-35", "T-36", "T-37", "T-38"], X - 40, X)
    s.msg("T-03", X - 1, MID12 + 18, V_FAST)
    s.msg("T-03", X, MID12, V_FAST)
    n = _mark(s)
    s.check(
        id="R-WAIT:r-wait-last-before-us:recommended",
        rules=["R-TRIGGER", "R-WAIT", "R-CHOOSE", "R-GAIN", "R-PUBLISH", "T-AT", "OC-WAIT", "Q-ORDER", "Q-START"],
        kind="decisions", unit_uuid="T-03", after_line=n,
        compare=["at", "result", "from_station", "to_station", "gain_seconds"],
        why=[
            "T-03 (S1) в середине пары S1–S2, приезд к обеим X+149 (1490 м / 10 м/с).",
            "Очередь S1: T-01 заняла в X-30, free_at X+200; T-02 ждёт в радиусе с X-15, начало X+200, free_at X+430. "
            "Обе приезжают раньше T-03; освобождение — free_at последней из них, X+430; ожидание 430 − 149 = 281 с.",
            "Очередь S2: T-11 заняла в X-130, free_at X+100; T-12 ждёт в радиусе с X-15, начало X+100, free_at "
            "X+330. T-13 едет к S2 с юга со скоростью 36 км/ч и к моменту X в 2000 м от S2: приезд X+200, позже T-03 "
            "(X+149), поэтому в ожидание T-03 не входит (R-WAIT). Освобождение — free_at T-12, X+330; "
            "ожидание 330 − 149 = 181 с.",
            "S3 занята очередью из семи машин (ожидание 421 с), S4 — из восьми (353 с): хуже S2 при обоих прочтениях.",
            "Выбирается S2 (181 с), выигрыш 281 − 181 = 100 с не меньше 60: рекомендация S1 → S2. Если бы в ожидание "
            "входила и T-13 (start X+330, free_at X+560), ожидание у S2 было бы 411 с, больше, чем у S1 (281 с): "
            "ответ был бы no_gain.",
        ])
    s.check(
        id="R-MOVE:r-wait-last-before-us:s2-order",
        rules=["R-MOVE", "Q-MEMBERS", "Q-ORDER", "Q-START", "Q-FREE", "Q-WAIT", "Q-ETA-TO", "OC-WAIT", "T-NOW", "T-AT"],
        kind="queue", station_uuid="S2", after_line=n,
        compare={"entry": ["unit_uuid", "eta", "service_start", "free_at", "wait_seconds"]},
        why=[
            "Очередь S2: T-11 (занявшая, free_at X+100), T-12 (ждёт в радиусе, начало X+100, free_at X+330; её eta и "
            "ожидание не сравниваются, A-WAITER-ETA), T-03 (порекомендована: приезд X+149, начало X+330, ожидание "
            "181 с, free_at X+560), T-13 (приезд X+200, начало — освобождение T-03, X+560, ожидание 360 с) "
            "(Q-ORDER, Q-START, Q-FREE, Q-WAIT).",
        ])
    return s


def r_once_per_ride():
    """Один расчёт за заезд; следующий — после того, как машина побывала на станции (весь цикл через разгрузку)."""
    s = Scenario(
        "r-once-per-ride",
        title="Рекомендация один раз за заезд: сколько бы сообщений ни пришло ближе 1500 м, расчёт один; после станции и разгрузки — следующий",
        source="R-TRIGGER, R-ONCE: расчёт при первом сообщении ближе 1500 м; следующая — только после того, как машина побывала на станции")
    p0 = STATION_M["S1"] - 1509  # 1509 м от S1
    t = T0 + 100
    # заезд 1: едет к S1 со скоростью 18 м/с; первое сообщение 1509 м, второе 1491 м — расчёт; дальше ближе 1500 м
    s.drive("T-01", t, p0, STATION_M["S1"] - 33, V_FAST)  # последнее сообщение в 33 м от S1, на ходу
    t1 = t + 83
    s.stand("T-01", t1, _at("S1", -15), until=t1 + 20)  # стоит в 15 м: занимает станцию
    n1 = _mark(s)
    # уезжает к разгрузке со скоростью 18 м/с (шаг больше полосы вокруг 1500 м): выходит из радиуса станции
    leave = t1 + 21
    s.drive("T-01", leave, _at("S1", -15), 5, V_FAST)  # последнее сообщение в 17 м от разгрузки
    t_unload = leave + 276
    # у разгрузки на 5 м, разворот: возвращается к S1 со скоростью 18 м/с, первое сообщение в 1509 м от S1
    back0 = STATION_M["S1"] - 1509 - 18 * 194  # шаг сетки: -1 м, ровно 194 шага до 1509 м от S1
    s.drive("T-01", t_unload + 1, back0, STATION_M["S1"] - 1000, V_FAST)
    n2 = _mark(s)
    s.check(
        id="R-ONCE:r-once-per-ride:one-decision-per-ride",
        rules=["R-TRIGGER", "R-ONCE", "R-GAIN", "R-WAIT", "R-CHOOSE", "R-PUBLISH", "A-FIRST-INSIDE"],
        kind="decisions", unit_uuid="T-01", after_line=n1,
        compare=["at", "result", "reason"],
        why=[
            "T-01 едет к S1: первое сообщение в 1509 м (дальше порога), второе в 1491 м. Расчёт один раз за заезд "
            "(R-TRIGGER): все станции свободны, ожидание 0 везде, выигрыш 0 при любом выборе — отказ no_gain (R-GAIN).",
            "Следующие 80 сообщений тоже ближе 1500 м, но заезд тот же: новых расчётов нет (R-ONCE), "
            "публикация одна (R-PUBLISH). Затем машина встаёт в 15 м от S1 и занимает её.",
        ])
    s.check(
        id="R-ONCE:r-once-per-ride:next-ride-after-station",
        rules=["R-TRIGGER", "R-ONCE", "R-GAIN", "R-PUBLISH", "ST-AT", "ST-UNLOAD", "ST-TO", "OC-OCCUPY", "OC-FREE-EXIT"],
        kind="decisions", unit_uuid="T-01", after_line=n2,
        compare=["at", "result", "reason"],
        why=[
            "Машина занимала S1, вышла из радиуса (OC-FREE-EXIT, ST-UNLOAD), доехала до точки разгрузки, вышла из "
            "её радиуса (ST-TO) и снова едет к S1: первое сообщение этого заезда в 1509 м, затем ближе 1500 м.",
            "Она побывала на станции, поэтому следующий расчёт разрешён (R-ONCE): у S1 и всех станций ожидание 0, "
            "выигрыш 0 — снова no_gain. Всего две публикации за два заезда: по одной на заезд (R-PUBLISH).",
        ])
    return s


def r_stale_telemetry():
    """Сообщение, вызвавшее расчёт, старше «сейчас» больше чем на 30 с."""
    s = Scenario(
        "r-stale-telemetry",
        title="Расчёт по опоздавшему сообщению (старше «сейчас» на 40 с): отказ stale_telemetry",
        source="R-STALE: сообщение, вызвавшее расчёт, старше «сейчас» больше чем на 30 с — rejected, stale_telemetry; "
               "опоздание 40 с в пределах обещанных ТЗ 60 с")
    X = T0 + 300
    _occupy(s, "T-01", "S1", X - 2, X)
    _occupy(s, "T-11", "S2", X - 100, X)
    _block_far(s, "S3", ["T-21", "T-22", "T-23", "T-24", "T-25", "T-26", "T-27"], X - 40, X)
    _block_far(s, "S4", ["T-31", "T-32", "T-33", "T-34", "T-35", "T-36", "T-37", "T-38"], X - 40, X)
    s.flush()
    s.late("T-03", 41, MID12 + 18, V_FAST)  # ts X-41, 1508 м от S1: учтено, расчёта нет
    s.late("T-03", 40, MID12, V_FAST)  # ts X-40, 1490 м: расчёт по сообщению старше «сейчас» на 40 с
    n = _mark(s)
    s.check(
        id="R-STALE:r-stale-telemetry:rejected",
        rules=["R-STALE", "R-TRIGGER", "R-PUBLISH", "T-NOW", "T-AT", "DD-LATE-NEWER"],
        kind="decisions", unit_uuid="T-03", after_line=n,
        compare=["at", "result", "reason"],
        why=[
            "К моменту X (наибольший ts, T-NOW) приходят два опоздавших сообщения T-03: ts X-41 (1508 м от S1, "
            "расчёта нет) и ts X-40 (1490 м, первое ближе 1500 м): опоздание 41 и 40 с не больше 60 с, оба "
            "новее предыдущих сообщений T-03 и учитываются (DD-LATE-NEWER).",
            "Расчёт вызвало сообщение с ts X-40, «сейчас» X: оно старше на 40 с, больше 30 с — отказ "
            "stale_telemetry (R-STALE). Без этого рекомендация была бы: S1 занята до X+228, S2 свободнее, "
            "выигрыш больше 60 с — так что no_gain здесь не применим и порядок проверок не важен (A-STALE-PRIORITY).",
            "После отказа T-03 больше не шлёт сообщений, заезд не продолжается.",
        ])
    return s


# --- публикация -----------------------------------------------------------------------------------

def r_stale_33():
    """Опоздание 33 с: между порогом ТЗ 30 с и 35 с."""
    s = Scenario(
        "r-stale-33",
        title="Расчёт по сообщению старше «сейчас» на 33 с: отказ stale_telemetry",
        source="R-STALE: старше «сейчас» больше чем на 30 с — rejected, stale_telemetry. A-THRESHOLD: разность "
               "целых ts от формулы не зависит, её можно ставить у самого порога")
    X = T0 + 300
    _occupy(s, "T-01", "S1", X - 2, X)
    _occupy(s, "T-11", "S2", X - 100, X)
    _block_far(s, "S3", ["T-21", "T-22", "T-23", "T-24", "T-25", "T-26", "T-27"], X - 40, X)
    _block_far(s, "S4", ["T-31", "T-32", "T-33", "T-34", "T-35", "T-36", "T-37", "T-38"], X - 40, X)
    s.flush()
    s.late("T-03", 34, MID12 + 18, V_FAST)  # ts X-34, 1508 м от S1: учтено, расчёта нет
    s.late("T-03", 33, MID12, V_FAST)  # ts X-33, 1490 м: расчёт по сообщению старше «сейчас» на 33 с
    n = _mark(s)
    s.check(
        id="R-STALE:r-stale-33:rejected-33s",
        rules=["R-STALE", "R-TRIGGER", "R-PUBLISH", "T-NOW", "T-AT", "DD-LATE-NEWER", "A-THRESHOLD"],
        kind="decisions", unit_uuid="T-03", after_line=n,
        compare=["at", "result", "reason"],
        why=[
            "Как в r-stale-telemetry, но опоздания 34 и 33 с: сообщения T-03 с ts X-34 (1508 м от S1, расчёта нет) "
            "и X-33 (1490 м, первое ближе 1500 м) учитываются (DD-LATE-NEWER).",
            "Расчёт вызвало сообщение старше «сейчас» на 33 с — больше 30 с: отказ stale_telemetry (R-STALE). "
            "Разность целых ts от формулы расстояния не зависит (A-THRESHOLD). Без устаревания была бы "
            "рекомендация (S1 занята до X+228, S2 свободнее, выигрыш больше 60 с), так что no_gain не применим.",
        ])
    return s


def r_stale_31():
    """Опоздание 31 с: на секунду больше порога ТЗ 30 с (третье ревью: «> 31» r-stale-33 не ловил)."""
    s = Scenario(
        "r-stale-31",
        title="Расчёт по сообщению старше «сейчас» на 31 с: отказ stale_telemetry",
        source="R-STALE: старше «сейчас» больше чем на 30 с — rejected, stale_telemetry. A-THRESHOLD: разность "
               "целых ts от формулы не зависит, её можно ставить у самого порога")
    X = T0 + 300
    _occupy(s, "T-01", "S1", X - 2, X)
    _occupy(s, "T-11", "S2", X - 100, X)
    _block_far(s, "S3", ["T-21", "T-22", "T-23", "T-24", "T-25", "T-26", "T-27"], X - 40, X)
    _block_far(s, "S4", ["T-31", "T-32", "T-33", "T-34", "T-35", "T-36", "T-37", "T-38"], X - 40, X)
    s.flush()
    s.late("T-03", 32, MID12 + 18, V_FAST)  # ts X-32, 1508 м от S1: учтено, расчёта нет
    s.late("T-03", 31, MID12, V_FAST)  # ts X-31, 1490 м: расчёт по сообщению старше «сейчас» на 31 с
    n = _mark(s)
    s.check(
        id="R-STALE:r-stale-31:rejected-31s",
        rules=["R-STALE", "R-TRIGGER", "R-PUBLISH", "T-NOW", "T-AT", "DD-LATE-NEWER", "A-THRESHOLD"],
        kind="decisions", unit_uuid="T-03", after_line=n,
        compare=["at", "result", "reason"],
        why=[
            "Как r-stale-33, но опоздания 32 и 31 с: сообщения T-03 с ts X-32 (1508 м от S1, расчёта нет) "
            "и X-31 (1490 м, первое ближе 1500 м) учитываются (DD-LATE-NEWER).",
            "Расчёт вызвало сообщение старше «сейчас» на 31 с — больше 30 с: отказ stale_telemetry (R-STALE). "
            "Разность целых ts от формулы расстояния не зависит (A-THRESHOLD). Без устаревания была бы "
            "рекомендация (S1 занята до X+228, S2 свободнее, выигрыш больше 60 с), так что no_gain не применим.",
        ])
    return s


def p_on_change():
    """Очередь S1 меняется временем, затем составом и порядком; на каждой точке последняя публикация актуальна."""
    s = Scenario(
        "p-on-change",
        title="Очередь S1 меняется: сначала сдвигается время приезда, потом приходит машина и встаёт впереди",
        source="P-ON-CHANGE: queue.v1 публикуется, когда изменился состав, порядок или любое время; "
               "проверяются контрольные точки (A-PUBLISH-GRAIN)")
    Y = T0 + 100
    s.stand("T-01", Y, _at("S1"), until=Y + 43)  # занимает S1 в Y, освободит в Y+230
    s.drive("T-02", Y + 5, STATION_M["S1"] - 2300, STATION_M["S1"], 18, until=Y + 43)  # 5 м/с, расчёт идёт по 10 м/с
    # T-03 появляется в Y+41 в 1700 м от S1 (дальше 1500 м) и едет 10 м/с
    s.drive("T-03", Y + 41, STATION_M["S1"] - 1700, STATION_M["S1"], V_STOP, until=Y + 43)
    s.flush()
    # контрольные точки — концы групп с одинаковым ts: строки группы идут подряд, последняя — T-02/T-03
    lines = s.lines
    def last_line_at(ts):
        return max(i + 1 for i, l in enumerate(lines) if json.loads(l)["ts"] == ts)

    s.check(
        id="P-ON-CHANGE:p-on-change:time-shift-start",
        rules=["P-ON-CHANGE", "Q-ETA-TO", "Q-ORDER", "Q-START", "Q-FREE", "Q-WAIT", "Q-OCCUPANT", "T-NOW", "T-AT"],
        kind="queue", station_uuid="S1", after_line=last_line_at(Y + 10),
        compare={"entry": ["unit_uuid", "eta", "service_start", "free_at", "wait_seconds"]},
        why=[
            "T-01 заняла S1 в Y, free_at Y+230. T-02 едет к S1 со скоростью 18 км/ч, но расчёт ведётся по 36 км/ч "
            "(ST-SPEED): приезд = ts + расстояние / 10 м/с. В Y+10 она в 2275 м: приезд Y+10+227,5 = Y+237,5 "
            "(Q-ETA-TO), позже освобождения Y+230 — ожидания нет (Q-START, Q-WAIT), free_at Y+467,5.",
        ])
    s.check(
        id="P-ON-CHANGE:p-on-change:time-shift-later",
        rules=["P-ON-CHANGE", "Q-ETA-TO", "Q-ORDER", "Q-START", "Q-FREE", "Q-WAIT", "Q-OCCUPANT", "T-NOW", "T-AT"],
        kind="queue", station_uuid="S1", after_line=last_line_at(Y + 40),
        compare={"entry": ["unit_uuid", "eta", "service_start", "free_at", "wait_seconds"]},
        why=[
            "Состав и порядок прежние, но T-02 медленнее расчётной скорости: в Y+40 она в 2125 м, приезд "
            "Y+40+212,5 = Y+252,5 — на 15 с позже, чем в Y+10. Изменилось время приезда и free_at — очередь "
            "публикуется заново (P-ON-CHANGE), последняя публикация должна быть с новыми временами.",
        ])
    s.check(
        id="P-ON-CHANGE:p-on-change:newcomer-ahead",
        rules=["P-ON-CHANGE", "Q-ETA-TO", "Q-ORDER", "Q-START", "Q-FREE", "Q-WAIT", "Q-OCCUPANT", "T-NOW", "T-AT"],
        kind="queue", station_uuid="S1", after_line=last_line_at(Y + 43),
        compare={"entry": ["unit_uuid", "eta", "service_start", "free_at", "wait_seconds"]},
        why=[
            "В Y+41 в потоке появляется T-03 в 1700 м от S1 (10 м/с): приезд Y+41+170 = Y+211, раньше освобождения "
            "S1 в Y+230 — она ждёт 19 с, начало Y+230, free_at Y+460. Она встаёт перед T-02 (Q-ORDER): состав и "
            "порядок изменились, T-02 теперь начинает обслуживание в Y+460 (приезд Y+254 при 2110 м в Y+43), "
            "ожидание 206 с. Решение, не заметившее нового члена или нового порядка, останется на прежней очереди.",
        ])
    return s


def p_no_repeat():
    """Очередь S1 и S3 не меняется 115 с при сообщении в секунду от каждой машины."""
    s = Scenario(
        "p-no-repeat",
        title="Очереди не меняются более двух минут при сообщениях каждую секунду: одинаковые подряд очереди не публикуются",
        source="P-NO-REPEAT: две публикации одной станции подряд с одинаковой очередью (поле at не в счёт) — fail")
    Y = T0 + 100
    end = Y + 120
    s.stand("T-01", Y, _at("S1"), until=end)  # занимает S1 в Y
    s.stand("T-02", Y + 5, _at("S1", -20), until=end)  # приехала, S1 занята — ждёт в радиусе
    s.stand("T-21", Y, _at("S3"), until=end)  # занимает S3 в Y
    n = _mark(s)
    s.check(
        id="P-NO-REPEAT:p-no-repeat:no-identical-in-row",
        rules=["P-NO-REPEAT", "P-ON-CHANGE", "OC-OCCUPY", "OC-WAIT", "Q-OCCUPANT"],
        kind="no_repeat", station_uuid="*", after_line=n,
        why=[
            "После Y+5 состав, порядок и времена в очередях S1 ([T-01 занявшая, T-02 ждёт: начало Y+230]) и "
            "S3 ([T-21]) не меняются: все машины стоят, часы «сейчас» идут от сообщений. 115 с по сообщению в "
            "секунду от каждой машины: решение, публикующее очередь на каждое сообщение, повторит её.",
            "Проверка: у каждой станции две подряд идущие публикации с at не позже контрольной точки не должны "
            "нести одинаковые очереди (все поля записей точно, без допуска; поле at не сравнивается) (P-NO-REPEAT).",
        ])
    s.check(
        id="P-ON-CHANGE:p-no-repeat:s1-final",
        rules=["P-ON-CHANGE", "OC-OCCUPY", "OC-WAIT", "Q-OCCUPANT", "Q-START", "Q-FREE", "T-NOW", "T-AT"],
        kind="queue", station_uuid="S1", after_line=n,
        compare={"entry": ["unit_uuid", "eta", "service_start", "free_at", "wait_seconds"]},
        why=[
            "Очередь S1 после всех сообщений: T-01 занимает в Y, free_at Y+230 (Q-OCCUPANT); T-02 ждёт в радиусе, "
            "начало Y+230, free_at Y+460 (OC-WAIT; её eta и ожидание не сравниваются, A-WAITER-ETA). "
            "Проверка гарантирует, что публикации вообще были: решение без публикаций проходило бы P-NO-REPEAT пустым.",
        ])
    return s


SCENARIOS = {
    "r-gain-exact-60": r_gain_exact_60,
    "r-no-gain-below-60": r_no_gain_below_60,
    "r-tie-nearest": r_tie_nearest,
    "r-wait-last-before-us": r_wait_last_before_us,
    "r-once-per-ride": r_once_per_ride,
    "r-stale-telemetry": r_stale_telemetry,
    "r-stale-33": r_stale_33,
    "r-stale-31": r_stale_31,
    "r-no-gain-57": r_no_gain_57,
    "r-move-next-fix": r_move_next_fix,
    "r-eta-recommended": r_eta_recommended,
    "r-next-ride-own": r_next_ride_own,
    "p-on-change": p_on_change,
    "p-no-repeat": p_no_repeat,
}
