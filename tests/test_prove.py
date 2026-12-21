"""Тесты prove. Запуск в Linux/WSL: bash tests/run_wsl.sh
Долгие тесты (50 копий сценария) включаются переменной PROVE_LONG_TESTS=1."""
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from proof.compare import parse_time, compare_scenario  # noqa: E402

PROVE = os.path.join(ROOT, "prove")
FAKE = os.path.join(ROOT, "tests", "fake_solutions", "fake")
EXAMPLE = os.path.join(ROOT, "generator", "scenarios", "tz-example")
LONG = os.environ.get("PROVE_LONG_TESTS") == "1"


def procs_with(text):
    """pid процессов, в аргументах которых есть text."""
    out = []
    for pid in os.listdir("/proc"):
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                if text.encode() in f.read():
                    out.append(pid)
        except OSError:
            pass
    return out


def sandbox_full():
    sys.path.insert(0, ROOT)
    from proof.runner import sandbox_level, SANDBOX_FULL
    return sandbox_level("unshare", [ROOT]) == SANDBOX_FULL


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="prove-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def solution(self, mode, sleep=None, name=None):
        d = os.path.join(self.tmp, "sol-" + (name or mode))
        shutil.copytree(FAKE, d)
        os.chmod(os.path.join(d, "run"), 0o755)
        with open(os.path.join(d, "mode"), "w") as f:
            f.write(mode)
        if sleep is not None:
            with open(os.path.join(d, "sleep"), "w") as f:
                f.write(str(sleep))
        return d

    def runtmp(self):
        """Свой TMPDIR для prove: по нему видно, что временные каталоги run удалены."""
        d = tempfile.mkdtemp(prefix="runtmp-", dir=self.tmp)
        return d

    @staticmethod
    def arm(sol, scenarios):
        """Зашивает ответы сценариев в копию заглушки (answers/<sha256 входа>.json) — во все
        каталоги решения, где лежит файл mode. Так заглушка получает ответ, не подглядывая
        в каталог сценария: prove ей его больше не показывает."""
        homes = [r for r, _, files in os.walk(sol) if "mode" in files]
        for name in sorted(os.listdir(scenarios)):
            d = os.path.join(scenarios, name)
            if not os.path.isfile(os.path.join(d, "telemetry.jsonl")):
                continue
            try:
                with open(os.path.join(d, "expected.json")) as f:
                    exp = json.load(f)
            except (OSError, ValueError):
                continue
            with open(os.path.join(d, "telemetry.jsonl"), "rb") as f:
                h = hashlib.sha256(f.read()).hexdigest()
            for home in homes:
                os.makedirs(os.path.join(home, "answers"), exist_ok=True)
                with open(os.path.join(home, "answers", h + ".json"), "w") as f:
                    json.dump(exp, f)

    def scenarios(self, copies=1):
        d = os.path.join(self.tmp, "scenarios")
        if os.path.exists(d):
            return d
        os.makedirs(d)
        for i in range(copies):
            name = "tz-example" if copies == 1 else f"tz-copy-{i:02d}"
            dst = os.path.join(d, name)
            shutil.copytree(EXAMPLE, dst)
            p = os.path.join(dst, "expected.json")
            with open(p) as f:
                exp = json.load(f)
            exp["scenario"] = name
            for c in exp["checks"]:
                c["id"] = c["id"].replace("tz-example", name)
            with open(p, "w") as f:
                json.dump(exp, f)
        return d

    def src_solution(self, shebang=True):
        """Решение, у которого run вызывает относительный src/main.py (cwd = папка решения)."""
        d = os.path.join(self.tmp, "sol-src" + ("" if shebang else "-noshebang"))
        os.makedirs(os.path.join(d, "src"))
        shutil.copy(os.path.join(FAKE, "run"), os.path.join(d, "src", "main.py"))
        with open(os.path.join(d, "src", "mode"), "w") as f:
            f.write("good")
        with open(os.path.join(d, "run"), "w") as f:
            f.write(("#!/bin/sh\n" if shebang else "") + 'exec python3 src/main.py "$@"\n')
        os.chmod(os.path.join(d, "run"), 0o755)
        return d

    def prove(self, mode, env=None, cwd=None, scenarios=None, timeout=900, sol=None, out=None):
        sol = sol or self.solution(mode)
        out = out or os.path.join(self.tmp, "out-" + mode)
        e = dict(os.environ, PROVE_SCENARIOS=scenarios or self.scenarios())
        e.update(env or {})
        self.arm(sol, e["PROVE_SCENARIOS"] or os.path.join(ROOT, "generator", "scenarios"))
        t0 = time.monotonic()
        r = subprocess.run([PROVE, "--task", os.path.join(ROOT, "test-task.md"), "--solution", sol,
                            "--out", out], cwd=cwd, env=e, capture_output=True, text=True, timeout=timeout)
        self.elapsed = time.monotonic() - t0
        self.assertEqual(r.returncode, 0, r.stderr)
        self.sol_dir, self.out_dir = sol, out
        with open(os.path.join(out, "verdict.json")) as f:
            return json.load(f)

    def fails(self, v):
        return [c for c in v["checks"] if c["status"] == "fail"]

    def assertAccept(self, v):
        self.assertEqual(v["verdict"], "accept", json.dumps(self.fails(v), ensure_ascii=False))

    def assertReject(self, v, *needles):
        self.assertEqual(v["verdict"], "reject")
        text = json.dumps(self.fails(v), ensure_ascii=False)
        for n in needles:
            self.assertIn(n, text)


