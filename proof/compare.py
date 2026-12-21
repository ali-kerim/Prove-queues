"""Сравнение выхода решения с expected.json — строго по разделу
«Как сравнивает prove» в generator/FORMAT.md. Только стандартная библиотека."""

import json
import math
import os
from datetime import datetime, timezone

EPS = 1e-6  # запас на сравнение «не позже» (доли секунды при разборе времени)

TIME_FIELDS = {"at", "eta", "service_start", "free_at"}
NUM_FIELDS = {"wait_seconds", "gain_seconds"}


class BadTime(ValueError):
    pass


def parse_time(value):
    """Момент времени как число секунд epoch.

    Любая запись ISO 8601: `Z`, `+00:00`, `+03:00`, доли секунды; время без
    пояса — UTC (A-ISO-FORM). Не строка или не ISO — BadTime.
    """
    if not isinstance(value, str):
        raise BadTime(f"время не строка: {value!r}")
    text = value.strip()
    if text[-1:] in ("z", "Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except (ValueError, OverflowError):
        raise BadTime(f"не ISO 8601: {value!r}") from None


def _read_lines(path):
    """Строки только по \n (завершающий \r срезается). splitlines() режет ещё и по
    U+2028, \x85 и др.: корректная JSON-строка с таким символом внутри значения
    превратилась бы в две «не JSON»."""
    with open(path, encoding="utf-8", newline="\n") as f:
        return [ln[:-1] if ln.endswith("\r") else ln for ln in f.read().split("\n")]


# Предел вложенности записи выхода. Корректная запись — глубина 3 (объект, список очереди, элемент);
# глубже 64 — дефект выхода. Без предела запись чуть мельче стека разборщика проходила json.loads
# и роняла дальше repr/сравнение (RecursionError): все проверки сценария становились «не проверено».
MAX_DEPTH = 64


def _too_deep(obj, limit=MAX_DEPTH):
    """Глубже limit? Обход стеком, без рекурсии."""
    stack = [(obj, 1)]
    while stack:
        v, d = stack.pop()
        if isinstance(v, (dict, list)):
            if d > limit:
                return True
            stack.extend((x, d + 1) for x in (v.values() if isinstance(v, dict) else v))
    return False


def read_jsonl(path):
    """(записи, ошибки). Нет файла — пусто (A-EMPTY-FILE). Пустые строки пропускаются."""
    records, errors = [], []
    try:
        lines = _read_lines(path)
    except FileNotFoundError:
        return records, errors
    except (OSError, UnicodeDecodeError) as e:
        return records, [f"файл {path} не читается: {e}"]
    for n, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            errors.append(f"строка {n} не JSON: {line[:80]!r}")
            continue
        except RecursionError:
            # Вложенность сверх стека разборщика ([[[…]]] глубиной 100 000): это дефект выхода решения,
            # а не ошибка prove; иначе одна такая строка снимала бы все сценарии в «не проверено».
            errors.append(f"строка {n}: слишком глубокая вложенность JSON: {line[:80]!r}")
            continue
        if not isinstance(obj, dict):
            errors.append(f"строка {n} не объект JSON: {line[:80]!r}")
            continue
        if _too_deep(obj):
            errors.append(f"строка {n}: слишком глубокая вложенность JSON (больше {MAX_DEPTH}): {line[:80]!r}")
            continue
        records.append(obj)
    return records, errors


def _show(v):
    return json.dumps(v, ensure_ascii=False)


def values_diff(field, exp, got, tol):
    """None, если значения совпали, иначе описание расхождения.

    null совпадает только с null. Отсутствие поля в выходе ловит _dict_diff (оно не то же, что null)."""
    if exp is None or got is None:
        if exp is None and got is None:
            return None
        return f"{field}: ожидали {_show(exp)}, получили {_show(got)}"
    if field in TIME_FIELDS:
        try:
            e = parse_time(exp)
        except BadTime:
            return f"{field}: ожидаемое время {_show(exp)} не разобрать (ошибка сценария)"
        try:
            g = parse_time(got)
        except BadTime as err:
            return f"{field}: ожидали {_show(exp)}, получили {_show(got)} ({err})"
        if abs(e - g) <= tol + EPS:
            return None
        return f"{field}: ожидали {_show(exp)}, получили {_show(got)} (разница {abs(e - g):.2f} с > допуск {tol} с)"
    if field in NUM_FIELDS:
        try:
            ok = (isinstance(got, (int, float)) and not isinstance(got, bool)
                  and abs(float(exp) - float(got)) <= tol + EPS)
        except (OverflowError, ValueError, TypeError):  # напр. 10**400 в выходе решения
            ok = False
        if ok:
            return None
        return f"{field}: ожидали {_show(exp)} (допуск {tol} с), получили {_show(got)}"
    if exp == got and type(exp) is type(got):
        return None
    return f"{field}: ожидали {_show(exp)}, получили {_show(got)}"


def _dict_diff(fields, exp, got, tol, skip=(), exact=()):
    """exact — поля, которые сравниваются без допуска (at решения: T-AT; у занявшей станцию — момент
    занятия и ожидание 0). Поле, которое есть в ожидаемом (даже null), должно быть и в выходе (OUT-FIELDS)."""
    diffs = []
    for f in fields:
        if f in skip:
            continue
        if f in exp and f not in got:
            diffs.append(f"{f}: поля нет в выходе, ожидали {_show(exp[f])} (OUT-FIELDS)")
            continue
        d = values_diff(f, exp.get(f), got.get(f), 0 if f in exact else tol)
        if d:
            diffs.append(d)
    return diffs


def _at_ok(rec, limit):
    """at записи разобрана и не позже limit."""
    try:
        return parse_time(rec.get("at")) <= limit + EPS
    except BadTime:
        return False


def _upto(records, checkpoint):
    return [r for r in records if _at_ok(r, checkpoint)]


WAIT_RELATION_TOL_S = 2  # три числа, каждое могли отбросить или округлить до секунды: расхождение строго < 2 с


def _wait_relation(entry):
    """Q-WAIT внутри записи выхода: wait_seconds = service_start − eta. Не зависит от формулы расстояния
    и от прочтения A-WAITER-ETA (у ждущей ожидание считается от её же eta). Нет eta (null) — не проверяем."""
    eta, start, wait = entry.get("eta"), entry.get("service_start"), entry.get("wait_seconds")
    if eta is None or not isinstance(wait, (int, float)) or isinstance(wait, bool):
        return None
    try:
        diff = parse_time(start) - parse_time(eta)
        off = abs(float(wait) - diff)
    except (BadTime, OverflowError, ValueError, TypeError):
        return None  # битое время или число ловит сравнение с ожидаемым
    if off < WAIT_RELATION_TOL_S + EPS:
        return None
    return (f"wait_seconds {_show(wait)} не равно service_start − eta = {diff:.2f} с "
            f"(разница {off:.2f} с, допуск {WAIT_RELATION_TOL_S} с; Q-WAIT)")


def check_queue(spec, queue_pubs):
    """(status, detail) проверки kind=queue."""
    tol = spec.get("tolerance_s", 0)
    cp = parse_time(spec["checkpoint"])
    st = spec["station_uuid"]
    mine = [r for r in queue_pubs if r.get("station_uuid") == st]
    cand = _upto(mine, cp)
    if not cand:
        return "fail", (f"нет публикации queue.v1 станции {st} с at не позже {spec['checkpoint']}"
                        f" (всего публикаций станции: {len(mine)})")
    last = cand[-1]
    exp = spec["expect"]
    diffs = []
    pub_fields = spec.get("compare", {}).get("publication", [])
    diffs += _dict_diff(pub_fields, exp, last, tol)
    eq, gq = exp.get("queue", []), last.get("queue")
    if not isinstance(gq, list):
        diffs.append(f"queue: ожидали список из {len(eq)} записей, получили {_show(gq)}")
    elif len(eq) != len(gq):
        diffs.append(f"длина очереди: ожидали {len(eq)} "
                     f"({', '.join(str(e.get('unit_uuid')) for e in eq)}), получили {len(gq)} "
                     f"({', '.join(str(g.get('unit_uuid')) if isinstance(g, dict) else '?' for g in gq)})")
    else:
        fields = spec.get("compare", {}).get("entry", [])
        for i, (e, g) in enumerate(zip(eq, gq)):
            if not isinstance(g, dict):
                diffs.append(f"queue[{i}]: ожидали объект, получили {_show(g)}")
                continue
            for d in _dict_diff(fields, e, g, tol, skip=e.get("skip", ()), exact=e.get("exact", ())):
                diffs.append(f"queue[{i}] ({e.get('unit_uuid')}) {d}")
            if "wait_seconds" in fields:
                d = _wait_relation(g)
                if d:
                    diffs.append(f"queue[{i}] ({e.get('unit_uuid')}) {d}")
    if diffs:
        return "fail", (f"очередь {st} на {spec['checkpoint']}: " + "; ".join(diffs))
    return "pass", f"очередь {st} на {spec['checkpoint']} совпала ({len(eq)} записей, допуск {tol} с)"


def check_decisions(spec, decision_pubs):
    tol = spec.get("tolerance_s", 0)
    cp = parse_time(spec["checkpoint"])
    want = spec.get("expect", [])
    uid = spec.get("unit_uuid", "*")
    got_all = _upto(decision_pubs, cp)
    if uid != "*":
        got_all = [r for r in got_all if r.get("unit_uuid") == uid]
    units = []
    for r in want + got_all:
        u = r.get("unit_uuid")
        if u not in units:
            units.append(u)
    diffs = []
    for u in units:
        e_list = [r for r in want if r.get("unit_uuid") == u]
        g_list = [r for r in got_all if r.get("unit_uuid") == u]
        if len(e_list) != len(g_list):
            diffs.append(f"{u}: ожидали {len(e_list)} публикаций decision.v1, получили {len(g_list)}"
                         + (f" ({_show(g_list)})" if g_list else ""))
            continue
        for i, (e, g) in enumerate(zip(e_list, g_list)):
            fields = spec.get("compare") or [k for k in e if k != "unit_uuid"]
            for d in _dict_diff(fields, e, g, tol, exact=("at",)):
                diffs.append(f"{u}[{i}] {d}")
    if diffs:
        return "fail", f"decision.v1 до {spec['checkpoint']}: " + "; ".join(diffs)
    return "pass", f"decision.v1 до {spec['checkpoint']} совпали ({len(want)} публикаций)"


def _exact_entry(entry):
    """Запись очереди для точного сравнения: моменты — как моменты (A-ISO-FORM), остальное как есть."""
    if not isinstance(entry, dict):
        return entry
    out = {}
    for k, v in entry.items():
        if k in TIME_FIELDS and v is not None:
            try:
                v = ("time", parse_time(v))
            except BadTime:
                v = ("raw", v)
        out[k] = v
    return out


def check_no_repeat(spec, queue_pubs):
    """(status, detail) проверки kind=no_repeat (P-NO-REPEAT): две подряд идущие публикации станции
    с at не позже контрольной точки не должны нести одинаковую очередь. Сравнение точное, без допуска:
    все поля всех записей совпадают, моменты — как моменты; поле at публикации не в счёт."""
    cp = parse_time(spec["checkpoint"])
    sid = spec["station_uuid"]
    pubs = _upto(queue_pubs, cp)
    stations = [r.get("station_uuid") for r in pubs] if sid == "*" else [sid]
    seen = []
    for s in stations:
        if s not in seen:
            seen.append(s)
    repeats, total = [], 0
    for s in seen:
        mine = [r for r in pubs if r.get("station_uuid") == s]
        total += len(mine)
        for i in range(1, len(mine)):
            a, b = mine[i - 1].get("queue"), mine[i].get("queue")
            if isinstance(a, list) and isinstance(b, list):
                same = [_exact_entry(x) for x in a] == [_exact_entry(x) for x in b]
            else:
                same = a == b
            if same:
                repeats.append(f"{s}: публикации {i} и {i + 1} (at {mine[i - 1].get('at')} и {mine[i].get('at')}) "
                               f"с одинаковой очередью {_show(b)}")
    if repeats:
        return "fail", "одинаковые подряд очереди не публикуются: " + "; ".join(repeats[:3]) + (
            f" (и ещё {len(repeats) - 3})" if len(repeats) > 3 else "")
    return "pass", f"повторов нет: {total} публикаций queue.v1 до {spec['checkpoint']}"


def max_input_ts(telemetry_path):
    """Наибольший числовой ts во входе; None, если нет ни одного."""
    best = None
    # Берём все строки входа, а не только «учтённые»: игнорируемое сообщение (DD-IGNORE)
    # имеет ts не больше последнего учтённого ts той же машины, поэтому максимум по всем
    # строкам совпадает с максимумом по учтённым (неизвестные машины и невалидные строки
    # валидатор сценария запрещает).
    try:
        lines = _read_lines(telemetry_path)
    except (OSError, UnicodeDecodeError):
        return None
    for line in lines:
        try:
            ts = json.loads(line).get("ts")
        except (ValueError, AttributeError):
            continue
        if isinstance(ts, (int, float)) and not isinstance(ts, bool):
            best = ts if best is None else max(best, ts)
    return best


def check_at_within_input(scenario, max_ts, queue_pubs, decision_pubs, read_errors):
    """T-AT:<сценарий>:at-within-input — общая проверка каждого сценария."""
    cid = f"T-AT:{scenario}:at-within-input"
    if read_errors:
        return cid, "fail", "выход не разобран: " + "; ".join(read_errors[:5])
    if max_ts is None:
        return cid, "pass", "во входе нет сообщений с ts: проверять нечего"
    bad = []
    for topic, pubs in (("queue.v1", queue_pubs), ("decision.v1", decision_pubs)):
        for n, r in enumerate(pubs, 1):
            try:
                at = parse_time(r.get("at"))
            except BadTime as e:
                bad.append(f"{topic} #{n}: at: {e}")
                continue
            if at > max_ts + EPS:
                bad.append(f"{topic} #{n}: at {r.get('at')} позже наибольшего ts входа "
                           f"({datetime.fromtimestamp(max_ts, timezone.utc).isoformat()})")
    if bad:
        return cid, "fail", "at публикации не может быть позже наибольшего ts входа: " + "; ".join(bad[:5]) + (
            f" (и ещё {len(bad) - 5})" if len(bad) > 5 else "")
    return cid, "pass", "at всех публикаций не позже наибольшего ts входа"


NO_OVERLAP_TOL_S = 1  # запись времени целыми секундами (A-ISO-FORM): расхождение в 1 с — округление
RADIUS_M = 50  # ST-AT / OC-FREE-EXIT


def _distance_m(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * 6371000.0 * math.asin(math.sqrt(a))


def _exit_times(telemetry_path, stations):
    """{(машина, станция): [ts принятых сообщений вне радиуса станции]} по входу; нужен «наблюдаемый выход».
    Принято только сообщение с ts строго больше прежнего принятого той же машины (DD-IGNORE):
    повтор того же ts и старое сообщение игнорируются и выходом не считаются."""
    out, last_ts = {}, {}
    try:
        with open(telemetry_path, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        return out
    for line in lines:
        try:
            m = json.loads(line)
            uid, ts, lat, lon = m["unit_uuid"], m["ts"], m["lat"], m["lon"]
            # unit_uuid — строка; список/словарь/число не идентификатор машины, такую запись пропускаем
            if not isinstance(uid, str):
                continue
            if isinstance(ts, bool) or not all(isinstance(x, (int, float)) for x in (ts, lat, lon)):
                continue
        except (ValueError, KeyError, TypeError):
            continue
        if uid in last_ts and ts <= last_ts[uid]:
            continue
        last_ts[uid] = ts
        for sid, (slat, slon) in stations.items():
            if _distance_m(lat, lon, slat, slon) >= RADIUS_M:
                out.setdefault((uid, sid), []).append(ts)
    return out


def _stations(site_path):
    try:
        with open(site_path, encoding="utf-8") as f:
            return {s["station_uuid"]: (float(s["lat"]), float(s["lon"])) for s in json.load(f)["stations"]}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def check_no_overlap(scenario, queue_pubs, read_errors, telemetry_path=None):
    """Q-START:<сценарий>:no-overlap — общая проверка каждого сценария: начало обслуживания
    не раньше освобождения станции (ТЗ: `service_start` — приезд либо освобождение станции,
    если оно позже). Не зависит от контрольных точек, смотрит каждую публикацию очереди.
    1) внутри публикации: старт следующей записи не раньше `free_at` предыдущей;
    2) при смене машины во главе очереди: старт новой не раньше наблюдаемого выхода прежней
       из радиуса 50 м (по входу) или её `free_at`, смотря что раньше. Прежняя к этому времени
       уже могла переехать в конец очереди, поэтому по одной публикации это не видно."""
    cid = f"Q-START:{scenario}:no-overlap"
    if read_errors:
        return cid, "fail", "выход не разобран: " + "; ".join(read_errors[:5])
    tol = NO_OVERLAP_TOL_S + EPS
    bad = []

    def t(v):
        try:
            return parse_time(v)
        except BadTime:
            return None  # битое время ловят сравнения с ожидаемым

    for n, pub in enumerate(queue_pubs, 1):
        queue = pub.get("queue")
        if not isinstance(queue, list):
            continue
        for a, b in zip(queue, queue[1:]):
            if not (isinstance(a, dict) and isinstance(b, dict)):
                continue
            free_a, start_b = t(a.get("free_at")), t(b.get("service_start"))
            if free_a is not None and start_b is not None and start_b < free_a - tol:
                bad.append(f"queue.v1 #{n} ({pub.get('station_uuid')} на {pub.get('at')}): "
                           f"{b.get('unit_uuid')} начинает {b.get('service_start')}, "
                           f"а {a.get('unit_uuid')} освобождает станцию только {a.get('free_at')}")

    stations = _stations(os.path.join(os.path.dirname(telemetry_path), "site.json")) if telemetry_path else {}
    if stations:
        outside = _exit_times(telemetry_path, stations)
        last_head = {}
        for n, pub in enumerate(queue_pubs, 1):
            sid, queue = pub.get("station_uuid"), pub.get("queue")
            if not isinstance(queue, list):
                continue
            head = queue[0] if queue and isinstance(queue[0], dict) else None
            if not isinstance(sid, str) or (head and not isinstance(head.get("unit_uuid"), str)):
                # Идентификатор не строка: сравнивать эту публикацию нечем. Это формат выхода
                # решения (fail), а не сбой prove; остальные проверки сценария не теряются.
                field = "station_uuid" if not isinstance(sid, str) else "queue[0].unit_uuid"
                bad.append(f"queue.v1 #{n}: поле {field} не строка: "
                           f"{json.dumps(pub.get('station_uuid') if field == 'station_uuid' else head.get('unit_uuid'), ensure_ascii=False)}")
                continue
            prev = last_head.get(sid)
            last_head[sid] = head
            if not (prev and head and prev.get("eta") is None and prev.get("unit_uuid") != head.get("unit_uuid")):
                continue
            begin, free, new_start = t(prev.get("service_start")), t(prev.get("free_at")), t(head.get("service_start"))
            if begin is None or free is None or new_start is None:
                continue
            at = t(pub.get("at"))
            exits = [x for x in outside.get((prev.get("unit_uuid"), sid), [])
                     if x > begin and (at is None or x <= at + EPS)]  # решение знало только о сообщениях до at
            free_by = min([free, *exits])  # exits: сообщения вне радиуса после занятия; берём ближайшее к free
            if new_start < free_by - tol:
                bad.append(f"queue.v1 #{n} ({sid} на {pub.get('at')}): {head.get('unit_uuid')} начинает "
                           f"{head.get('service_start')}, а {prev.get('unit_uuid')} освободила станцию только в "
                           f"{datetime.fromtimestamp(free_by, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}")
    if bad:
        return cid, "fail", ("начало обслуживания не может быть раньше освобождения станции прежней "
                             "машиной: " + "; ".join(bad[:3]) + (f" (и ещё {len(bad) - 3})" if len(bad) > 3 else ""))
    return cid, "pass", "начало обслуживания нигде не раньше освобождения станции прежней машиной"


class CompareError(RuntimeError):
    """Сбой отдельных проверок сценария (ошибка сценария или prove, не решения).
    done — результаты проверок, которые отработали; failed — [(id, текст ошибки)]."""

    def __init__(self, done, failed):
        super().__init__("; ".join(f"{i}: {e}" for i, e in failed))
        self.done, self.failed = done, failed


def compare_scenario(expected, telemetry_path, workdir):
    """Список проверок [(id, status, detail)] по выходу в workdir.

    Сбой одной проверки не стирает результаты остальных: уже найденные fail сохраняются,
    а сбойные проверки возвращаются через CompareError (runner помечает их «не проверено»)."""
    scenario = expected["scenario"]
    queue_pubs, e1 = read_jsonl(f"{workdir}/queue.v1.jsonl")
    decision_pubs, e2 = read_jsonl(f"{workdir}/decision.v1.jsonl")
    errors = [f"queue.v1.jsonl: {e}" for e in e1] + [f"decision.v1.jsonl: {e}" for e in e2]
    out, failed = [], []

    def attempt(cid, fn):
        try:
            out.append(fn())
        except Exception as e:  # noqa: BLE001  ошибка сценария или кода prove, не решения
            failed.append((cid, f"{type(e).__name__}: {e}"))

    for spec in expected["checks"]:
        def one(spec=spec):
            if errors:
                status, detail = "fail", "выход не разобран: " + "; ".join(errors[:3])
            elif spec["kind"] == "queue":
                status, detail = check_queue(spec, queue_pubs)
            elif spec["kind"] == "decisions":
                status, detail = check_decisions(spec, decision_pubs)
            elif spec["kind"] == "no_repeat":
                status, detail = check_no_repeat(spec, queue_pubs)
            else:
                raise ValueError(f"неизвестный kind {spec['kind']!r}")
            return spec["id"], status, detail
        attempt(spec.get("id"), one)
    attempt(f"T-AT:{scenario}:at-within-input",
            lambda: check_at_within_input(scenario, max_input_ts(telemetry_path),
                                          queue_pubs, decision_pubs, errors))
    attempt(f"Q-START:{scenario}:no-overlap",
            lambda: check_no_overlap(scenario, queue_pubs, errors, telemetry_path))
    if failed:
        raise CompareError(out, failed)
    return out
