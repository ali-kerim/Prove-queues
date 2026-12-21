"""Прогон решения на сценариях: изоляция (копия входа, сеть, скрытые каталоги prove и
сценариев), группа процессов, таймаут, параллельность по числу ядер и общий лимит времени."""

import errno
import json
import os
import shutil
import signal
import stat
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

# Скрипт внутри unshare: пустой tmpfs поверх каждого скрываемого каталога; копия решения
# монтируется по исходному пути решения (решение видит себя там же, где лежит, а пишет в
# копию); run запускается во вложенном `unshare -rm` — при переходе в новое пространство имён
# пользователя ядро блокирует унаследованные монтирования, и решение не может снять их umount.
# Аргументы: unshare, N, N каталогов, исходный путь решения, копия, команда.
_HIDE_SCRIPT = ('u=$1; n=$2; shift 2; while [ "$n" -gt 0 ]; do '
                'mount -t tmpfs -o size=4k,mode=0555 prove-hidden "$1" || exit 125; '
                'shift; n=$((n-1)); done; '
                'orig=$1; copy=$2; shift 2; '
                'mkdir -p "$orig" 2>/dev/null; mount --bind "$copy" "$orig" || exit 125; '
                'cd "$orig" || exit 125; exec "$u" -rm "$@"')

# Переменные окружения, которые получает run: белый список. Остальные (PROVE_*, PROOF_*,
# ключи API) не передаются; переменная из списка, ведущая внутрь скрытого каталога, тоже.
_ENV_KEEP = ("PATH", "LANG", "LANGUAGE", "TZ", "HOME", "USER", "LOGNAME", "VIRTUAL_ENV")


def _sandbox_cmd(level, unshare_cmd, hide, orig="", copy=""):
    if level == SANDBOX_FULL:
        return [unshare_cmd, "-rnmpf", "--mount-proc", "sh", "-c", _HIDE_SCRIPT, "sh",
                unshare_cmd, str(len(hide))] + list(hide) + [orig, copy]
    if level == SANDBOX_NET:
        return [unshare_cmd, "-rn"]
    return []


