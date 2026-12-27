"""Валидатор сценария: соблюдает ли папка правила generator/FORMAT.md и каталога rules/spec.md."""
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path

from .geo import distance_m
from .reference import Model, fill_check, parse_iso

MAX_LATE_S = 60  # IN-FORMAT
MAX_NOW_JUMP_S = 30  # A-FUTURE-TS
RADIUS_M = 50
TRIGGER_M = 1500
# A-THRESHOLD: расстояние отстоит от порога больше чем на 0,5 % его величины
MARGIN = {RADIUS_M: 0.25, TRIGGER_M: 7.5}
SITE_KEYS = {"stations", "unload", "units"}
MSG_KEYS = ["unit_uuid", "ts", "lat", "lon", "speed_kmh"]
CHECK_KINDS = ("queue", "decisions", "no_repeat")


class Problem:
    def __init__(self, code, message):
        self.code = code
        self.message = message

    def __str__(self):
        return "%s: %s" % (self.code, self.message)

    __repr__ = __str__


def _is_num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _parse_iso(s):
    return int(datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp())


def validate_scenario(path, base_site_path=None):
    """Возвращает список Problem; пустой — сценарий в порядке."""
    path = Path(path)
    if base_site_path is None:
        base_site_path = Path(__file__).resolve().parent.parent / "base-site.json"
    probs = []
    add = lambda code, msg: probs.append(Problem(code, "%s: %s" % (path.name, msg)))

    expected = _load_json(path / "expected.json", add, "EXPECTED-FORMAT")
    site = _load_json(path / "site.json", add, "SITE-DIFF")
    if expected is None or site is None:
        return probs

    _check_site(path, expected, site, base_site_path, add)
    _check_expected_shape(path, expected, add)
    msgs = _read_telemetry(path / "telemetry.jsonl", site, add)
    if msgs is None:
        return probs
    accepted = _check_stream(msgs, site, add)
    _check_checkpoints(expected, msgs, accepted, add)
    _check_reference(path, expected, site, add)
    return probs


def _load_json(p, add, code):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        add(code, "%s не читается как JSON: %s" % (p.name, e))
        return None


def _check_site(path, expected, site, base_site_path, add):
    base = json.loads(Path(base_site_path).read_text(encoding="utf-8"))
    if expected.get("site") == "base":
        if site != base:
            diff = sorted(set(site) ^ set(base)) or "значения"
            add("SITE-DIFF", "site.json не совпадает с base-site.json (расхождение: %s); "
                "другая площадка — только с site_override_reason" % (diff,))
        if "site_override_reason" in expected:
            add("SITE-DIFF", "site_override_reason задан при site \"base\"")
    else:
        if not expected.get("site_override_reason"):
            add("SITE-DIFF", "site не \"base\", но нет site_override_reason")
        if not isinstance(site, dict) or set(site) != SITE_KEYS:
            add("SITE-DIFF", "site.json: ключи должны быть ровно %s" % sorted(SITE_KEYS))


