"""Прогон решения на сценариях: изоляция (копия входа, сеть, скрытые каталоги prove и
сценариев), группа процессов, таймаут, параллельность по числу ядер и общий лимит времени."""

import json
import os
import shutil
import signal
import subprocess
import tempfile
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


PROVE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Уровни изоляции запуска run.
SANDBOX_FULL = "full"  # unshare -rnmpf: без сети, свои процессы, каталоги prove и сценариев скрыты
SANDBOX_NET = "net"    # unshare -rn: только без сети (монтирование не сработало)

# Скрипт внутри unshare: пустой tmpfs поверх каждого скрываемого каталога, затем запуск run.
# Аргументы: N, N каталогов, команда.
_HIDE_SCRIPT = ('n=$1; shift; while [ "$n" -gt 0 ]; do '
                'mount -t tmpfs -o size=4k,mode=0555 prove-hidden "$1" || exit 125; '
                'shift; n=$((n-1)); done; exec "$@"')

# Переменные окружения, которые получает run. Остальные (PROVE_*, пути prove и сценариев)
# не передаются: по ним решение могло бы найти expected.json.
_ENV_KEEP = ("PATH", "LANG", "LANGUAGE", "TZ")


def _sandbox_cmd(level, unshare_cmd, hide):
    if level == SANDBOX_FULL:
        return [unshare_cmd, "-rnmpf", "--mount-proc", "sh", "-c", _HIDE_SCRIPT, "sh",
                str(len(hide))] + list(hide)
    if level == SANDBOX_NET:
        return [unshare_cmd, "-rn"]
    return []