def _probe(level, unshare_cmd, hide, orig, tmp_parent):
    try:
        with tempfile.TemporaryDirectory(prefix="prove-probe-", dir=tmp_parent) as d:
            cmd = _sandbox_cmd(level, unshare_cmd, hide, orig or d, d)
            r = subprocess.run(cmd + ["true"], cwd=d, stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def sandbox_level(unshare_cmd, hide=(), solution="", tmp_parent=None):
    """Какая изоляция работает: SANDBOX_FULL, SANDBOX_NET или None. Пробуем на тех же
    каталогах и том же пути решения, что в запусках, поэтому сбой монтирования виден здесь,
    а не в запуске run. Ошибка здесь на стороне prove, не решения."""
    if not unshare_cmd:
        return None
    for level in (SANDBOX_FULL, SANDBOX_NET):
        if _probe(level, unshare_cmd, hide, solution, tmp_parent or _tmp_parent(hide)):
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
    (вложенный уже скрыт внешним)."""
    out = []
    for d in sorted({os.path.realpath(d) for d in dirs if d and os.path.isdir(d)}, key=len):
        if not any(_inside(d, o) for o in out):
            out.append(d)
    return out


def _tmp_parent(hide=()):
    """Где создавать временные каталоги run: системный временный каталог, а если он внутри
    скрываемого (TMPDIR в репозитории) — /tmp. None — подходящего нет."""
    for p in (tempfile.gettempdir(), "/tmp"):
        p = os.path.realpath(p)
        if os.path.isdir(p) and not any(_inside(p, h) for h in hide):
            return p
    return None


def _run_env(tmp, hide, solution=""):
    """Окружение run: белый список. Значения, ведущие внутрь скрытых каталогов, выбрасываются,
    кроме путей внутри самого решения (его .venv/bin, VIRTUAL_ENV): при полной изоляции
    копия решения смонтирована по исходному пути, и эти пути работают."""
    def hidden(v):
        if not v.startswith(os.sep) or (solution and _inside(v, solution)):
            return False
        return any(_inside(v, h) for h in hide)
    env = {k: v for k, v in os.environ.items()
           if (k in _ENV_KEEP or k.startswith("LC_")) and k != "PATH" and not hidden(v)}
    env["PATH"] = os.pathsep.join(p for p in os.environ.get("PATH", "/usr/bin:/bin").split(os.pathsep)
                                  if p and not hidden(p))
    env.setdefault("HOME", os.path.join(tmp, "home"))
    env["TMPDIR"] = os.path.join(tmp, "tmp")
    return env


def _rmtree(path):
    """Удаление, которое не останавливают каталоги без прав (решение могло сделать chmod 0):
    сначала вернуть права каталогам сверху вниз, потом удалить."""
    if not os.path.lexists(path):
        return
    try:
        if os.path.isdir(path) and not os.path.islink(path):
            os.chmod(path, 0o700)
        for root, dirs, _ in os.walk(path):  # сверху вниз: права даются до захода внутрь
            for d in dirs:
                p = os.path.join(root, d)
                if not os.path.islink(p):
                    os.chmod(p, 0o700)
    except OSError:
        pass
    shutil.rmtree(path, ignore_errors=True)


def _copy_file(src, dst, limit=None):
    """Копия одного обычного файла без перехода по ссылке (O_NOFOLLOW) и без зависания на
    FIFO (O_NONBLOCK; тип проверяется уже по открытому дескриптору, так что подмена между
    проверкой и открытием не помогает). Время изменения сохраняется (кэш __pycache__ копии
    решения остаётся действительным). limit — не больше стольких байт (хвост отбрасывается).
    Источник нечитаем или не обычный файл — None (пропустить), иначе число байт.
    Ошибки записи — наружу."""
    try:
        fd = os.open(src, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    with os.fdopen(fd, "rb") as f:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return None
        size = st.st_size if limit is None else min(st.st_size, limit)
        with open(dst, "wb") as out:
            left = size
            while left > 0:
                chunk = f.read(min(left, 1 << 20))
                if not chunk:
                    break
                out.write(chunk)
                left -= len(chunk)
    os.chmod(dst, stat.S_IMODE(st.st_mode) | stat.S_IRUSR | stat.S_IWUSR)
    os.utime(dst, ns=(st.st_atime_ns, st.st_mtime_ns))
    return size


def _copy_regular(src, dst, skip=(), links=False):
    """Копия дерева: только каталоги и обычные файлы, при links=True — и символьные ссылки
    как есть (в решении: .venv/bin/python — ссылка). FIFO, сокеты, устройства и нечитаемые
    файлы источника пропускаются; ошибки записи в dst не глотаются."""
    os.makedirs(dst, exist_ok=True)
    try:
        names = os.listdir(src)
    except OSError:
        return
    for n in names:
        s, d = os.path.join(src, n), os.path.join(dst, n)
        if n == ".git" or any(_inside(s, k) for k in skip):
            continue
        try:
            st = os.lstat(s)
        except OSError:
            continue
        if stat.S_ISDIR(st.st_mode):
            _copy_regular(s, d, skip, links)
        elif stat.S_ISREG(st.st_mode):
            _copy_file(s, d)
        elif stat.S_ISLNK(st.st_mode) and links:
            try:
                target = os.readlink(s)
            except OSError:
                continue
            os.symlink(target, d)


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


def run_solution(solution, scenario_dir, workdir, timeout, unshare_cmd=None, level=None, hide=(),
                 tmp_parent=None, source=None):
    """Запускает run на сценарии. Возвращает (status, info):
    ("ok", ""), ("exit", текст), ("timeout", текст), ("missing", текст).

    Решение не видит каталог сценария: run получает копии только site.json и telemetry.jsonl,
    пустой --out и свою копию решения как рабочий каталог — всё во временном каталоге вне
    prove, который удаляется после запуска. Выход и stdout/stderr затем копируются в workdir.
    level — уровень изоляции (sandbox_level), hide — каталоги, скрываемые при SANDBOX_FULL;
    source — откуда копировать решение (общая копия на быстром диске), по умолчанию solution."""
    run_src = os.path.join(solution, "run")
    if not os.path.isfile(run_src):
        return "missing", f"в решении нет файла run ({run_src})"
    # Чистая рабочая папка: файлы прошлого прогона не должны подменять пустой выход.
    _rmtree(workdir)
    os.makedirs(workdir)
    tmp = tempfile.mkdtemp(prefix="prove-run-", dir=tmp_parent or _tmp_parent(hide))
    try:
        result = None
        try:
            result = _run_isolated(solution, source or solution, scenario_dir, tmp, timeout,
                                   unshare_cmd, level, hide)
        finally:
            # Сначала убрать всё, что решение могло нагрузить на диск, кроме выхода и логов:
            # процессы run к этому моменту мертвы. Тогда место на диске занимает только выход
            # (он ограничен), и нехватка места при сборе — действительно сторона prove.
            for n in ("sol", "home", "tmp", "in"):
                _rmtree(os.path.join(tmp, n))
            # Сбор выхода не перебивает результат run: если run упал или завис, это неудача
            # решения, что бы ни случилось при сборе. Ошибка prove важна, только когда run
            # отработал (или сам запуск сорвался с исключением — тогда оно и уходит наружу).
            try:
                problem = _collect(tmp, workdir)
            except OSError:
                if result is not None and result[0] != "ok":
                    problem = None
                else:
                    raise
        if problem and result[0] == "ok":
            return "exit", problem
        if result[0] == "exitcode":
            # хвост stderr — из копии, которую собрал _collect (обычный файл, не больше 1 МБ),
            # а не из временного каталога: там решение могло подменить лог на FIFO
            return "exit", f"run завершился с кодом {result[1]}{_stderr_tail(workdir)}"
        return result
    finally:
        _rmtree(tmp)


def _run_isolated(solution, source, scenario_dir, tmp, timeout, unshare_cmd, level, hide):
    inp, out, sol = (os.path.join(tmp, n) for n in ("in", "out", "sol"))
    for n in ("in", "out", "home", "tmp"):
        os.makedirs(os.path.join(tmp, n))
    for n in ("site.json", "telemetry.jsonl"):
        shutil.copyfile(os.path.join(scenario_dir, n), os.path.join(inp, n))
    # Своя копия решения на каждый сценарий: параллельные запуски не делят рабочий каталог.
    # В копию не идут скрываемые каталоги внутри решения (например, --out prove) и
    # специальные файлы. При SANDBOX_FULL копия монтируется по исходному пути решения.
    _copy_regular(source, sol, links=True,
                  skip=[h for h in hide if _inside(h, source) and not _inside(source, h)])
    cmd = _launcher(os.path.join(sol, "run")) + [
        "--config", os.path.join(inp, "site.json"),
        "--input", os.path.join(inp, "telemetry.jsonl"),
        "--out", out]
    if unshare_cmd:
        cmd = _sandbox_cmd(level, unshare_cmd, hide, os.path.realpath(solution), sol) + cmd
    with open(os.path.join(tmp, "run.stdout"), "wb") as so, \
            open(os.path.join(tmp, "run.stderr"), "wb") as se:
        try:
            p = subprocess.Popen(cmd, cwd=sol, stdin=subprocess.DEVNULL, stdout=so, stderr=se,
                                 env=_run_env(tmp, hide, os.path.realpath(solution)),
                                 start_new_session=True)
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
        return "exitcode", code  # текст — после сбора выхода (см. run_solution)
    return "ok", ""


# Выход run (queue.v1.jsonl и т. п.) — небольшие файлы; больше этого prove не копирует, а
# считает неудачей решения. Логи run копируются не больше LOG_LIMIT_BYTES.
OUT_LIMIT_BYTES = 256 << 20
OUT_LIMIT_ENTRIES = 10000
LOG_LIMIT_BYTES = 1 << 20
_LOGS = ("run.stdout", "run.stderr")
# Ошибки записи, за которые отвечает prove (диск результатов), а не решение.
_PROVE_WRITE_ERRORS = {errno.ENOSPC, errno.EDQUOT, errno.EROFS, errno.EIO, errno.EACCES,
                       errno.EPERM}


def _collect(tmp, workdir):
    """Выход run и его stdout/stderr — из временного каталога в workdir (до удаления tmp).
    Возвращает None или текст неудачи решения (выход больше OUT_LIMIT_BYTES).

    Временный каталог доступен решению на запись, поэтому ничему в нём не верим: --out
    берётся, только если это настоящий каталог (не ссылка), внутри — только каталоги и
    обычные файлы, файлы открываются без перехода по ссылке. FIFO и нечитаемые файлы
    пропускаются (нет файла — нет выхода, это видно при сравнении). Имена логов prove в
    выходе заняты логами. Файл, который нельзя записать из-за имени (например, «a:b» на
    /mnt/<диск>), пропускается; нет места и подобное — исключение (сторона prove)."""
    for n in _LOGS:
        _copy_file(os.path.join(tmp, n), os.path.join(workdir, n), LOG_LIMIT_BYTES)
    out = os.path.join(tmp, "out")
    try:
        if not stat.S_ISDIR(os.lstat(out).st_mode):
            return None
    except OSError:
        return None
    # Пределы считаются до копирования: объём — по размеру (разреженный файл тоже), число
    # записей — по ходу обхода (scandir не читает каталог из миллиона имён целиком).
    total, entries = 0, 0
    stack = [(out, workdir)]
    while stack:
        src, dst = stack.pop()
        try:
            it = os.scandir(src)
        except OSError:
            continue
        with it:
            for e in it:
                n = e.name
                if src == out and n in _LOGS:
                    continue
                entries += 1
                if entries > OUT_LIMIT_ENTRIES:
                    return f"в выходе run больше {OUT_LIMIT_ENTRIES} файлов и каталогов"
                s, d = os.path.join(src, n), os.path.join(dst, n)
                try:
                    st = os.lstat(s)
                except OSError:
                    continue
                try:
                    if stat.S_ISDIR(st.st_mode):
                        os.mkdir(d)
                        stack.append((s, d))
                    elif stat.S_ISREG(st.st_mode):
                        if total + st.st_size > OUT_LIMIT_BYTES:
                            return f"выход run больше {OUT_LIMIT_BYTES >> 20} МБ (файл {n})"
                        # остаток предела: файл мог вырасти после lstat
                        total += _copy_file(s, d, OUT_LIMIT_BYTES - total) or 0
                except OSError as err:
                    if err.errno in _PROVE_WRITE_ERRORS:
                        raise
    return None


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
    # Исходное решение не скрываем, а закрываем его копией (см. _HIDE_SCRIPT).
    hide = hidden_dirs(PROVE_ROOT, scenarios_dir, out_dir)
    # временные каталоги — ни внутри скрываемых, ни внутри решения (иначе общая копия
    # решения копировала бы себя, а монтирование копии закрыло бы входные файлы run)
    tmp_parent = _tmp_parent(hide + [os.path.realpath(solution)])
    level = sandbox_level(unshare_cmd, hide, solution, tmp_parent)
    if tmp_parent is None:  # временный каталог негде создать вне скрываемых: скрыть их нельзя
        tmp_parent, hide_failed = os.path.realpath(tempfile.gettempdir()), True
        level = SANDBOX_NET if level == SANDBOX_FULL else level
    else:
        hide_failed = False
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
        state, info = run_solution(solution, d, workdir, timeout, unshare_cmd, level, hide,
                                   tmp_parent, master)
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

    # Общая копия решения на быстром диске: копии для сценариев делаются из неё, а не из
    # исходного каталога (на /mnt/<диск> в WSL одна копия решения — около 1,5 с).
    master = tempfile.mkdtemp(prefix="prove-sol-", dir=tmp_parent)
    try:
        # пропускаются только скрываемые каталоги внутри решения (--out prove, сценарии),
        # а не те, внутри которых лежит само решение (solutions/ внутри каталога prove)
        _copy_regular(solution, master, links=True,
                      skip=[h for h in hide if _inside(h, solution) and not _inside(solution, h)])
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            list(pool.map(safe, range(len(scenarios))))
    finally:
        _rmtree(master)

    flat = [c for r in results for c in r]
    if unshare_cmd and level != SANDBOX_FULL:
        what = ("временный каталог run можно создать только внутри каталога prove, сценариев "
                "или решения (TMPDIR): сеть отключена, но каталоги видны решению по абсолютному пути"
                if hide_failed and level == SANDBOX_NET else
                "unshare -rnmpf недоступен (монтирование в пространстве имён не сработало): сеть "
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
