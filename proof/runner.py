"""Прогон решения на сценариях: изоляция сети, группа процессов, таймаут,
параллельность по числу ядер и общий лимит времени."""

import json
import os
import shutil
import signal
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from .compare import CompareError, compare_scenario

NOT_RUN_NOTE = "не проверено: не хватило времени"

# Коды причин «не проверено». Лежат в служебном ключе "why" проверки; в verdict.json
# не попадают, по ним prove собирает сводку (summary.txt).
WHY_TIME = "time"
WHY_SCENARIO = "scenario"
WHY_SCENARIO_OR_PROVE = "scenario-or-prove"
WHY_PROVE = "prove"


def cpu_count():
    try:
        return max(1, len(os.sched_getaffinity(0)))
    except AttributeError:
        return max(1, os.cpu_count() or 1)


def unshare_available(unshare_cmd):
    """Работает ли `unshare -rn` (нужны user namespaces). Ошибка здесь на стороне prove, не решения."""
    try:
        r = subprocess.run([unshare_cmd, "-rn", "true"], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _kill_group(pid):
    try:
        os.killpg(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def _launcher(run_path):
    """Команда запуска run. Нет права исполнения (потерялось при копировании) или нет
    shebang — это не вина решения: берём интерпретатор из shebang или sh. Так же
    поступает `unshare`, поэтому режимы с изоляцией и без неё ведут себя одинаково."""
    try:
        with open(run_path, "rb") as f:
            head = f.readline()
    except OSError:
        return [run_path]
    first = head.decode("utf-8", "replace").strip()
    if first.startswith("#!"):
        parts = first[2:].split()
        if os.access(run_path, os.X_OK):
            return [run_path]
        return parts + [run_path] if parts else ["sh", run_path]
    if head.startswith(b"\x7fELF") and os.access(run_path, os.X_OK):
        return [run_path]
    return ["sh", run_path]


def run_solution(solution, scenario_dir, workdir, timeout, unshare_cmd):
    """Запускает run на сценарии. Возвращает (status, info):
    ("ok", ""), ("exit", текст), ("timeout", текст), ("missing", текст).
    unshare_cmd=None — без изоляции сети."""
    run_path = os.path.join(solution, "run")
    if not os.path.isfile(run_path):
        return "missing", f"в решении нет файла run ({run_path})"
    # Чистая рабочая папка: файлы прошлого прогона не должны подменять пустой выход.
    shutil.rmtree(workdir, ignore_errors=True)
    os.makedirs(workdir)
    cmd = _launcher(run_path) + [
        "--config", os.path.join(scenario_dir, "site.json"),
        "--input", os.path.join(scenario_dir, "telemetry.jsonl"),
        "--out", workdir]
    if unshare_cmd:
        cmd = [unshare_cmd, "-rn"] + cmd
    with open(os.path.join(workdir, "run.stdout"), "wb") as so, \
            open(os.path.join(workdir, "run.stderr"), "wb") as se:
        try:
            p = subprocess.Popen(cmd, cwd=solution, stdin=subprocess.DEVNULL, stdout=so,
                                 stderr=se, start_new_session=True)
        except OSError as e:
            return "exit", f"run не запустился: {e}"
        try:
            code = p.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill_group(p.pid)  # вся группа: под run может висеть python
            p.wait()
            return "timeout", f"run не завершился за {timeout} с, группа процессов убита"
        _kill_group(p.pid)  # остатки после нормального выхода
    if code != 0:
        return "exit", f"run завершился с кодом {code}{_stderr_tail(workdir)}"
    return "ok", ""


def _stderr_tail(workdir):
    try:
        with open(os.path.join(workdir, "run.stderr"), "rb") as f:
            text = f.read()[-300:].decode("utf-8", "replace").strip()
    except OSError:
        return ""
    return f"; stderr: {text}" if text else ""


def load_scenarios(scenarios_dir):
    """[(папка, expected или None, ошибка или None)]. Битый expected.json — ошибка стороны
    prove: сценарий не проверяется, но остальные идут."""
    out = []
    for name in sorted(os.listdir(scenarios_dir)):
        d = os.path.join(scenarios_dir, name)
        exp = os.path.join(d, "expected.json")
        if os.path.isfile(exp):
            try:
                with open(exp, encoding="utf-8") as f:
                    data = json.load(f)
                data["scenario"], data["checks"]  # обязательные поля
                out.append((d, data, None))
            except Exception as e:  # noqa: BLE001
                out.append((d, None, f"expected.json: {type(e).__name__}: {e}"))
    return out


def run_scenarios(solution, scenarios_dir, out_dir, *, start_deadline, timeout=60,
                  jobs=None, unshare_cmd="unshare", log=lambda m: None):
    """Этап сценариев. start_deadline — time.monotonic(), после которого новые
    запуски не стартуют (их проверки — pass с пометкой). Возвращает список
    {"id", "status", "detail"} в порядке сценариев.

    Этап не блокирует остальное: его можно запускать в потоке рядом с вызовом LLM."""
    scenarios = load_scenarios(scenarios_dir)
    jobs = jobs or cpu_count()
    sandbox = unshare_cmd if unshare_cmd and unshare_available(unshare_cmd) else None
    results = [None] * len(scenarios)

    def one(i):
        d, exp, err = scenarios[i]
        if exp is None:
            name = os.path.basename(d)
            log(f"{name}: ошибка сценария: {err}")
            results[i] = _scenario_error([f"SCENARIO:{name}"], err, name, WHY_SCENARIO)
            return
        name = exp["scenario"]
        if time.monotonic() >= start_deadline:
            log(f"{name}: не запущен, лимит времени")
            results[i] = _not_run(exp)
            return
        workdir = os.path.join(out_dir, "work", name)
        t0 = time.monotonic()
        state, info = run_solution(solution, d, workdir, timeout, sandbox)
        log(f"{name}: {state} за {time.monotonic() - t0:.1f} с")
        if state == "ok":
            try:
                results[i] = [{"id": c, "status": s, "detail": t, "scenario": name}
                              for c, s, t in compare_scenario(exp, os.path.join(d, "telemetry.jsonl"), workdir)]
            except CompareError as e:  # сбой отдельных проверок: найденные fail остаются
                log(f"{name}: ошибка сравнения: {e}")
                done = [{"id": c, "status": s, "detail": t, "scenario": name} for c, s, t in e.done]
                for cid, text in e.failed:
                    done += _scenario_error([cid], text, name, WHY_SCENARIO_OR_PROVE)
                results[i] = done
            except Exception as e:  # noqa: BLE001  ошибка сценария или кода prove, не решения
                log(f"{name}: ошибка сравнения: {e!r}")
                results[i] = _scenario_error(_ids(exp), f"{type(e).__name__}: {e}", name,
                                             WHY_SCENARIO_OR_PROVE)
        else:
            results[i] = _run_failed(exp, info)

    def safe(i):
        try:
            one(i)
        except Exception as e:  # noqa: BLE001  падение одного сценария не роняет prove
            d, exp, _ = scenarios[i]
            ids = _ids(exp) if exp else [f"SCENARIO:{os.path.basename(d)}"]
            log(f"{os.path.basename(d)}: внутренняя ошибка: {e!r}")
            name = exp["scenario"] if exp else os.path.basename(d)
            results[i] = _scenario_error(ids, f"{type(e).__name__}: {e}", name, WHY_PROVE)

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        list(pool.map(safe, range(len(scenarios))))

    flat = [c for r in results for c in r]
    if not sandbox and unshare_cmd:
        flat.append({"id": "RUN-EXIT:sandbox", "status": "pass", "warning": True,
                     "detail": "предупреждение: unshare -rn недоступен (нет user namespaces), "
                               "сценарии запущены без изоляции сети; решение за это не отклоняется"})
    return flat


def general_ids(name):
    """Общие проверки каждого сценария: prove добавляет их сам, в expected.json их нет."""
    return [f"T-AT:{name}:at-within-input", f"Q-START:{name}:no-overlap"]


def _ids(exp):
    return [c["id"] for c in exp["checks"]] + general_ids(exp["scenario"])


def _scenario_error(ids, text, name, why):
    """Ошибка сценария или prove — сторона prove: решение не отклоняется."""
    return [{"id": i, "status": "pass", "scenario": name, "why": why,
             "detail": f"не проверено: ошибка сценария/prove: {text}"} for i in ids]


def _not_run(exp):
    ids = _ids(exp)
    return [{"id": i, "status": "pass", "detail": NOT_RUN_NOTE, "scenario": exp["scenario"],
             "why": WHY_TIME} for i in ids]


def _run_failed(exp, info):
    name = exp["scenario"]
    rid = f"RUN-EXIT:{name}"
    out = [{"id": rid, "status": "fail", "detail": info, "scenario": name}]
    ids = [c["id"] for c in exp["checks"]] + general_ids(name)
    out += [{"id": i, "status": "fail", "scenario": name, "detail": f"выход не сравнивался: {info}"}
            for i in ids]
    return out
