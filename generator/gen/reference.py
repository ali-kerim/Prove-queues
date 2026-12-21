"""Эталонный расчёт ожидаемого выхода: модель правил ТЗ, независимая от решения.

По `site.json` и строкам `telemetry.jsonl` считает, что корректное решение опубликует к контрольной
точке: очередь станции (`queue.v1`) и рекомендации (`decision.v1`). Берёт только однозначные правила;
спорные места каталога `rules/spec.md` обходятся данными сценария (см. generator/FORMAT.md).

Только стандартная библиотека. Часы компьютера и случайность не используются: «сейчас» — наибольший
`ts` среди учтённых сообщений.

Основные точки входа:
- `Model(site)` + `feed(строка)` — построчная обработка входа;
- `fill_check(site, lines, spec)` — достроить проверку `expected.json` (контрольная точка, допуск,
  ожидаемый ответ) по её описанию.
"""
import json
import math
import sys
from datetime import datetime, timezone

from .geo import distance_m, tolerance_s

SERVICE_S = 230  # K-SERVICE: обслуживание 200 с + манёвр 30 с
SPEED_MS = 10.0  # K-SPEED: 36 км/ч
RADIUS_M = 50  # K-RADIUS
STILL_KMH = 1.0  # K-STILL
DECISION_M = 1500  # K-DECISION
HORIZON_S = 1800  # K-HORIZON
FRESH_S = 30  # K-FRESH
MIN_GAIN_S = 60  # K-GAIN
GAIN_EPS_S = 1e-6  # выигрыш ровно 60 с у симметричной машины может выйти 59,9999999 из-за плавающей точки
SYMMETRIC_M = 0.1  # «строго посередине» (A-THRESHOLD): разница расстояний не больше 10 см
EXACT_GAIN_TOL_S = 1  # выигрыш, не зависящий от формулы расстояния: остаётся только округление до секунды
# У занявшей станцию ожидание ровно 0 (Q-OCCUPANT) при любом прочтении. Момент занятия точным не делаем:
# при передаче станции решение вправе взять момент освобождения, а не следующее сообщение ждущей (A-WHO-OCCUPIES).
OCC_EXACT = ["wait_seconds"]
ENTRY_FIELDS = ["unit_uuid", "eta", "service_start", "free_at", "wait_seconds"]