def _check_expected_shape(path, expected, add):
    need = {"format", "scenario", "title", "source", "site", "checks"}
    missing = need - set(expected)
    if missing:
        add("EXPECTED-FORMAT", "нет полей %s" % sorted(missing))
    if expected.get("format") != 1:
        add("EXPECTED-FORMAT", "format должен быть 1")
    if expected.get("scenario") != path.name:
        add("EXPECTED-FORMAT", "scenario %r не совпадает с именем папки" % expected.get("scenario"))
    checks = expected.get("checks")
    if not isinstance(checks, list):
        add("EXPECTED-FORMAT", "checks — не список")
        return
    seen = set()
    for i, c in enumerate(checks):
        where = "checks[%d]" % i
        if not isinstance(c, dict):
            add("EXPECTED-FORMAT", "%s — не объект" % where)
            continue
        cid = c.get("id")
        if not isinstance(cid, str) or cid.count(":") < 2 or cid.split(":")[1] != path.name:
            add("EXPECTED-FORMAT", "%s: id должен быть <правило>:%s[:<уточнение>]" % (where, path.name))
        elif cid in seen:
            add("EXPECTED-FORMAT", "%s: повтор id %s" % (where, cid))
        seen.add(cid)
        for k in ("rules", "kind", "after_line", "checkpoint", "why"):
            if k not in c:
                add("EXPECTED-FORMAT", "%s: нет поля %s" % (where, k))
        if isinstance(cid, str) and isinstance(c.get("rules"), list) and cid.split(":")[0] not in c["rules"]:
            add("EXPECTED-FORMAT", "%s: id начинается не с правила из rules" % where)
        if not isinstance(c.get("after_line"), int) or isinstance(c.get("after_line"), bool):
            add("EXPECTED-FORMAT", "%s: after_line — не целое" % where)
        try:
            _parse_iso(c.get("checkpoint"))
        except (TypeError, ValueError):
            add("EXPECTED-FORMAT", "%s: checkpoint — не ISO 8601 UTC вида ...Z" % where)
        kind = c.get("kind")
        if kind == "queue":
            for k in ("station_uuid", "compare", "tolerance_s", "tolerance_why", "expect"):
                if k not in c:
                    add("EXPECTED-FORMAT", "%s: kind queue, нет поля %s" % (where, k))
            e = c.get("expect")
            if isinstance(e, dict):
                if "at" not in e or not isinstance(e.get("queue"), list) or not e["queue"]:
                    add("EXPECTED-FORMAT", "%s: expect.at и непустой expect.queue обязательны" % where)
            elif "expect" in c:
                add("EXPECTED-FORMAT", "%s: expect — не объект" % where)
        elif kind == "decisions":
            if "unit_uuid" not in c or not isinstance(c.get("expect"), list):
                add("EXPECTED-FORMAT", "%s: kind decisions, нужны unit_uuid и expect-список" % where)
            elif c["expect"]:
                for k in ("compare", "tolerance_s", "tolerance_why"):
                    if k not in c:
                        add("EXPECTED-FORMAT", "%s: непустой expect, нет поля %s" % (where, k))
                if any(not isinstance(x, dict) or "unit_uuid" not in x for x in c["expect"]):
                    add("EXPECTED-FORMAT", "%s: в элементах expect обязателен unit_uuid" % where)
        elif kind == "no_repeat":
            if not isinstance(c.get("station_uuid"), str):
                add("EXPECTED-FORMAT", "%s: kind no_repeat, нужна station_uuid (станция или \"*\")" % where)
            for k in ("expect", "compare", "tolerance_s"):
                if k in c:
                    add("EXPECTED-FORMAT", "%s: у kind no_repeat поля %s нет" % (where, k))
        else:
            add("EXPECTED-FORMAT", "%s: kind должен быть один из %s" % (where, CHECK_KINDS))


def _read_telemetry(p, site, add):
    """Список (номер строки, сообщение или None). Битые строки разрешённых видов — None."""
    try:
        raw = p.read_bytes()
        text = raw.decode("utf-8")
    except (OSError, UnicodeDecodeError) as e:
        add("LINE-KIND", "telemetry.jsonl не читается как UTF-8: %s" % e)
        return None
    if text and not text.endswith("\n"):
        add("LINE-KIND", "нет перевода строки в конце файла")
    if "\r" in text:
        add("LINE-KIND", "в файле есть \\r: переводы строк только LF")
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    out = []
    for n, line in enumerate(lines, 1):
        try:
            obj = json.loads(line)
        except ValueError:
            out.append((n, None))  # не разбирается как JSON: разрешённая битая строка
            continue
        ok = (isinstance(obj, dict) and list(obj) == MSG_KEYS
              and isinstance(obj["unit_uuid"], str)
              and isinstance(obj["ts"], int) and not isinstance(obj["ts"], bool)
              and _is_num(obj["lat"]) and _is_num(obj["lon"]) and _is_num(obj["speed_kmh"])
              and -90 <= obj["lat"] <= 90 and -180 <= obj["lon"] <= 180 and obj["speed_kmh"] >= 0)
        if not ok:
            add("LINE-KIND", "строка %d: правильный JSON, но не сообщение telemetry.v1 "
                "(битыми разрешены только строки, не разбирающиеся как JSON)" % n)
            out.append((n, None))
            continue
        if obj["unit_uuid"] not in site["units"]:
            add("UNKNOWN-UNIT", "строка %d: машины %s нет в site.json (A-UNKNOWN-UNIT)" % (n, obj["unit_uuid"]))
        out.append((n, obj))
    return out


