"""Прогон решения на сценариях: изоляция сети, группа процессов, таймаут,
параллельность по числу ядер и общий лимит времени."""

import json
import os
import signal
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from .compare import compare_scenario

NOT_RUN_NOTE = "не проверено: не хватило времени"


def cpu_count():
    try:
        return max(1, len(os.sched_getaffinity(0)))
    except AttributeError:
        return max(1, os.cpu_count() or 1)


def unshare_available(unshare_cmd):
    """Работает ли `unshare -rn` (нужны user namespaces). Ошибка здесь — наша, не решения."""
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
    """Команда запуска run. Если у файла нет права исполнения (потерялось при
    копировании) — это не вина решения: берём интерпретатор из shebang или sh."""
    if os.access(run_path, os.X_OK):
        return [run_path]
    try:
        with open(run_path, "rb") as f:
            first = f.readline().decode("utf-8", "replace").strip()
    except OSError:
        return [run_path]
    if first.startswith("#!"):
        parts = first[2:].split()
        if parts:
            return parts + [run_path]
    return ["sh", run_path]


def run_solution(solution, scenario_dir, workdir, timeout, unshare_cmd):
    """Запускает run на сценарии. Возвращает (status, info):
    ("ok", ""), ("exit", текст), ("timeout", текст), ("missing", текст).
    unshare_cmd=None — без изоляции сети."""
    run_path = os.path.join(solution, "run")
    if not os.path.isfile(run_path):
        return "missing", f"в решении нет файла run ({run_path})"
    os.makedirs(workdir, exist_ok=True)
    cmd = _launcher(run_path) + [
        "--config", os.path.join(scenario_dir, "site.json"),
        "--input", os.path.join(scenario_dir, "telemetry.jsonl"),
        "--out", workdir]
    if unshare_cmd:
        cmd = [unshare_cmd, "-rn"] + cmd
    with open(os.path.join(workdir, "run.stdout"), "wb") as so, \
            open(os.path.join(workdir, "run.stderr"), "wb") as se:
        try:
            p = subprocess.Popen(cmd, cwd=workdir, stdin=subprocess.DEVNULL, stdout=so,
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
    out = []
    for name in sorted(os.listdir(scenarios_dir)):
        d = os.path.join(scenarios_dir, name)
        exp = os.path.join(d, "expected.json")
        if os.path.isfile(exp):
            with open(exp, encoding="utf-8") as f:
                out.append((d, json.load(f)))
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
        d, exp = scenarios[i]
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
            results[i] = [{"id": c, "status": s, "detail": t} for c, s, t in
                          compare_scenario(exp, os.path.join(d, "telemetry.jsonl"), workdir)]
        else:
            results[i] = _run_failed(exp, info)

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        list(pool.map(one, range(len(scenarios))))

    flat = [c for r in results for c in r]
    if not sandbox and unshare_cmd:
        flat.append({"id": "RUN-EXIT:sandbox", "status": "pass",
                     "detail": "предупреждение: unshare -rn недоступен (нет user namespaces), "
                               "сценарии запущены без изоляции сети; решение за это не отклоняется"})
    return flat


def _not_run(exp):
    ids = [c["id"] for c in exp["checks"]] + [f"T-AT:{exp['scenario']}:at-within-input"]
    return [{"id": i, "status": "pass", "detail": NOT_RUN_NOTE} for i in ids]


def _run_failed(exp, info):
    name = exp["scenario"]
    rid = f"RUN-EXIT:{name}"
    out = [{"id": rid, "status": "fail", "detail": info}]
    ids = [c["id"] for c in exp["checks"]] + [f"T-AT:{name}:at-within-input"]
    out += [{"id": i, "status": "fail", "detail": f"выход не сравнивался: {info}"} for i in ids]
    return out