class Scenarios(Base):
    def test_good_accept_and_format(self):
        v = self.prove("good")
        self.assertAccept(v)
        self.assertEqual(set(v), {"verdict", "checks"})
        ids = [c["id"] for c in v["checks"]]
        self.assertIn("Q-WAIT:tz-example:after-occupant", ids)
        self.assertIn("T-AT:tz-example:at-within-input", ids)
        for c in v["checks"]:
            self.assertEqual(set(c), {"id", "status", "detail"})
            self.assertIn(c["status"], ("pass", "fail"))

    def test_wait_zero_rejected(self):
        v = self.prove("wait0")
        self.assertReject(v, "wait_seconds", "ожидали 40", "получили 0")

    def test_crash_rejected(self):
        v = self.prove("crash")
        self.assertReject(v, "RUN-EXIT:tz-example", "кодом 1", "boom")
        # fail всех проверок сценария
        self.assertEqual(len(self.fails(v)), 5)  # RUN-EXIT, две проверки expected, две общие (T-AT, Q-START)

    def test_hang_rejected_and_group_killed(self):
        # С изоляцией (свои процессы, pid внутри другой) и без неё. Дочерний sleep ищем по
        # уникальной метке в аргументах; временный каталог запуска после убийства удалён.
        for env in ({}, {"PROVE_UNSHARE": ""}):
            with self.subTest(env=env):
                marker = f"1000.{os.getpid()}{len(env)}{int(time.time() * 1000) % 100000}"
                sol = self.solution("hang", name=f"hang{len(env)}")
                with open(os.path.join(sol, "marker"), "w") as f:
                    f.write(marker)
                runtmp = self.runtmp()
                v = self.prove("hang", sol=sol, out=os.path.join(self.tmp, f"o-hang{len(env)}"),
                               env=dict(env, PROVE_RUN_TIMEOUT="3", TMPDIR=runtmp))
                self.assertReject(v, "не завершился за 3 с")
                with open(os.path.join(self.out_dir, "work", "tz-example", "child.pid")) as f:
                    self.assertEqual(f.read(), marker)  # выход run собран и после таймаута
                time.sleep(0.3)
                self.assertEqual(procs_with(marker), [], "дочерний процесс пережил таймаут")
                self.assertEqual(os.listdir(runtmp), [], "временный каталог run не удалён")

    def test_extra_recommendation_wallclock(self):
        v = self.prove("extra_rec")
        self.assertReject(v, "T-AT:tz-example:at-within-input", "позже наибольшего ts входа")

    def test_needs_network_rejected(self):
        v = self.prove("needs_net")
        self.assertReject(v, "RUN-EXIT:tz-example", "network unreachable")

    def test_huge_number_in_output_rejected_not_traceback(self):
        v = self.prove("huge")
        self.assertReject(v, "wait_seconds", "ожидали 40")
        self.assertNotIn("Traceback", json.dumps(v))

    def test_broken_scenario_does_not_reject_and_verdict_written(self):
        s = self.scenarios()
        os.makedirs(os.path.join(s, "aaa-broken"))
        with open(os.path.join(s, "aaa-broken", "expected.json"), "w") as f:
            f.write("{ not json")
        v = self.prove("good", scenarios=s)
        self.assertAccept(v)
        broken = [c for c in v["checks"] if c["id"] == "SCENARIO:aaa-broken"]
        self.assertEqual(len(broken), 1)
        self.assertEqual(broken[0]["status"], "pass")
        self.assertIn("не проверено: ошибка сценария/prove", broken[0]["detail"])

    def test_scenario_with_bad_check_is_ours_not_solutions(self):
        s = self.scenarios()
        p = os.path.join(s, "tz-example", "expected.json")
        with open(p) as f:
            exp = json.load(f)
        del exp["checks"][0]["checkpoint"]
        with open(p, "w") as f:
            json.dump(exp, f)
        v = self.prove("good", scenarios=s)
        # негодна одна проверка, а не сценарий: она помечена «не проверено», решению это в вину не ставится,
        # а общие проверки сценария (T-AT, Q-START) отработали и остались доказательством
        self.assertEqual(self.fails(v), [])
        bad = [c for c in v["checks"] if "ошибка сценария/prove" in c["detail"]]
        self.assertEqual(len(bad), 1)
        self.assertTrue(any(c["id"] == "Q-START:tz-example:no-overlap" and "ошибка" not in c["detail"]
                            for c in v["checks"]))

    def test_run_uses_solution_dir_as_cwd(self):
        self.assertAccept(self.prove("good", sol=self.src_solution()))

    def test_run_without_shebang_with_and_without_unshare(self):
        sol = self.src_solution(shebang=False)
        for env in ({}, {"PROVE_UNSHARE": ""}):
            with self.subTest(env=env):
                v = self.prove("good", sol=sol, env=env,
                               out=os.path.join(self.tmp, "o" + str(len(env))))
                self.assertAccept(v)

    def test_rerun_into_same_out_does_not_reuse_old_files(self):
        out = os.path.join(self.tmp, "same-out")
        self.assertReject(self.prove("extra_rec", out=out), "T-AT")
        self.assertAccept(self.prove("nodecision", out=out))

    def test_tries_network_but_correct_accepted(self):
        self.assertAccept(self.prove("tries_net_ok"))

    def test_time_forms_not_rejected(self):
        for mode in ("plus00", "fraction", "naive", "tz", "off2", "mixed", "nodecision", "intermediate"):
            with self.subTest(mode=mode):
                self.assertAccept(self.prove(mode))

    def test_off_by_more_than_tolerance_rejected(self):
        sol = self.solution("off2")
        s = self.scenarios()
        p = os.path.join(s, "tz-example", "expected.json")
        with open(p) as f:
            exp = json.load(f)
        exp["checks"][0]["tolerance_s"] = 1.9
        with open(p, "w") as f:
            json.dump(exp, f)
        out = os.path.join(self.tmp, "o")
        self.arm(sol, s)
        subprocess.run([PROVE, "--task", "x", "--solution", sol, "--out", out],
                       env=dict(os.environ, PROVE_SCENARIOS=s), check=True, capture_output=True)
        with open(os.path.join(out, "verdict.json")) as f:
            v = json.load(f)
        self.assertReject(v, "допуск 1.9")

    def test_without_unshare(self):
        fake = os.path.join(self.tmp, "unshare-broken")
        with open(fake, "w") as f:
            f.write("#!/bin/sh\necho 'unshare: unshare failed: Operation not permitted' >&2\nexit 1\n")
        os.chmod(fake, 0o755)
        v = self.prove("good", env={"PROVE_UNSHARE": fake})
        self.assertAccept(v)
        sb = [c for c in v["checks"] if c["id"] == "RUN-EXIT:sandbox"]
        self.assertEqual(len(sb), 1)
        self.assertEqual(sb[0]["status"], "pass")
        self.assertIn("предупреждение", sb[0]["detail"])
        # сами сценарии прогнаны
        self.assertIn("Q-WAIT:tz-example:after-occupant", [c["id"] for c in v["checks"]])

    def test_without_unshare_missing_command(self):
        v = self.prove("good", env={"PROVE_UNSHARE": "/nonexistent/unshare"})
        self.assertAccept(v)
        self.assertIn("RUN-EXIT:sandbox", [c["id"] for c in v["checks"]])

    def test_other_cwd(self):
        v = self.prove("good", cwd="/tmp", env={"PROVE_SCENARIOS": ""})
        self.assertAccept(v)  # сценарии найдены рядом с prove
        self.assertIn("Q-WAIT:tz-example:after-occupant", [c["id"] for c in v["checks"]])

    def test_not_started_scenarios_pass_with_note(self):
        s = self.scenarios(copies=6)
        v = self.prove("sleep30", scenarios=s, sol=self.solution("sleep30", sleep=2),
                       env={"PROVE_JOBS": "2", "PROVE_START_LIMIT": "3"})
        self.assertAccept(v)
        notes = [c for c in v["checks"] if "не хватило времени" in c["detail"]]
        self.assertTrue(notes)
        self.assertTrue(all(c["status"] == "pass" for c in notes))

    @unittest.skipUnless(LONG, "долгий: PROVE_LONG_TESTS=1")
    def test_long_hang_50(self):
        v = self.prove("hang", scenarios=self.scenarios(50), env={"PROVE_JOBS": "4"})
        self.assertReject(v, "не завершился за 60 с")
        self.assertLess(self.elapsed, 600)
        self.assertTrue([c for c in v["checks"] if "не хватило времени" in c["detail"]])

    @unittest.skipUnless(LONG, "долгий: PROVE_LONG_TESTS=1")
    def test_long_sleep30_50(self):
        v = self.prove("sleep30", scenarios=self.scenarios(50))
        self.assertAccept(v)
        self.assertLess(self.elapsed, 600)