def _check_stream(msgs, site, add):
    """Возвращает пару словарей: учтённые сообщения (номер строки -> True) и «сейчас» после каждой строки."""
    stations = {s["station_uuid"]: s for s in site["stations"]}
    unload = site["unload"]
    last = {}
    now = None
    first_seen = set()
    accepted = {}  # номер строки -> True для учтённых сообщений
    now_after = {}  # номер строки -> «сейчас» после неё
    recommended = _recommended_stations(msgs, site)
    for n, m in msgs:
        if m is None:
            now_after[n] = now
            continue
        u, ts = m["unit_uuid"], m["ts"]
        own = stations.get(site["units"].get(u))
        if now is not None and now - ts > MAX_LATE_S:
            add("LATE", "строка %d: %s опоздало на %d с, допустимо не больше %d" % (n, u, now - ts, MAX_LATE_S))
        if own is not None:
            for sid, s in stations.items():
                d = distance_m(m["lat"], m["lon"], s["lat"], s["lon"])
                if sid == recommended.get(n):  # R-MOVE, правило 4: обслуживается здесь; запас у 50 м — как у своей
                    _threshold(add, n, u, "рекомендованной станции %s" % sid, d, (RADIUS_M,))
                elif sid != own["station_uuid"] and d <= RADIUS_M + MARGIN[RADIUS_M]:
                    add("FOREIGN-RADIUS", "строка %d: %s в %.1f м от чужой станции %s (радиус 50 м)" % (n, u, d, sid))
            d_own = distance_m(m["lat"], m["lon"], own["lat"], own["lon"])
            _threshold(add, n, u, "своей станции", d_own, (RADIUS_M, TRIGGER_M))
            if u not in first_seen:
                first_seen.add(u)
                at_station = d_own < RADIUS_M and m["speed_kmh"] < 1
                if not at_station and d_own < TRIGGER_M:
                    add("FIRST-INSIDE", "строка %d: первое сообщение %s не «на станции», но в %.0f м от своей "
                        "станции (ближе 1500 м; A-FIRST-INSIDE)" % (n, u, d_own))
        _threshold(add, n, u, "разгрузки", distance_m(m["lat"], m["lon"], unload["lat"], unload["lon"]), (RADIUS_M,))
        if u not in last or ts > last[u]:  # иначе DD-IGNORE
            last[u] = ts
            if now is None or ts > now:
                if now is not None and ts - now > MAX_NOW_JUMP_S:
                    add("FUTURE-TS", "строка %d: «сейчас» скачет на %d с (%s), допустимо не больше %d (A-FUTURE-TS)"
                        % (n, ts - now, u, MAX_NOW_JUMP_S))
                now = ts
            accepted[n] = True
        now_after[n] = now
    return accepted, now_after


def _recommended_stations(msgs, site):
    """Номер строки -> рекомендованная станция, к которой машина этой строки едет или на которой обслуживается
    (R-MOVE, A-WHICH-STATION). Окно — от строки после расчёта с ответом recommended до выезда из радиуса
    рекомендованной станции после обслуживания; дальше эта станция для машины снова чужая."""
    model = Model(site)
    out = {}
    for n, m in msgs:
        if m is None:
            continue
        unit = model.units.get(m["unit_uuid"])
        if unit is not None and unit.target != unit.own:
            out[n] = unit.target
        try:
            model.feed(json.dumps(m))
        except (ValueError, KeyError, TypeError):
            break  # эталон на таком сценарии не строится: замечание с причиной даст _check_reference
    return out


def _threshold(add, n, u, what, d, thresholds):
    for t in thresholds:
        if abs(d - t) <= MARGIN[t]:
            add("THRESHOLD", "строка %d: %s в %.2f м от %s, порог %d м: нужен запас больше %s м (A-THRESHOLD)"
                % (n, u, d, what, t, MARGIN[t]))


def _check_checkpoints(expected, msgs, state, add):
    accepted, now_after = state
    total = len(msgs)
    by_line = dict(msgs)
    for c in expected.get("checks", []):
        if not isinstance(c, dict) or not isinstance(c.get("after_line"), int):
            continue
        n = c["after_line"]
        cid = c.get("id")
        if not 1 <= n <= total:
            add("CHECKPOINT", "%s: after_line %d вне 1…%d" % (cid, n, total))
            continue
        try:
            t = _parse_iso(c.get("checkpoint"))
        except (TypeError, ValueError):
            continue
        if now_after[n] != t:
            add("CHECKPOINT", "%s: «сейчас» после строки %d — %s, а checkpoint %s" % (
                cid, n, now_after[n], t))
        for k in range(n + 1, total + 1):
            if k in accepted:
                ts = by_line[k]["ts"]
                if ts <= t:
                    add("CHECKPOINT", "%s: первое учтённое сообщение после строки %d (строка %d) имеет ts %d "
                        "не больше checkpoint %d" % (cid, n, k, ts, t))
                break