def _probe(cmd):
    try:
        with tempfile.TemporaryDirectory(prefix="prove-probe-") as d:
            r = subprocess.run(cmd + ["true"], cwd=d, stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def sandbox_level(unshare_cmd, hide=()):
    """Какая изоляция работает: SANDBOX_FULL, SANDBOX_NET или None. Пробуем на тех же
    каталогах, что будут скрыты, поэтому сбой монтирования виден здесь, а не в запуске run.
    Ошибка здесь на стороне prove, не решения."""
    if not unshare_cmd:
        return None
    for level in (SANDBOX_FULL, SANDBOX_NET):
        if _probe(_sandbox_cmd(level, unshare_cmd, hide)):
            return level
    return None


def unshare_available(unshare_cmd):
    """Работает ли хотя бы `unshare -rn` (нужны user namespaces)."""
    return sandbox_level(unshare_cmd) is not None


def _inside(path, parent):
    path, parent = os.path.realpath(path), os.path.realpath(parent)
    return path == parent or path.startswith(parent.rstrip(os.sep) + os.sep)


def hidden_dirs(*dirs):
    """Каталоги, которые скрываются от run: существующие, без вложенных друг в друга
    (вложенный уже скрыт внешним) и не содержащие каталог временных копий."""
    out = []
    for d in sorted({os.path.realpath(d) for d in dirs if d and os.path.isdir(d)}, key=len):
        if not any(_inside(d, o) for o in out) and not _inside(_tmp_parent(), d):
            out.append(d)
    return out


def _tmp_parent():
    return os.path.realpath(tempfile.gettempdir())


def _run_env(tmp, hide):
    env = {k: v for k, v in os.environ.items() if k in _ENV_KEEP or k.startswith("LC_")}
    # PATH без каталогов внутри prove и сценариев: и путь не выдаёт, и при изоляции
    # не ведёт в пустой каталог.
    env["PATH"] = os.pathsep.join(p for p in env.get("PATH", "/usr/bin:/bin").split(os.pathsep)
                                  if p and not any(_inside(p, h) for h in hide))
    env["HOME"] = os.path.join(tmp, "home")
    env["TMPDIR"] = os.path.join(tmp, "tmp")
    return env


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


def run_solution(solution, scenario_dir, workdir, timeout, unshare_cmd=None, level=None, hide=()):
    """Запускает run на сценарии. Возвращает (status, info):
    ("ok", ""), ("exit", текст), ("timeout", текст), ("missing", текст).

    Решение не видит каталог сценария: run получает копии только site.json и telemetry.jsonl,
    пустой --out и свою копию решения как рабочий каталог — всё во временном каталоге вне
    prove, который удаляется после запуска. Выход и stdout/stderr затем копируются в workdir.
    level — уровень изоляции (sandbox_level), hide — каталоги, скрываемые при SANDBOX_FULL."""
    run_src = os.path.join(solution, "run")
    if not os.path.isfile(run_src):
        return "missing", f"в решении нет файла run ({run_src})"
    # Чистая рабочая папка: файлы прошлого прогона не должны подменять пустой выход.
    shutil.rmtree(workdir, ignore_errors=True)
    os.makedirs(workdir)
    tmp = tempfile.mkdtemp(prefix="prove-run-", dir=_tmp_parent())
    try:
        return _run_isolated(solution, scenario_dir, tmp, timeout, unshare_cmd, level, hide)
    finally:
        _collect(tmp, workdir)
        shutil.rmtree(tmp, ignore_errors=True)


def _run_isolated(solution, scenario_dir, tmp, timeout, unshare_cmd, level, hide):
    inp, out, sol = (os.path.join(tmp, n) for n in ("in", "out", "sol"))
    for n in ("in", "out", "home", "tmp"):
        os.makedirs(os.path.join(tmp, n))
    for n in ("site.json", "telemetry.jsonl"):
        shutil.copyfile(os.path.join(scenario_dir, n), os.path.join(inp, n))
    # Своя копия решения на каждый сценарий: параллельные запуски не делят рабочий каталог,
    # а `..` от него не ведёт в каталог, где лежит исходное решение.
    shutil.copytree(solution, sol, symlinks=True, ignore=shutil.ignore_patterns(".git"))
    cmd = _launcher(os.path.join(sol, "run")) + [
        "--config", os.path.join(inp, "site.json"),
        "--input", os.path.join(inp, "telemetry.jsonl"),
        "--out", out]
    cmd = _sandbox_cmd(level, unshare_cmd, hide) + cmd if unshare_cmd else cmd
    with open(os.path.join(tmp, "run.stdout"), "wb") as so, \
            open(os.path.join(tmp, "run.stderr"), "wb") as se:
        try:
            p = subprocess.Popen(cmd, cwd=sol, stdin=subprocess.DEVNULL, stdout=so, stderr=se,
                                 env=_run_env(tmp, hide), start_new_session=True)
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
        return "exit", f"run завершился с кодом {code}{_stderr_tail(tmp)}"
    return "ok", ""


def _collect(tmp, workdir):
    """Выход run и его stdout/stderr — из временного каталога в workdir (до удаления tmp)."""
    out = os.path.join(tmp, "out")
    if os.path.isdir(out):
        shutil.copytree(out, workdir, symlinks=True, dirs_exist_ok=True)
    for n in ("run.stdout", "run.stderr"):
        if os.path.isfile(os.path.join(tmp, n)):
            shutil.copyfile(os.path.join(tmp, n), os.path.join(workdir, n))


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
    # Скрываем от run всё, где лежат ответы или из чего их можно получить: prove с генератором,
    # каталог сценариев, исходное решение и каталог результатов (копия для LLM).
    hide = hidden_dirs(PROVE_ROOT, scenarios_dir, solution, out_dir)
    level = sandbox_level(unshare_cmd, hide)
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
        state, info = run_solution(solution, d, workdir, timeout, unshare_cmd, level, hide)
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
    if unshare_cmd and level != SANDBOX_FULL:
        what = ("unshare -rnmpf недоступен (монтирование в пространстве имён не сработало): сеть "
                "отключена, но каталоги prove и сценариев видны решению по абсолютному пути"
                if level == SANDBOX_NET else
                "unshare -rn недоступен (нет user namespaces): сценарии запущены без изоляции "
                "сети, каталоги prove и сценариев видны решению по абсолютному пути")
        flat.append({"id": "RUN-EXIT:sandbox", "status": "pass", "warning": True,
                     "detail": f"предупреждение: {what}; решение за это не отклоняется"})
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