class Isolation(Base):
    """run не должен видеть expected.json: ни рядом с входом, ни через `..`, окружение,
    рабочий каталог, ни (при полной изоляции) по абсолютному пути."""

    def seen(self, scenario="tz-example"):
        with open(os.path.join(self.out_dir, "work", scenario, "seen.json")) as f:
            return json.load(f)

    def test_peek_near_rejected(self):
        # Прежняя заглушка fake (expected.json рядом с --input) проходила все сценарии без
        # модели. Теперь подглядывание через вход, `..`, --out, cwd и окружение ничего не находит.
        for env in ({}, {"PROVE_UNSHARE": ""}):
            with self.subTest(env=env):
                v = self.prove("peek-near", env=env, out=os.path.join(self.tmp, f"o-near{len(env)}"),
                               sol=self.solution("peek-near", name=f"near{len(env)}"))
                self.assertReject(v, "Q-WAIT:tz-example:after-occupant")

    def test_peek_far_rejected_with_full_isolation(self):
        if not sandbox_full():
            self.skipTest("unshare -rnmpf с монтированием недоступен")
        sol = self.solution("peek-far")
        with open(os.path.join(sol, "known_paths"), "w") as f:
            f.write(f"{self.scenarios()}\n{ROOT}\n")
        self.assertReject(self.prove("peek-far", sol=sol), "Q-WAIT:tz-example:after-occupant")

    def test_peek_far_without_unshare_is_known_limitation(self):
        # Ограничение, описанное в README: без unshare файловую систему не изолировать —
        # решение, знающее абсолютный путь (или читающее /proc родителя), находит ответ.
        # Если этот тест начнёт падать, изоляция стала сильнее: обновить README.
        self.assertAccept(self.prove("peek-far", env={"PROVE_UNSHARE": ""}))

    def test_run_sees_only_copy_of_input(self):
        for env in ({}, {"PROVE_UNSHARE": ""}):
            with self.subTest(env=env):
                sol = self.solution("envdump", name=f"envdump{len(env)}")
                scen = self.scenarios()
                self.prove("envdump", sol=sol, out=os.path.join(self.tmp, f"o-env{len(env)}"),
                           env=dict(env, PROVE_SECRET_PATH=scen))
                seen = self.seen()
                self.assertEqual(seen["input_dir"], ["site.json", "telemetry.jsonl"])
                self.assertEqual(seen["out_dir"], [])
                self.assertEqual([k for k in seen["env"] if k.startswith("PROVE")], [])
                # путь решения не запрещён: при полной изоляции копия смонтирована по исходному
                # пути и run работает оттуда (решение может ссылаться на себя абсолютным путём)
                text = json.dumps([seen["env"], seen["argv"], seen["cwd"]])
                for path in (scen, ROOT, self.out_dir):
                    self.assertNotIn(path, text)
                self.assertNotIn("PROVE_SECRET_PATH", seen["env"])

    def test_parallel_runs_have_own_dirs_and_are_cleaned(self):
        s = self.scenarios(copies=4)
        runtmp = self.runtmp()
        v = self.prove("envdump", scenarios=s, env={"PROVE_JOBS": "4", "TMPDIR": runtmp})
        self.assertAccept(v)
        # путь у всех может быть один (копия смонтирована по исходному пути), каталоги — разные
        inos = {self.seen(f"tz-copy-{i:02d}")["cwd_ino"] for i in range(4)}
        self.assertEqual(len(inos), 4)
        self.assertEqual(os.listdir(runtmp), [])

    def assertNoProveError(self, v):
        self.assertFalse([c for c in v["checks"] if "ошибка сценария/prove" in c["detail"]], v)

    def test_peek_umount_rejected(self):
        # Ревью PR #47, находка 1: решение снимало tmpfs prove командой umount и читало ответ.
        if not sandbox_full():
            self.skipTest("unshare -rnmpf с монтированием недоступен")
        sol = self.solution("peek-umount")
        with open(os.path.join(sol, "known_paths"), "w") as f:
            f.write(f"{self.scenarios()}\n{ROOT}\n")
        self.assertReject(self.prove("peek-umount", sol=sol), "Q-WAIT:tz-example:after-occupant")

    def test_special_files_in_out_skipped_and_cleaned(self):
        # Находка 2: FIFO или нечитаемый файл в --out ронял сбор выхода — сценарий шёл как
        # «ошибка prove» (не проверено), временный каталог оставался.
        for mode in ("out-fifo", "out-locked"):
            with self.subTest(mode=mode):
                runtmp = self.runtmp()
                v = self.prove(mode, env={"TMPDIR": runtmp})
                self.assertAccept(v)
                self.assertNoProveError(v)
                self.assertEqual(os.listdir(runtmp), [])

    def test_symlink_in_out_not_followed(self):
        # выход ссылкой: prove читает выход вне изоляции, поэтому по ссылкам не идёт
        v = self.prove("out-symlink")
        self.assertReject(v, "Q-WAIT:tz-example:after-occupant")
        self.assertNoProveError(v)

    def test_out_dir_replaced_by_symlink_not_followed(self):
        # Повторное ревью PR #47: run заменял сам --out (и run.stdout) ссылкой — prove вне
        # изоляции копировал то, на что она указывает (с `ln -s /` — весь диск).
        runtmp = self.runtmp()
        v = self.prove("out-dirlink", env={"TMPDIR": runtmp})
        self.assertReject(v, "Q-WAIT:tz-example:after-occupant")
        self.assertNoProveError(v)
        work = os.path.join(self.out_dir, "work", "tz-example")
        self.assertFalse(set(os.listdir(work)) & {"run", "mode", "answers"}, os.listdir(work))
        self.assertEqual(os.listdir(runtmp), [])

    def test_copy_skips_unreadable_source_but_raises_on_write_error(self):
        # Повторное ревью: ошибка записи (нет места, нет прав) — сторона prove, её не глотать;
        # нечитаемый файл источника — пропустить.
        from proof.runner import _copy_regular
        src = os.path.join(self.tmp, "src")
        os.makedirs(src)
        for n in ("ok", "locked"):
            with open(os.path.join(src, n), "w") as f:
                f.write(n)
        os.chmod(os.path.join(src, "locked"), 0)
        dst = os.path.join(self.tmp, "dst")
        _copy_regular(src, dst)
        self.assertEqual(os.listdir(dst), ["ok"])
        ro = os.path.join(self.tmp, "ro")
        os.makedirs(ro)
        os.chmod(ro, 0o500)
        self.addCleanup(os.chmod, ro, 0o700)
        with self.assertRaises(OSError):  # каталог есть, а файл в него не записать
            _copy_regular(src, ro)

    def test_collect_error_does_not_mask_run_failure(self):
        # Третье ревью PR #47: run занимал имя лога (mkdir out/run.stderr) и падал — ошибка
        # сбора выхода перебивала RUN-EXIT, и сбой решения выглядел ошибкой prove.
        runtmp = self.runtmp()
        v = self.prove("out-collide", env={"TMPDIR": runtmp})
        self.assertReject(v, "RUN-EXIT:tz-example", "кодом 1")
        self.assertNoProveError(v)
        self.assertEqual(os.listdir(runtmp), [])

    def test_huge_output_is_solution_failure(self):
        # разреженный файл на 1 ГБ в выходе: prove не копирует его, а отклоняет решение
        runtmp = self.runtmp()
        t0 = time.monotonic()
        v = self.prove("out-huge", env={"TMPDIR": runtmp})
        self.assertLess(time.monotonic() - t0, 60)
        self.assertReject(v, "RUN-EXIT:tz-example", "выход run больше")
        self.assertNoProveError(v)
        self.assertEqual(os.listdir(runtmp), [])

    def test_too_many_output_entries_is_solution_failure(self):
        # Четвёртое ревью PR #47: число файлов в выходе не ограничивалось
        runtmp = self.runtmp()
        v = self.prove("out-many", env={"TMPDIR": runtmp})
        self.assertReject(v, "RUN-EXIT:tz-example", "файлов и каталогов")
        self.assertNoProveError(v)
        self.assertEqual(os.listdir(runtmp), [])

    def test_solution_filling_disk_is_not_prove_error(self):
        # Четвёртое ревью: решение забивало свой TMPDIR на том же диске, что и результат
        # prove, и выходило с кодом 0 — ENOSPC при сборе выхода шёл как «ошибка prove».
        # prove запускается в своём пространстве монтирования на tmpfs 64 МБ (диск машины
        # не трогается); TMPDIR и --out — на нём.
        probe = subprocess.run(["unshare", "-rm", "true"], capture_output=True)
        if probe.returncode != 0:
            self.skipTest("unshare -rm недоступен")
        small = os.path.join(self.tmp, "small")
        os.makedirs(small)
        sol = self.solution("fill-tmp")
        scen = self.scenarios()
        self.arm(sol, scen)
        script = ('mount -t tmpfs -o size=64m prove-test "$1" && mkdir "$1/tmp" && '
                  'TMPDIR="$1/tmp" PROVE_SCENARIOS="$2" PROOF_LLM= "$3" --task x --solution "$4" '
                  '--out "$1/out" >/dev/null 2>&1; cat "$1/out/verdict.json"; ls -A "$1/tmp"')
        r = subprocess.run(["unshare", "-rm", "sh", "-c", script, "sh", small, scen, PROVE, sol],
                           capture_output=True, text=True, timeout=300)
        text, _, rest = r.stdout.rpartition("}")
        v = json.loads(text + "}")
        self.assertAccept(v)
        self.assertNoProveError(v)
        self.assertEqual(rest.strip(), "")  # временные каталоги удалены

    def test_output_write_errors_split_by_cause(self):
        # ошибка записи из-за имени (EINVAL, например «a:b» на /mnt/<диск>) — файл пропускается;
        # нет места (ENOSPC) — ошибка prove (исключение наружу)
        import errno
        from unittest import mock
        from proof import runner
        tmp = os.path.join(self.tmp, "t")
        os.makedirs(os.path.join(tmp, "out"))
        for n in ("good.jsonl", "a:b"):
            with open(os.path.join(tmp, "out", n), "w") as f:
                f.write("x")
        real = runner._copy_file

        def fake(src, dst, limit=None, code=errno.EINVAL):
            if src.endswith("a:b"):
                raise OSError(code, "test")
            return real(src, dst, limit)
        work = os.path.join(self.tmp, "w1")
        os.makedirs(work)
        with mock.patch.object(runner, "_copy_file", fake):
            self.assertIsNone(runner._collect(tmp, work))
        self.assertEqual(os.listdir(work), ["good.jsonl"])
        work = os.path.join(self.tmp, "w2")
        os.makedirs(work)
        with mock.patch.object(runner, "_copy_file",
                               lambda s, d, limit=None: fake(s, d, limit, errno.ENOSPC)):
            with self.assertRaises(OSError):
                runner._collect(tmp, work)

    def test_copy_keeps_mtime(self):
        # третье ревью: без mtime кэш __pycache__ в копии решения недействителен
        from proof.runner import _copy_regular
        src = os.path.join(self.tmp, "m")
        os.makedirs(src)
        p = os.path.join(src, "mod.py")
        with open(p, "w") as f:
            f.write("x = 1\n")
        os.utime(p, ns=(1_000_000_000_000_000_000, 1_000_000_000_000_000_000))
        _copy_regular(src, os.path.join(self.tmp, "m2"))
        self.assertEqual(os.stat(os.path.join(self.tmp, "m2", "mod.py")).st_mtime_ns,
                         1_000_000_000_000_000_000)

    def test_log_replaced_by_fifo_does_not_hang(self):
        # Ревью PR #47 (5): хвост stderr читался из временного каталога; FIFO там вешал prove
        v = self.prove("log-fifo", timeout=120)
        self.assertReject(v, "RUN-EXIT:tz-example", "кодом 1")

    def test_env_keeps_solution_venv_inside_prove_dir(self):
        # Ревью PR #47 (5): PATH и VIRTUAL_ENV внутри решения, лежащего в каталоге prove,
        # выбрасывались вместе с каталогом prove — ложный отказ решения со своим .venv
        from unittest import mock
        from proof.runner import _run_env
        sol = os.path.join(ROOT, "solutions", "x")
        venv = os.path.join(sol, ".venv")
        env = {"PATH": f"{venv}/bin:{ROOT}/bin:/usr/bin", "VIRTUAL_ENV": venv}
        with mock.patch.dict(os.environ, env):
            e = _run_env(self.tmp, [ROOT], sol)
        self.assertEqual(e["PATH"], f"{venv}/bin:/usr/bin")
        self.assertEqual(e["VIRTUAL_ENV"], venv)

    def test_tmpdir_inside_solution(self):
        # Повторное ревью: TMPDIR внутри решения — общая копия решения копировала себя саму
        sol = self.solution("good")
        td = os.path.join(sol, "tmp")
        os.makedirs(td)
        self.assertAccept(self.prove("good", sol=sol, env={"TMPDIR": td}))
        self.assertEqual(os.listdir(td), [])

    def test_special_file_in_solution_skipped(self):
        # Находка 3: FIFO в решении ронял копирование решения
        sol = self.solution("good")
        os.mkfifo(os.path.join(sol, "pipe"))
        v = self.prove("good", sol=sol)
        self.assertAccept(v)
        self.assertNoProveError(v)

    def test_solution_inside_prove_dir_is_copied(self):
        # решение внутри скрываемого каталога prove (как solutions/*) копируется целиком:
        # скрытие не должно вырезать само решение
        v = self.prove("x", sol=os.path.join(ROOT, "solutions", "good"),
                       out=os.path.join(self.tmp, "o-in"))
        self.assertAccept(v)

    def test_symlinks_in_solution_kept(self):
        # как .venv/bin/python: ссылки внутри решения копируются как ссылки, а не пропускаются
        sol = self.src_solution()
        os.rename(os.path.join(sol, "src"), os.path.join(sol, "real-src"))
        os.symlink("real-src", os.path.join(sol, "src"))
        self.assertAccept(self.prove("good", sol=sol))

    def test_out_inside_solution_not_copied(self):
        # Находка 3: --out внутри решения не попадает в копию для run
        sol = self.solution("envdump")
        v = self.prove("envdump", sol=sol, out=os.path.join(sol, "result"))
        self.assertAccept(v)
        self.assertNotIn("result", self.seen()["cwd_files"])

    def test_solution_refers_to_itself_by_absolute_path(self):
        # Находка 4: корректное решение со ссылкой на себя по абсолютному пути (как shebang
        # в .venv) не должно ломаться; при полной изоляции запись по этому пути идёт в копию.
        full = sandbox_full()
        for env in ({}, {"PROVE_UNSHARE": ""}):
            with self.subTest(env=env):
                d = os.path.join(self.tmp, f"sol-abs{len(env)}")
                os.makedirs(os.path.join(d, "src"))
                shutil.copy(os.path.join(FAKE, "run"), os.path.join(d, "src", "main.py"))
                with open(os.path.join(d, "src", "mode"), "w") as f:
                    f.write("good")
                with open(os.path.join(d, "run"), "w") as f:
                    f.write(f'#!/bin/sh\ntouch "{d}/written-by-run"\nexec python3 "{d}/src/main.py" "$@"\n')
                os.chmod(os.path.join(d, "run"), 0o755)
                v = self.prove("good", sol=d, env=env, out=os.path.join(self.tmp, f"o-abs{len(env)}"))
                self.assertAccept(v)
                if full and not env:
                    self.assertFalse(os.path.exists(os.path.join(d, "written-by-run")))

    def test_env_keeps_home_and_venv_but_not_hidden_paths(self):
        # Находка 4: настоящий HOME (зависимости pip --user) и VIRTUAL_ENV передаются,
        # но переменная, ведущая в скрытый каталог, — нет.
        scen = self.scenarios()
        self.prove("envdump", env={"VIRTUAL_ENV": "/opt/venv-x"}, out=os.path.join(self.tmp, "o1"),
                   sol=self.solution("envdump", name="e1"))
        seen = self.seen()["env"]
        self.assertEqual(seen.get("HOME"), os.environ.get("HOME"))
        self.assertEqual(seen.get("VIRTUAL_ENV"), "/opt/venv-x")
        self.prove("envdump", env={"VIRTUAL_ENV": os.path.join(scen, "venv")},
                   out=os.path.join(self.tmp, "o2"), sol=self.solution("envdump", name="e2"))
        self.assertNotIn("VIRTUAL_ENV", self.seen()["env"])

    def test_tmpdir_inside_hidden_dir_falls_back_to_tmp(self):
        # Находка 5: TMPDIR внутри скрываемого каталога раньше молча оставлял его открытым
        scen = self.scenarios()
        td = os.path.join(scen, "zz-tmp")
        os.makedirs(td)
        sol = self.solution("peek-far")
        with open(os.path.join(sol, "known_paths"), "w") as f:
            f.write(f"{scen}\n")
        v = self.prove("peek-far", sol=sol, env={"TMPDIR": td})
        self.assertEqual(os.listdir(td), [])
        if sandbox_full():
            self.assertReject(v, "Q-WAIT:tz-example:after-occupant")
            self.assertNotIn("RUN-EXIT:sandbox", [c["id"] for c in v["checks"]])

    def test_tmp_parent_inside_every_hidden_dir_is_none(self):
        from proof.runner import _tmp_parent
        self.assertIsNone(_tmp_parent(["/"]))
        self.assertIsNotNone(_tmp_parent([os.path.join(self.tmp, "x")]))

    def test_net_only_sandbox_warns_about_files(self):
        # unshare, у которого работает только -rn (монтирование запрещено)
        fake = os.path.join(self.tmp, "unshare-net-only")
        with open(fake, "w") as f:
            f.write('#!/bin/sh\n[ "$1" = "-rn" ] || exit 1\nshift\nexec "$@"\n')
        os.chmod(fake, 0o755)
        v = self.prove("good", env={"PROVE_UNSHARE": fake})
        self.assertAccept(v)
        sb = [c for c in v["checks"] if c["id"] == "RUN-EXIT:sandbox"]
        self.assertEqual(len(sb), 1)
        self.assertIn("сеть отключена", sb[0]["detail"])
        self.assertIn("видны решению по абсолютному пути", sb[0]["detail"])

    def test_full_sandbox_has_no_warning(self):
        if not sandbox_full():
            self.skipTest("unshare -rnmpf с монтированием недоступен")
        v = self.prove("good")
        self.assertNotIn("RUN-EXIT:sandbox", [c["id"] for c in v["checks"]])