def _same(a, b):
    """Равенство значений expected.json: время — с точностью до секунды, числа — до 0,01."""
    if isinstance(a, dict) and isinstance(b, dict):
        return set(a) == set(b) and all(_same(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    if isinstance(a, str) and isinstance(b, str):
        try:
            return abs(parse_iso(a) - parse_iso(b)) <= 1
        except ValueError:
            return a == b
    if _is_num(a) and _is_num(b):
        return abs(a - b) <= 0.01
    return a == b and type(a) is type(b)


def _check_reference(path, expected, site, add):
    """Сверка с эталонным расчётом (reference.py): контрольная точка, допуск, ожидаемый ответ,
    состав compare.publication, запас у порогов по времени (A-THRESHOLD), основа приезда (A-ETA-BASE)."""
    checks = expected.get("checks")
    if not isinstance(checks, list):
        return
    try:
        lines = (path / "telemetry.jsonl").read_text(encoding="utf-8").split("\n")
    except (OSError, UnicodeDecodeError):
        return
    if lines and lines[-1] == "":
        lines.pop()
    for c in checks:
        cid = c.get("id") if isinstance(c, dict) else None
        try:
            filled, info = fill_check(site, lines, c)
        except (ValueError, KeyError, TypeError) as e:
            add("REFERENCE", "%s: расчёт не строится: %s" % (cid, e))
            continue
        if filled.get("checkpoint") != c.get("checkpoint"):
            add("REFERENCE", "%s: checkpoint %s, расчёт даёт %s" % (cid, c.get("checkpoint"), filled["checkpoint"]))
        if "tolerance_s" in filled and not _same(c.get("tolerance_s"), filled["tolerance_s"]):
            add("TOLERANCE", "%s: tolerance_s %s, расчёт допуска (A-ROUNDING, A-THRESHOLD) даёт %s"
                % (cid, c.get("tolerance_s"), filled["tolerance_s"]))
        if filled["kind"] == "queue":
            got = (c.get("compare") or {}).get("publication") if isinstance(c.get("compare"), dict) else None
            if got != filled["compare"]["publication"]:
                add("REFERENCE", "%s: compare.publication %s, должно быть %s (at сравнивается, только если последнее "
                    "учтённое сообщение меняет состав или порядок очереди)"
                    % (cid, got, filled["compare"]["publication"]))
        if "expect" in filled and not _same(c.get("expect"), filled["expect"]):
            add("REFERENCE", "%s: expect расходится с расчётом: %s" % (
                cid, json.dumps(filled["expect"], ensure_ascii=False)))
        _check_times(cid, info, add)
        if filled["kind"] == "no_repeat" and not info["repeat_chances"]:
            add("NO-REPEAT-VACUOUS", "%s: ни одно сообщение до контрольной точки не оставляет очередь без изменений: "
                "решение, публикующее на каждое сообщение, этой проверкой не поймано" % cid)


def _gap_ok(gap, tol):
    return abs(gap) > tol and abs(gap) >= 5


def _check_times(cid, info, add):
    """Пороги по времени отстоят на запас (A-THRESHOLD: больше допуска и не меньше 5 с) и основа приезда."""
    for uid, sid, gap in info["gaps"]:
        if not _gap_ok(gap, info["tol"]):
            add("THRESHOLD", "%s: приезд %s к %s отстоит от горизонта 30 мин на %.1f с, нужно больше допуска "
                "%.2f и не меньше 5 с (A-THRESHOLD)" % (cid, uid, sid, gap, info["tol"]))
    for uid in sorted(set(info["base_issues"])):
        add("ETA-BASE", "%s: последнее сообщение %s не с ts = «сейчас», а приезд от него зависит (A-ETA-BASE)"
            % (cid, uid))
    for d in info["decisions"]:
        where = "%s: расчёт %s в строке %d" % (cid, d["unit"], d["line"])
        for uid, sid, gap in d["gaps"]:
            if not _gap_ok(gap, d["tol"]):
                add("THRESHOLD", "%s: приезд %s к %s отстоит от горизонта на %.1f с (A-THRESHOLD)" % (
                    where, uid, sid, gap))
        if d["gain"] is None:
            continue
        if not d["symmetric"] and not _gap_ok(d["gain"] - 60, d["tol"]):
            add("THRESHOLD", "%s: выигрыш %.2f с отстоит от порога 60 с меньше допуска %.2f или меньше 5 с "
                "(A-THRESHOLD)" % (where, d["gain"], d["tol"]))
        waits = {s: (w, raw) for s, w, raw in d["waits"]}
        best_w = waits[d["best"]][0]
        clean_zero = lambda raw_: raw_ is None or raw_ <= -d["tol"]
        for s, (w, raw) in waits.items():
            if s != d["best"] and abs(w - best_w) <= d["tol"] and not (
                    clean_zero(raw) and clean_zero(waits[d["best"]][1])):
                add("TIE", "%s: ожидания у %s и %s различаются на %.2f с, не больше допуска %.2f, и не оба нулевые "
                    "с запасом (A-WAIT-TIE)" % (where, s, d["best"], abs(w - best_w), d["tol"]))


def main(argv):
    root = Path(__file__).resolve().parent.parent / "scenarios"
    dirs = [Path(a) for a in argv] or sorted(p for p in root.iterdir() if p.is_dir())
    bad = 0
    for d in dirs:
        probs = validate_scenario(d)
        for p in probs:
            print(p)
        bad += len(probs)
    print("ошибок: %d" % bad if bad else "сценарии в порядке (%d)" % len(dirs))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