def iso(t):
    """Момент (секунды epoch) -> ISO 8601 UTC, секунды округляются до целых."""
    return datetime.fromtimestamp(int(math.floor(t + 0.5)), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(s):
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()


def _num(x):
    r = round(x, 2)
    return int(r) if r == int(r) else r


def _parse_msg(text):
    """Сообщение telemetry.v1 или None для битой строки (не JSON или не сообщение)."""
    try:
        m = json.loads(text)
    except ValueError:
        return None
    if not isinstance(m, dict):
        return None
    try:
        if (isinstance(m["unit_uuid"], str) and isinstance(m["ts"], int) and not isinstance(m["ts"], bool)
                and all(isinstance(m[k], (int, float)) and not isinstance(m[k], bool) and math.isfinite(m[k])
                        for k in ("lat", "lon", "speed_kmh"))):
            return m
    except KeyError:
        pass
    return None


class _Unit:
    def __init__(self, own):
        self.own = own  # закреплённая станция
        self.target = own  # станция текущего заезда (после рекомендации — рекомендованная)
        self.phase = "to_station"  # ST-TO / ST-UNLOAD: "to_station" или "to_unload"
        self.mode = "move"  # "move", "waiting" (в радиусе занятой станции), "occupant"
        self.ts = None
        self.lat = self.lon = None
        self.entered = None  # момент входа в радиус станции (OC-WAIT)
        self.rec = True  # рекомендация в этом заезде ещё не считалась (R-ONCE)
        self.seen_unload = False  # была в радиусе разгрузки


class Model:
    """Состояние сервиса после обработки строк входа по порядку."""

    def __init__(self, site):
        self.stations = {s["station_uuid"]: s for s in site["stations"]}
        self.unload = site["unload"]
        self.own = dict(site["units"])
        self.units = {}
        # станция -> (машина, момент занятия, передача): передача — машина ждала в радиусе и заняла станцию после
        # освобождения; момент занятия тогда зависит от прочтения (A-WHO-OCCUPIES)
        self.occupant = {sid: None for sid in self.stations}
        self.freed = {sid: None for sid in self.stations}  # станция -> момент последнего освобождения (OC-FREE-EXIT)
        self.now = None
        self.lines = 0
        self.now_after = []  # «сейчас» после каждой строки (None — до первого учтённого сообщения)
        self.decisions = []  # публикации decision.v1 с пояснениями для проверок
        self.snap = {sid: [] for sid in self.stations}  # состав очереди после последнего учтённого сообщения
        self.changed = {sid: False for sid in self.stations}  # последнее учтённое сообщение изменило состав/порядок
        self.snap_full = {sid: [] for sid in self.stations}  # очередь с точностью до секунды после последнего сообщения
        self.repeat_chances = {sid: 0 for sid in self.stations}  # учтённых сообщений, после которых очередь не изменилась
        lons = {p["lon"] for p in list(self.stations.values()) + [self.unload]}
        self._meridian = lons.pop() if len(lons) == 1 else None
        self.off_meridian = self._meridian is None  # во входе есть точка не на меридиане станций (A-ROUNDING)

    # --- вход ---
    def feed(self, text):
        """Обрабатывает строку входа; True, если сообщение учтено."""
        self.lines += 1
        msg = _parse_msg(text)
        accepted = msg is not None and msg["unit_uuid"] in self.own and self._accept(msg)
        self.now_after.append(self.now)
        return accepted

    def _accept(self, msg):
        uid, ts = msg["unit_uuid"], msg["ts"]
        u = self.units.get(uid)
        if u is not None and ts <= u.ts:  # DD-IGNORE
            return False
        first = u is None
        if first:
            u = self.units[uid] = _Unit(self.own[uid])
        u.ts, u.lat, u.lon = ts, msg["lat"], msg["lon"]
        if msg["lon"] != self._meridian:
            self.off_meridian = True
        if self.now is None or ts > self.now:  # T-NOW: только растёт
            self.now = ts
        self._step(uid, u, msg["speed_kmh"])
        for sid in self.stations:
            ids = [e["unit"] for e in self.entries(sid)]
            self.changed[sid] = ids != self.snap[sid]
            self.snap[sid] = ids
            full = [_entry_key(e) for e in self.entries(sid)]
            if full and full == self.snap_full[sid]:
                self.repeat_chances[sid] += 1  # здесь решение, публикующее на каждое сообщение, повторит очередь
            self.snap_full[sid] = full
        return True

    def _dist(self, u, p):
        return distance_m(u.lat, u.lon, p["lat"], p["lon"])

    def _step(self, uid, u, speed):
        d_t = self._dist(u, self.stations[u.target])
        at = d_t < RADIUS_M and speed < STILL_KMH  # ST-AT
        if u.mode == "occupant":
            if d_t >= RADIUS_M:  # OC-FREE-EXIT; ST-UNLOAD
                occ = self.occupant[u.target]
                if occ is not None and occ[0] == uid:
                    self.occupant[u.target] = None
                    self.freed[u.target] = min(occ[1] + SERVICE_S, u.ts)  # Q-START: не раньше освобождения
                u.mode, u.phase, u.target, u.seen_unload = "move", "to_unload", u.own, False
            return
        if u.mode == "waiting":
            if at:
                self._occupy(uid, u)
            elif d_t >= RADIUS_M:
                u.mode, u.entered = "move", None
            return
        if u.phase == "to_unload":
            if self._dist(u, self.unload) < RADIUS_M:
                u.seen_unload = True
            elif u.seen_unload:  # вышла из радиуса разгрузки: ST-TO
                u.phase, u.seen_unload = "to_station", False
            return
        if d_t < RADIUS_M and u.entered is None:
            u.entered = u.ts
        if at:
            self._occupy(uid, u)
        elif u.rec and self._dist(u, self.stations[u.own]) < DECISION_M:  # R-TRIGGER
            self._decide(uid, u)

    def _occupy(self, uid, u):
        occ = self.occupant[u.target]
        if occ is None or u.ts >= occ[1] + SERVICE_S:  # OC-OCCUPY (станция свободна, в том числе OC-FREE-230)
            self.occupant[u.target] = (uid, u.ts, u.mode == "waiting")
            u.mode, u.rec, u.entered = "occupant", True, None
        else:  # OC-WAIT
            u.mode = "waiting"
            if u.entered is None:
                u.entered = u.ts

    # --- очередь ---
    def entries(self, sid, exclude=None, gaps=None):
        """Очередь станции «сейчас»: список записей по порядку. `gaps` — список, в который кладутся
        (машина, станция, eta − (сейчас + горизонт)) для машин, чей приезд считается по расстоянию."""
        now = self.now
        occ = self.occupant[sid]
        movers = []
        for uid, u in self.units.items():
            if uid == exclude or u.target != sid or u.mode == "occupant":
                continue
            if u.mode == "waiting":
                eta, kind, travel = u.entered, "wait", 0.0
            else:
                d_s = self._dist(u, self.stations[sid])
                if u.phase == "to_unload":
                    travel = (self._dist(u, self.unload) + distance_m(
                        self.unload["lat"], self.unload["lon"], self.stations[sid]["lat"],
                        self.stations[sid]["lon"])) / SPEED_MS
                    kind = "unload"
                else:
                    travel, kind = d_s / SPEED_MS, "move"
                eta = u.ts + travel
            if now - u.ts > FRESH_S:  # Q-STALE
                continue
            if kind != "wait":
                if gaps is not None:
                    gaps.append((uid, sid, eta - (now + HORIZON_S)))
                if eta > now + HORIZON_S:  # Q-HORIZON
                    continue
            movers.append({"unit": uid, "kind": kind, "eta": eta, "travel": travel, "ts": u.ts})
        movers.sort(key=lambda e: (e["eta"], e["unit"]))
        out = []
        prev_free = self.freed[sid] if occ is None else None  # станцию освободили: старт не раньше этого
        if occ is not None and occ[0] != exclude:
            release = occ[1] + SERVICE_S
            prev_free = release
            if release > now:  # Q-OCCUPANT; Q-STALE-OCC: устареванию не подвержена
                out.append({"unit": occ[0], "kind": "occ", "eta": None, "start": occ[1], "free": release,
                            "wait": 0.0, "travel": 0.0, "ts": self.units[occ[0]].ts, "handover": occ[2]})
        for e in movers:  # Q-ORDER, Q-START, Q-FREE, Q-WAIT
            start = e["eta"] if prev_free is None else max(e["eta"], prev_free)
            e["start"], e["free"], e["wait"] = start, start + SERVICE_S, start - e["eta"]
            prev_free = e["free"]
            out.append(e)
        return out

    # --- рекомендация ---
    def _decide(self, uid, u):
        now = self.now
        info = {"line": self.lines, "unit": uid, "now": now, "tol": None, "gain": None, "symmetric": False,
                "waits": [], "gaps": [], "base_issues": [], "deps": []}
        if now - u.ts > FRESH_S:  # R-STALE
            rec = {"unit_uuid": uid, "at": iso(now), "result": "rejected", "reason": "stale_telemetry"}
            u.rec = False
            info["tol"] = tolerance_s(0, self.off_meridian)
            self.decisions.append({"record": rec, "info": info})
            return
        own = u.own
        cand = {}
        for sid, st in self.stations.items():
            d = self._dist(u, st)
            arrival = u.ts + d / SPEED_MS
            ent = self.entries(sid, exclude=uid, gaps=info["gaps"])
            prior = [e for e in ent if e["eta"] is None or e["eta"] < arrival]
            raw = prior[-1]["free"] - arrival if prior else None  # R-WAIT
            cand[sid] = {"wait": max(0.0, raw) if raw is not None else 0.0, "raw": raw, "d": d}
            info["deps"].append((uid, d / SPEED_MS))
            for e in prior:
                info["deps"].append((e["unit"], e["travel"]))
                if e["kind"] != "occ" and e["kind"] != "wait" and e["ts"] != now:
                    info["base_issues"].append(e["unit"])
        if u.ts != now:
            info["base_issues"].append(uid)
        best = min(cand, key=lambda s: (round(cand[s]["wait"], 6), s != own, cand[s]["d"]))  # R-CHOOSE
        gain = cand[own]["wait"] - cand[best]["wait"]
        info["gain"] = gain
        info["waits"] = [(s, c["wait"], c["raw"]) for s, c in cand.items()]
        info["best"] = best
        info["symmetric"] = best != own and abs(cand[own]["d"] - cand[best]["d"]) <= SYMMETRIC_M
        # A-THRESHOLD: машина строго посередине, у обеих станций ожидание — по занявшим станцию машинам и
        # больше нуля с запасом. Тогда выигрыш — разность их free_at (целые ts + 230) при любой формуле.
        # Занявшая при передаче станции не годится: её момент занятия — спорное место A-WHO-OCCUPIES.
        info["exact_gain"] = info["symmetric"] and all(
            cand[s]["raw"] is not None and cand[s]["raw"] > tolerance_s(cand[s]["d"] / SPEED_MS, self.off_meridian)
            and all(e["kind"] == "occ" and not e["handover"] for e in self.entries(s, exclude=uid)
                    if e["eta"] is None or e["eta"] < u.ts + cand[s]["d"] / SPEED_MS)
            for s in (own, best))
        info["tol"] = tolerance_s(max(t for _, t in info["deps"]), self.off_meridian)
        u.rec = False
        if gain >= MIN_GAIN_S - GAIN_EPS_S and best != own:  # R-GAIN
            rec = {"unit_uuid": uid, "at": iso(now), "result": "recommended", "from_station": own,
                   "to_station": best, "gain_seconds": _num(gain)}
            u.target = best  # R-MOVE
        else:
            rec = {"unit_uuid": uid, "at": iso(now), "result": "rejected", "reason": "no_gain"}
        self.decisions.append({"record": rec, "info": info})


def run(site, lines, n=None):
    """Модель после обработки первых n строк (по умолчанию всех)."""
    m = Model(site)
    for text in lines[:n]:
        m.feed(text)
    return m


def _entry_out(e):
    out = {"unit_uuid": e["unit"], "eta": None if e["eta"] is None else iso(e["eta"]),
           "service_start": iso(e["start"]), "free_at": iso(e["free"]), "wait_seconds": _num(e["wait"])}
    if e["kind"] == "wait":  # A-WAITER-ETA: eta и wait_seconds ждущей в радиусе не сравниваются
        out["skip"] = ["eta", "wait_seconds"]
    if e["kind"] == "occ":  # Q-OCCUPANT: wait_seconds = 0 точно
        out["exact"] = list(OCC_EXACT)
    return out


def _entry_key(e):
    """Запись очереди с точностью до секунды (как в публикации)."""
    return (e["unit"], None if e["eta"] is None else iso(e["eta"]), iso(e["start"]), iso(e["free"]),
            _num(e["wait"]))


def _tolerance(deps, off_meridian=False):
    """Допуск и объяснение по списку (машина, время в пути, с)."""
    if not deps:
        return tolerance_s(0), "2 с: от машин с расчётом по расстоянию поля не зависят (A-ROUNDING)"
    unit, t = max(deps, key=lambda d: d[1])
    tol = tolerance_s(t, off_meridian)
    if t == 0:
        return tol, "2 с: от машин с расчётом по расстоянию поля не зависят (A-ROUNDING)"
    share = ("0,5 %% (во входе есть точки не на меридиане станций: вдоль параллели формулы расходятся "
             "сильнее, A-ROUNDING)" if off_meridian else "0,2 %%")
    return tol, (("2 с + " + share + " × %g с: наибольшее время в пути среди машин, от которых зависят поля, "
                  "— у %s (%g м / 10 м/с)") % (round(t, 2), unit, round(t * SPEED_MS, 1)))


SPEC_KEYS = {"id", "rules", "kind", "station_uuid", "unit_uuid", "after_line", "compare", "tolerance_why", "why"}
COMPUTED_KEYS = {"checkpoint", "tolerance_s", "expect"}


def fill_check(site, lines, spec):
    """Достраивает проверку `expected.json` по описанию.

    spec — поля, которые задаёт описание сценария: `id`, `rules`, `kind`, `station_uuid` или `unit_uuid`,
    `after_line`, `compare` (для queue — {"entry": [...]}, для decisions — список полей), `why`,
    необязательно `tolerance_why`. Поля `checkpoint`, `tolerance_s`, `expect` и `compare.publication`
    в spec игнорируются: их даёт расчёт.

    Возвращает (проверка, info). info: `decisions` (все рекомендации в строках 1…N с пояснениями),
    `gaps` (запас по горизонту), `base_issues` (нарушения A-ETA-BASE), `tol`.
    """
    unknown = set(spec) - SPEC_KEYS - COMPUTED_KEYS
    if unknown:
        raise ValueError("неизвестные поля проверки: %s" % sorted(unknown))
    n = spec["after_line"]
    if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= len(lines):
        raise ValueError("after_line %r вне 1…%d" % (n, len(lines)))
    m = run(site, lines, n)
    if m.now_after[n - 1] is None:
        raise ValueError("до строки %d нет ни одного учтённого сообщения" % n)
    now = m.now_after[n - 1]
    kind = spec["kind"]
    check = {"id": spec["id"], "rules": spec["rules"], "kind": kind}
    info = {"decisions": [d["info"] for d in m.decisions], "gaps": [], "base_issues": []}
    if kind == "queue":
        sid = spec["station_uuid"]
        ent = m.entries(sid, gaps=info["gaps"])
        if not ent:
            raise ValueError("очередь %s после строки %d пуста: пустую очередь не проверяем (A-EMPTY-QUEUE)"
                             % (sid, n))
        info["gaps"] = [g for g in info["gaps"] if g[1] == sid]
        info["base_issues"] = [e["unit"] for e in ent if e["kind"] in ("move", "unload") and e["ts"] != now]
        tol, why = _tolerance([(e["unit"], e["travel"]) for e in ent], m.off_meridian)
        entry_cmp = (spec.get("compare") or {}).get("entry", ENTRY_FIELDS)
        check.update(station_uuid=sid, after_line=n, checkpoint=iso(now),
                     compare={"publication": ["at"] if m.changed[sid] else [], "entry": entry_cmp},
                     tolerance_s=tol, tolerance_why=spec.get("tolerance_why", why),
                     expect={"at": iso(now), "queue": [_entry_out(e) for e in ent]})
    elif kind == "decisions":
        uid = spec["unit_uuid"]
        picked = [d for d in m.decisions if uid == "*" or d["record"]["unit_uuid"] == uid]
        check.update(unit_uuid=uid, after_line=n, checkpoint=iso(now))
        if picked:
            deps = [x for d in picked for x in d["info"]["deps"]]
            tol, why = _tolerance(deps, m.off_meridian)
            gains = [d["info"] for d in picked if d["info"]["gain"] is not None]
            if gains and all(g.get("exact_gain") for g in gains):
                tol = EXACT_GAIN_TOL_S
                why = ("1 с: машина строго посередине пары, ожидания у обеих станций — по занявшим их машинам, "
                       "выигрыш — разность их free_at при любой формуле расстояния (A-THRESHOLD); 1 с — округление")
            check.update(compare=spec["compare"], tolerance_s=tol,
                         tolerance_why=spec.get("tolerance_why", why))
        check["expect"] = [d["record"] for d in picked]
        info["gaps"] = []  # запас по горизонту для рекомендаций проверяет валидатор по info["decisions"]
        info["base_issues"] = [b for d in m.decisions for b in d["info"]["base_issues"]]
    elif kind == "no_repeat":
        sid = spec["station_uuid"]
        if sid != "*" and sid not in m.stations:
            raise ValueError("станция %r неизвестна" % sid)
        check.update(station_uuid=sid, after_line=n, checkpoint=iso(now))
        info["repeat_chances"] = (sum(m.repeat_chances.values()) if sid == "*" else m.repeat_chances[sid])
    else:
        raise ValueError("kind должен быть queue, decisions или no_repeat")
    check["why"] = spec["why"]
    info["tol"] = check.get("tolerance_s", tolerance_s(0, m.off_meridian))
    return check, info


def main(argv):
    """python3 -m generator.gen.reference <папка сценария>...: расчёт по входу и сверка с expected.json."""
    from pathlib import Path
    from .validate import _same
    bad = 0
    for arg in argv:
        d = Path(arg)
        site = json.loads((d / "site.json").read_text(encoding="utf-8"))
        lines = (d / "telemetry.jsonl").read_text(encoding="utf-8").split("\n")[:-1]
        expected = json.loads((d / "expected.json").read_text(encoding="utf-8"))
        for c in expected["checks"]:
            filled, _ = fill_check(site, lines, c)
            same = all(_same(c.get(k), filled.get(k)) for k in ("checkpoint", "tolerance_s", "compare", "expect"))
            print("%s: %s" % (c["id"], "совпадает" if same else "РАСХОДИТСЯ"))
            if not same:
                bad += 1
                print(json.dumps({k: filled.get(k) for k in ("checkpoint", "tolerance_s", "compare", "expect")},
                                 ensure_ascii=False, indent=2))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