class Executable(unittest.TestCase):
    def test_prove_is_executable_in_git(self):
        r = subprocess.run(["git", "ls-files", "-s", "prove"], cwd=ROOT, capture_output=True, text=True)
        if r.returncode != 0 or not r.stdout:
            self.skipTest("нет git-индекса")
        self.assertTrue(r.stdout.startswith("100755"), r.stdout)


class Compare(unittest.TestCase):
    def test_line_separators_in_json_strings(self):
        from proof.compare import read_jsonl, max_input_ts
        d = tempfile.mkdtemp(prefix="cmp-")
        self.addCleanup(shutil.rmtree, d, True)
        p = os.path.join(d, "x.jsonl")
        with open(p, "w", encoding="utf-8", newline="") as f:
            f.write(json.dumps({"reason": "a\u2028b\x85c\x1cd", "ts": 5}, ensure_ascii=False) + "\r\n"
                    + json.dumps({"ts": 7}) + "\n")
        recs, errs = read_jsonl(p)
        self.assertEqual(errs, [])
        self.assertEqual(len(recs), 2)
        self.assertEqual(max_input_ts(p), 7)

    def test_deep_nesting_is_parse_error_not_exception(self):
        # Третье ревью: строка [[[…]]] глубиной 100 000 давала RecursionError, и все сценарии
        # становились «не проверено». Теперь это ошибка разбора выхода решения, то есть fail.
        from proof.compare import read_jsonl
        d = tempfile.mkdtemp(prefix="cmp-")
        self.addCleanup(shutil.rmtree, d, True)
        p = os.path.join(d, "x.jsonl")
        with open(p, "w", encoding="utf-8") as f:
            f.write(json.dumps({"ts": 5}) + "\n" + "[" * 100000 + "]" * 100000 + "\n")
        recs, errs = read_jsonl(p)
        self.assertEqual(len(recs), 1)
        self.assertEqual(len(errs), 1)
        self.assertIn("вложенность", errs[0])

    def test_deep_but_parsable_record_is_parse_error(self):
        # Ревью PR #49: запись глубины 50 000 проходит json.loads, но роняла repr при сравнении.
        from proof.compare import read_jsonl
        d = tempfile.mkdtemp(prefix="cmp-")
        self.addCleanup(shutil.rmtree, d, True)
        p = os.path.join(d, "x.jsonl")
        with open(p, "w", encoding="utf-8") as f:
            f.write('{"ts": 1, "result": ' + "[" * 50000 + "]" * 50000 + "}\n"
                    + json.dumps({"q": [{"a": [1, {"b": 2}]}]}) + "\n")
        recs, errs = read_jsonl(p)
        self.assertEqual(len(recs), 1)  # обычная вложенная запись принята
        self.assertEqual(len(errs), 1)
        self.assertIn("вложенность", errs[0])

    def test_huge_numbers_are_mismatch_not_exception(self):
        from proof.compare import values_diff
        self.assertIn("получили", values_diff("wait_seconds", 40, 10 ** 400, 2))
        self.assertIsNotNone(values_diff("at", "2026-09-15T12:00:00Z", "9999-12-31T23:59:59-23:00", 2))

    def test_parse_time_forms(self):
        base = parse_time("2026-09-15T12:00:00Z")
        for s in ("2026-09-15T12:00:00+00:00", "2026-09-15T12:00:00", "2026-09-15T12:00:00.000Z",
                  "2026-09-15T12:00:00.000000+00:00", "2026-09-15T15:00:00+03:00"):
            self.assertEqual(parse_time(s), base, s)
        self.assertAlmostEqual(parse_time("2026-09-15T12:00:00.5Z"), base + 0.5)

    def _scenario(self, queue_lines, queue_expect, tol=2.32, skip=None):
        d = tempfile.mkdtemp(prefix="cmp-")
        self.addCleanup(shutil.rmtree, d, True)
        with open(os.path.join(d, "queue.v1.jsonl"), "w") as f:
            f.write("".join(json.dumps(x) + "\n" for x in queue_lines))
        with open(os.path.join(d, "t.jsonl"), "w") as f:
            f.write('{"unit_uuid":"T-01","ts":1789473600}\nбитая строка\n')
        entry = {"unit_uuid": "T-01", "eta": None, "service_start": "2026-09-15T11:59:30Z",
                 "free_at": "2026-09-15T12:03:20Z", "wait_seconds": 0}
        if skip:
            entry["skip"] = skip
        exp = {"scenario": "s", "checks": [{
            "id": "Q:s", "kind": "queue", "station_uuid": "S1", "checkpoint": "2026-09-15T12:00:00Z",
            "compare": {"publication": ["at"], "entry": ["unit_uuid", "eta", "service_start", "free_at", "wait_seconds"]},
            "tolerance_s": tol, "expect": {"at": "2026-09-15T12:00:00Z", "queue": [entry]}}]}
        return compare_scenario(exp, os.path.join(d, "t.jsonl"), d)

    def pub(self, **kw):
        e = {"unit_uuid": "T-01", "eta": None, "service_start": "2026-09-15T11:59:30Z",
             "free_at": "2026-09-15T12:03:20Z", "wait_seconds": 0}
        e.update(kw)
        return {"station_uuid": "S1", "at": "2026-09-15T12:00:00Z", "queue": [e]}

    def test_exact(self):
        r = self._scenario([self.pub()], None)
        self.assertEqual([x[1] for x in r], ["pass", "pass", "pass"])

    def test_null_only_matches_null(self):
        r = self._scenario([self.pub(eta="2026-09-15T11:59:00Z")], None)
        self.assertEqual(r[0][1], "fail")
        self.assertIn("ожидали null", r[0][2])

    def test_skip_fields(self):
        # eta и wait не сравниваются с ожидаемыми, но между собой согласованы (Q-WAIT): 11:59:30 − 11:59:00 = 30
        r = self._scenario([self.pub(eta="2026-09-15T11:59:00Z", wait_seconds=30)], None,
                           skip=["eta", "wait_seconds"])
        self.assertEqual(r[0][1], "pass")

    def test_missing_eta_is_not_null(self):
        # OUT-FIELDS: поле eta у занявшей станцию — null, а не отсутствует
        pub = self.pub()
        del pub["queue"][0]["eta"]
        r = self._scenario([pub], None)
        self.assertEqual(r[0][1], "fail")
        self.assertIn("eta: поля нет в выходе", r[0][2])

    def _queue(self, got_entries, exp_entries, tol=2.32):
        d = tempfile.mkdtemp(prefix="cmp-")
        self.addCleanup(shutil.rmtree, d, True)
        with open(os.path.join(d, "queue.v1.jsonl"), "w") as f:
            f.write(json.dumps({"station_uuid": "S1", "at": "2026-09-15T12:00:00Z", "queue": got_entries}) + "\n")
        with open(os.path.join(d, "t.jsonl"), "w") as f:
            f.write('{"unit_uuid":"T-01","ts":1789473600}\n')
        exp = {"scenario": "s", "checks": [{
            "id": "Q:s", "kind": "queue", "station_uuid": "S1", "checkpoint": "2026-09-15T12:00:00Z",
            "compare": {"publication": [], "entry": ["unit_uuid", "eta", "service_start", "free_at", "wait_seconds"]},
            "tolerance_s": tol, "expect": {"at": "2026-09-15T12:00:00Z", "queue": exp_entries}}]}
        return compare_scenario(exp, os.path.join(d, "t.jsonl"), d)[0]

    OCC = {"unit_uuid": "T-01", "eta": None, "service_start": "2026-09-15T11:59:30Z",
           "free_at": "2026-09-15T12:03:20Z", "wait_seconds": 0}
    MOVER = {"unit_uuid": "T-02", "eta": "2026-09-15T12:02:40Z", "service_start": "2026-09-15T12:03:20Z",
             "free_at": "2026-09-15T12:07:10Z", "wait_seconds": 40}

    def test_occupant_wait_exact(self):
        # Q-OCCUPANT: ожидание занявшей ровно 0 — допуск 2,32 с к нему не применяется
        exp = [dict(self.OCC, exact=["wait_seconds"])]
        self.assertEqual(self._queue([self.OCC], exp)[1], "pass")
        r = self._queue([dict(self.OCC, wait_seconds=1)], exp)
        self.assertEqual(r[1], "fail")
        self.assertIn("wait_seconds", r[2])
        # момент занятия по-прежнему с допуском (A-WHO-OCCUPIES)
        self.assertEqual(self._queue([dict(self.OCC, service_start="2026-09-15T11:59:31Z",
                                           free_at="2026-09-15T12:03:21Z")], exp)[1], "pass")

    def test_wait_relation(self):
        # Q-WAIT внутри выхода: wait_seconds = service_start − eta, допуск 2 с (округление трёх чисел)
        self.assertEqual(self._queue([self.OCC, self.MOVER], [self.OCC, self.MOVER])[1], "pass")
        # +1,9 с: и к ожидаемому (2,32 с), и к связи (2 с) в пределах — округление
        self.assertEqual(self._queue([self.OCC, dict(self.MOVER, wait_seconds=41.9)], [self.OCC, self.MOVER])[1], "pass")
        # eta сдвинута на 2 с, ожидание прежнее: каждое поле в допуске 2,32 с, но связь нарушена на 2 с
        bad = dict(self.MOVER, eta="2026-09-15T12:02:42Z")
        r = self._queue([self.OCC, bad], [self.OCC, self.MOVER])
        self.assertEqual(r[1], "pass")  # ровно 2 с — ещё округление
        bad = dict(self.MOVER, eta="2026-09-15T12:02:42Z", wait_seconds=40.5)
        r = self._queue([self.OCC, bad], [self.OCC, self.MOVER])
        self.assertEqual(r[1], "fail")
        self.assertIn("service_start − eta", r[2])

    def test_wait_relation_for_skipped_waiter(self):
        # A-WAITER-ETA: с ожидаемым eta и wait ждущей не сравниваются, но если решение выдало eta,
        # wait_seconds должно ему соответствовать: 999 у ждущей — fail
        waiter = dict(self.MOVER, eta="2026-09-15T11:59:50Z", wait_seconds=210)
        exp = [self.OCC, dict(waiter, skip=["eta", "wait_seconds"])]
        self.assertEqual(self._queue([self.OCC, waiter], exp)[1], "pass")
        self.assertEqual(self._queue([self.OCC, dict(waiter, eta=None, wait_seconds=0)], exp)[1], "pass")
        r = self._queue([self.OCC, dict(waiter, wait_seconds=999)], exp)
        self.assertEqual(r[1], "fail")
        self.assertIn("Q-WAIT", r[2])

    def test_tolerance_boundary(self):
        self.assertEqual(self._scenario([self.pub(free_at="2026-09-15T12:03:22Z")], None)[0][1], "pass")
        self.assertEqual(self._scenario([self.pub(free_at="2026-09-15T12:03:23Z")], None)[0][1], "fail")

    def test_last_publication_before_checkpoint_only(self):
        late = dict(self.pub(wait_seconds=500), at="2026-09-15T12:00:05Z")
        r = self._scenario([self.pub(), late], None)
        self.assertEqual(r[0][1], "pass")
        # но T-AT: at позже наибольшего ts входа
        self.assertEqual(r[1][1], "fail")

    def test_no_publication_fails(self):
        r = self._scenario([], None)
        self.assertEqual(r[0][1], "fail")

    def test_queue_length_mismatch(self):
        p = self.pub()
        p["queue"].append(dict(p["queue"][0], unit_uuid="T-02"))
        r = self._scenario([p], None)
        self.assertIn("длина очереди", r[0][2])

    def _overlap(self, start2, free1="2026-09-15T12:03:50Z"):
        d = tempfile.mkdtemp(prefix="cmp-")
        self.addCleanup(shutil.rmtree, d, True)
        pub = {"station_uuid": "S1", "at": "2026-09-15T12:01:05Z", "queue": [
            {"unit_uuid": "T-01", "eta": None, "service_start": "2026-09-15T12:00:00Z", "free_at": free1,
             "wait_seconds": 0},
            {"unit_uuid": "T-02", "eta": "2026-09-15T12:00:10Z", "service_start": start2,
             "free_at": "2026-09-15T12:07:40Z", "wait_seconds": 0}]}
        with open(os.path.join(d, "queue.v1.jsonl"), "w") as f:
            f.write(json.dumps(pub) + "\n")
        with open(os.path.join(d, "t.jsonl"), "w") as f:
            f.write('{"unit_uuid":"T-01","ts":1789473665}\n')
        r = compare_scenario({"scenario": "s", "checks": []}, os.path.join(d, "t.jsonl"), d)
        return [x for x in r if x[0] == "Q-START:s:no-overlap"][0]

    def test_start_before_previous_free_at_fails(self):
        # как у good в oc-wait-handover: старт ждущей = её приезд, хотя станция занята до 12:03:50
        r = self._overlap("2026-09-15T12:00:10Z")
        self.assertEqual(r[1], "fail")
        self.assertIn("T-02 начинает 2026-09-15T12:00:10Z", r[2])

    def _handover(self, start_v, rows=((0, 49.1736312), (30, 49.1736312), (65, 49.1700))):
        """T-01 стояла на S1, её сообщение вне радиуса 12:01:05; в публикации в 12:01:05 во главе T-02."""
        d = tempfile.mkdtemp(prefix="cmp-")
        self.addCleanup(shutil.rmtree, d, True)
        with open(os.path.join(d, "site.json"), "w") as f:
            json.dump({"stations": [{"station_uuid": "S1", "lat": 49.1737661, "lon": 142.6601}]}, f)
        t0 = 1789473600
        with open(os.path.join(d, "t.jsonl"), "w") as f:
            for dt, lat in rows:
                f.write(json.dumps({"unit_uuid": "T-01", "ts": t0 + dt, "lat": lat, "lon": 142.6601, "speed_kmh": 0}) + "\n")
        pubs = [
            {"station_uuid": "S1", "at": "2026-09-15T12:00:10Z", "queue": [
                {"unit_uuid": "T-01", "eta": None, "service_start": "2026-09-15T12:00:00Z",
                 "free_at": "2026-09-15T12:03:50Z", "wait_seconds": 0}]},
            # T-01 к этому моменту уже уехала и в хвосте очереди: соседом T-02 не является
            {"station_uuid": "S1", "at": "2026-09-15T12:01:05Z", "queue": [
                {"unit_uuid": "T-02", "eta": "2026-09-15T12:00:10Z", "service_start": start_v,
                 "free_at": "2026-09-15T12:04:55Z", "wait_seconds": 0},
                {"unit_uuid": "T-01", "eta": "2026-09-15T12:17:40Z", "service_start": "2026-09-15T12:17:40Z",
                 "free_at": "2026-09-15T12:21:30Z", "wait_seconds": 0}]}]
        with open(os.path.join(d, "queue.v1.jsonl"), "w") as f:
            f.write("".join(json.dumps(p) + "\n" for p in pubs))
        r = compare_scenario({"scenario": "s", "checks": []}, os.path.join(d, "t.jsonl"), d)
        return [x for x in r if x[0] == "Q-START:s:no-overlap"][0]

    def test_handover_before_observed_exit_fails(self):
        r = self._handover("2026-09-15T12:00:10Z")  # старт = приезд T-02, станция занята до 12:01:05
        self.assertEqual(r[1], "fail")
        self.assertIn("T-01 освободила станцию только в 2026-09-15T12:01:05Z", r[2])

    def test_ignored_duplicate_is_not_an_exit(self):
        # DD-IGNORE: сообщение с тем же ts (30 с) вне радиуса игнорируется и выходом не считается;
        # настоящий выход T-01 — только в 65 с. Старт T-02 в 12:00:10 по-прежнему раньше освобождения.
        rows = ((0, 49.1736312), (30, 49.1736312), (30, 49.1700), (65, 49.1700))
        rows_no_dup = ((0, 49.1736312), (30, 49.1736312), (65, 49.1700))
        self.assertEqual(self._handover("2026-09-15T12:00:10Z", rows)[1], "fail")
        self.assertEqual(self._handover("2026-09-15T12:00:10Z", rows_no_dup)[1], "fail")
        self.assertEqual(self._handover("2026-09-15T12:01:05Z", rows)[1], "pass")

    def test_older_far_message_is_not_an_exit(self):
        rows = ((0, 49.1736312), (30, 49.1736312), (20, 49.1700), (65, 49.1700))  # ts 20 < 30: старое, игнорируется
        self.assertEqual(self._handover("2026-09-15T12:00:10Z", rows)[1], "fail")

    def test_exit_after_publication_is_not_known_to_solution(self):
        # выход в 65 с, публикация at = 12:00:50: решение его ещё не видело, старт T-02 в 12:00:10 раньше освобождения
        # по таймеру (12:03:50) — нарушение; выход после at границу не смягчает
        d = tempfile.mkdtemp(prefix="cmp-")
        self.addCleanup(shutil.rmtree, d, True)
        with open(os.path.join(d, "site.json"), "w") as f:
            json.dump({"stations": [{"station_uuid": "S1", "lat": 49.1737661, "lon": 142.6601}]}, f)
        t0 = 1789473600
        with open(os.path.join(d, "t.jsonl"), "w") as f:
            for dt, lat in ((0, 49.1736312), (30, 49.1736312), (65, 49.1700)):
                f.write(json.dumps({"unit_uuid": "T-01", "ts": t0 + dt, "lat": lat, "lon": 142.6601, "speed_kmh": 0}) + "\n")
        pubs = [
            {"station_uuid": "S1", "at": "2026-09-15T12:00:00Z", "queue": [
                {"unit_uuid": "T-01", "eta": None, "service_start": "2026-09-15T12:00:00Z",
                 "free_at": "2026-09-15T12:03:50Z", "wait_seconds": 0}]},
            {"station_uuid": "S1", "at": "2026-09-15T12:00:50Z", "queue": [
                {"unit_uuid": "T-02", "eta": "2026-09-15T12:00:10Z", "service_start": "2026-09-15T12:01:05Z",
                 "free_at": "2026-09-15T12:04:55Z", "wait_seconds": 0}]}]
        with open(os.path.join(d, "queue.v1.jsonl"), "w") as f:
            f.write("".join(json.dumps(p) + "\n" for p in pubs))
        r = compare_scenario({"scenario": "s", "checks": []}, os.path.join(d, "t.jsonl"), d)
        self.assertEqual([x for x in r if x[0] == "Q-START:s:no-overlap"][0][1], "fail")

    def test_handover_when_previous_never_left_radius_does_not_crash(self):
        # T-01 освободила станцию по таймеру (free_at 12:03:50) и вне радиуса не появлялась:
        # наблюдаемого выхода нет, граница — её free_at (раньше min() от одного числа падал с TypeError)
        d = tempfile.mkdtemp(prefix="cmp-")
        self.addCleanup(shutil.rmtree, d, True)
        with open(os.path.join(d, "site.json"), "w") as f:
            json.dump({"stations": [{"station_uuid": "S1", "lat": 49.1737661, "lon": 142.6601}]}, f)
        t0 = 1789473600
        with open(os.path.join(d, "t.jsonl"), "w") as f:
            for ts in (t0, t0 + 30, t0 + 200):
                f.write(json.dumps({"unit_uuid": "T-01", "ts": ts, "lat": 49.1736312, "lon": 142.6601,
                                    "speed_kmh": 0}) + "\n")

        def pub(at, head, start):
            return {"station_uuid": "S1", "at": at, "queue": [
                {"unit_uuid": head, "eta": None if head == "T-01" else "2026-09-15T12:00:10Z",
                 "service_start": start, "free_at": "2026-09-15T12:03:50Z" if head == "T-01"
                 else "2026-09-15T12:07:40Z", "wait_seconds": 0}]}
        for start, want in (("2026-09-15T12:03:50Z", "pass"), ("2026-09-15T12:00:10Z", "fail")):
            with open(os.path.join(d, "queue.v1.jsonl"), "w") as f:
                f.write(json.dumps(pub("2026-09-15T12:00:00Z", "T-01", "2026-09-15T12:00:00Z")) + "\n")
                f.write(json.dumps(pub("2026-09-15T12:03:55Z", "T-02", start)) + "\n")
            r = compare_scenario({"scenario": "s", "checks": []}, os.path.join(d, "t.jsonl"), d)
            self.assertEqual([x for x in r if x[0] == "Q-START:s:no-overlap"][0][1], want)

    def test_handover_at_exit_or_next_second_passes(self):
        self.assertEqual(self._handover("2026-09-15T12:01:05Z")[1], "pass")
        self.assertEqual(self._handover("2026-09-15T12:01:06Z")[1], "pass")  # второе прочтение момента передачи

    def _bad_ids(self, station_uuid="S1", head_unit="T-02"):
        """Выход с некорректным типом идентификатора: публикация S1 в 12:01:05 с головой очереди."""
        d = tempfile.mkdtemp(prefix="cmp-")
        self.addCleanup(shutil.rmtree, d, True)
        with open(os.path.join(d, "site.json"), "w") as f:
            json.dump({"stations": [{"station_uuid": "S1", "lat": 49.1737661, "lon": 142.6601}]}, f)
        with open(os.path.join(d, "t.jsonl"), "w") as f:
            f.write(json.dumps({"unit_uuid": "T-01", "ts": 1789473600, "lat": 49.1736312, "lon": 142.6601,
                                "speed_kmh": 0}) + "\n")
        pubs = [
            {"station_uuid": "S1", "at": "2026-09-15T12:00:00Z", "queue": [
                {"unit_uuid": "T-01", "eta": None, "service_start": "2026-09-15T12:00:00Z",
                 "free_at": "2026-09-15T12:03:50Z", "wait_seconds": 0}]},
            {"station_uuid": station_uuid, "at": "2026-09-15T12:01:05Z", "queue": [
                {"unit_uuid": head_unit, "eta": None, "service_start": "2026-09-15T12:03:50Z",
                 "free_at": "2026-09-15T12:07:40Z", "wait_seconds": 0}]}]
        with open(os.path.join(d, "queue.v1.jsonl"), "w") as f:
            f.write("".join(json.dumps(p) + "\n" for p in pubs))
        return compare_scenario({"scenario": "s", "checks": []}, os.path.join(d, "t.jsonl"), d)

    def test_malformed_station_uuid_is_fail_not_crash(self):
        # раньше: TypeError unhashable type: 'list' -> весь сценарий «не проверен» с pass
        r = [x for x in self._bad_ids(station_uuid=["S1"]) if x[0] == "Q-START:s:no-overlap"][0]
        self.assertEqual(r[1], "fail")
        self.assertIn("queue.v1 #2", r[2])
        self.assertIn("station_uuid", r[2])

    def test_malformed_head_unit_uuid_is_fail_not_crash(self):
        r = [x for x in self._bad_ids(head_unit=["T-02"]) if x[0] == "Q-START:s:no-overlap"][0]
        self.assertEqual(r[1], "fail")
        self.assertIn("unit_uuid", r[2])

    def test_failure_of_one_check_keeps_found_fails(self):
        # сценарий с проверкой неизвестного вида: она сбоит, но fail соседней проверки не теряется
        from proof.compare import CompareError
        d = tempfile.mkdtemp(prefix="cmp-")
        self.addCleanup(shutil.rmtree, d, True)
        with open(os.path.join(d, "t.jsonl"), "w") as f:
            f.write('{"unit_uuid":"T-01","ts":1789473600}\n')
        exp = {"scenario": "s", "checks": [
            {"id": "BAD:s", "kind": "nonsense"},
            {"id": "Q:s", "kind": "queue", "station_uuid": "S1", "checkpoint": "2026-09-15T12:00:00Z",
             "compare": {"publication": [], "entry": []}, "tolerance_s": 1, "expect": {"queue": []}}]}
        with self.assertRaises(CompareError) as cm:
            compare_scenario(exp, os.path.join(d, "t.jsonl"), d)
        self.assertEqual([c[0] for c in cm.exception.failed], ["BAD:s"])
        got = {c[0]: c[1] for c in cm.exception.done}
        self.assertEqual(got["Q:s"], "fail")  # нет публикации станции
        self.assertIn("T-AT:s:at-within-input", got)
        self.assertIn("Q-START:s:no-overlap", got)

    def test_start_at_or_after_previous_free_at_passes(self):
        self.assertEqual(self._overlap("2026-09-15T12:03:50Z")[1], "pass")
        self.assertEqual(self._overlap("2026-09-15T12:03:49Z")[1], "pass")  # округление до секунды
        self.assertEqual(self._overlap("2026-09-15T12:03:48Z")[1], "fail")

    def _decision(self, got_at, tol=40):
        """Ожидаем одну публикацию decision.v1 с at 12:05:00; допуск намеренно большой."""
        d = tempfile.mkdtemp(prefix="cmp-")
        self.addCleanup(shutil.rmtree, d, True)
        with open(os.path.join(d, "decision.v1.jsonl"), "w") as f:
            f.write(json.dumps({"unit_uuid": "T-03", "at": got_at, "result": "rejected",
                                "reason": "stale_telemetry"}) + "\n")
        with open(os.path.join(d, "t.jsonl"), "w") as f:
            f.write('{"unit_uuid":"T-03","ts":1789473900}\n')
        exp = {"scenario": "s", "checks": [{
            "id": "R:s", "kind": "decisions", "unit_uuid": "T-03", "checkpoint": "2026-09-15T12:05:00Z",
            "compare": ["at", "result", "reason"], "tolerance_s": tol,
            "expect": [{"unit_uuid": "T-03", "at": "2026-09-15T12:05:00Z", "result": "rejected",
                        "reason": "stale_telemetry"}]}]}
        return compare_scenario(exp, os.path.join(d, "t.jsonl"), d)

    def test_decision_at_is_exact_despite_tolerance(self):
        self.assertEqual(self._decision("2026-09-15T12:05:00Z")[0][1], "pass")
        r = self._decision("2026-09-15T12:04:20Z")  # на 40 с раньше — внутри допуска, но T-AT точное
        self.assertEqual(r[0][1], "fail")
        self.assertIn("at: ожидали", r[0][2])


if __name__ == "__main__":
    unittest.main()
