#!/usr/bin/env python3
"""Подставная PROOF_LLM для тестов prove: промпт в stdin, ответ — в файл ANSWER_FILE.
Режим — переменная FAKE_LLM_MODE:
  grep     просматривает src/ в текущем каталоге: open( без Kafka -> fail SV-KAFKA-IN,
           datetime.now( / time.time( -> fail T-EVENT; углы: json.loads без try выше ->
           fail angle-stream.md:json-crash, commit( до json.loads -> fail
           angle-delivery.md:commit-before-processing, множество в памяти без
           OFFSET_BEGINNING -> fail angle-restart.md:state-lost; остальное pass
  canned   копирует файл из FAKE_LLM_ANSWER
  exit3    ничего не пишет, код выхода 3
  garbage  пишет мусор
  nofile   ничего не пишет, код 0
  canned3  как canned, но код выхода 3 (бюджет кончился после записи ответа)
  budget1  пишет в stdout «Exceeded USD budget», код выхода 1 (как настоящая claude -p)
  hang     спит, пока её не убьют
  noop     ничего не пишет, код 0 (как nofile)
  failonce первый вызов в этой копии падает (код 1), следующий работает как grep
  partialonce  первый вызов как partial, следующие как grep
  partial  пишет оборванный JSON: одна запись целая, вторая обрезана
Формат stdout — FAKE_LLM_FORMAT: text (по умолчанию), json, stream-json.
Стоимость вызова в json и stream-json — FAKE_LLM_COST (по умолчанию 0.01)."""
import json
import os
import re
import shutil
import sys

prompt = sys.stdin.read()
answer = re.search(r"^ANSWER_FILE: (.+)$", prompt, re.M).group(1).strip()
ids = re.findall(r"^- (\S+:static|angle-\S+)$", prompt, re.M)
mode = os.environ.get("FAKE_LLM_MODE", "grep")
with open("llm-saw-cwd.txt", "w") as f:  # проверка, что работаем в копии решения
    f.write(os.getcwd())
with open("llm-calls.txt", "a") as f:  # сколько раз prove вызвал LLM
    f.write("x")
with open("llm-args.txt", "a") as f:  # с каким потолком (--max-budget-usd) вызвали
    f.write(" ".join(sys.argv[1:]) + "\n")
cost = float(os.environ.get("FAKE_LLM_COST", "0.01"))
if mode == "failonce":
    if open("llm-calls.txt").read() == "x":
        if os.environ.get("FAKE_LLM_FORMAT") == "json":
            print(json.dumps({"type": "result", "is_error": True, "total_cost_usd": cost}))
        sys.exit(1)
    mode = "grep"
if mode == "partialonce":  # первый вызов — оборванный ответ, следующие — как grep
    mode = "partial" if open("llm-calls.txt").read() == "x" else "grep"


def grep():
    found = {}
    kafka = False
    for root, _, files in os.walk("src"):
        for name in sorted(files):
            path = os.path.join(root, name).replace(os.sep, "/")
            text = open(path, encoding="utf-8").read()
            lines = text.splitlines(True)
            for n, line in enumerate(lines, 1):
                if "Consumer(" in line:
                    kafka = True
                if re.search(r"\bopen\(", line):
                    found.setdefault("SV-KAFKA-IN:static", (path, n, line.strip()))
                if re.search(r"datetime\.now\(|time\.time\(", line):
                    found.setdefault("T-EVENT:static", (path, n, line.strip()))
                if "json.loads(" in line and not any("try:" in x for x in lines[max(0, n - 3):n - 1]):
                    found.setdefault("angle-stream.md:json-crash", (path, n, line.strip()))
                if ".commit(" in line and "json.loads(" not in "".join(lines[:n]):
                    found.setdefault("angle-delivery.md:commit-before-processing", (path, n, line.strip()))
                if re.search(r"= set\(\)", line) and "OFFSET_BEGINNING" not in text:
                    found.setdefault("angle-restart.md:state-lost", (path, n, line.strip()))
    if kafka:
        found.pop("SV-KAFKA-IN:static", None)
    checks = []
    for i in ids:
        if i in found:
            p, n, t = found[i]
            checks.append({"id": i, "status": "fail", "ref": f"{p}:{n}", "quote": t, "detail": t})
        else:
            checks.append({"id": i, "status": "pass", "detail": "ok"})
    return json.dumps({"checks": checks}, ensure_ascii=False)


if mode == "budget1":
    print("Error: Exceeded USD budget (0.02)")
    sys.exit(1)
if mode == "hang":
    import time
    time.sleep(1000)
text = None
if mode == "grep":
    text = grep()
elif mode in ("canned", "canned3"):
    text = open(os.environ["FAKE_LLM_ANSWER"], encoding="utf-8").read()
elif mode == "garbage":
    text = "это не JSON {{{"
elif mode == "partial":
    text = ('{"checks": [{"id": "SV-PYTHON:static", "status": "pass", "detail": "ok"}, '
            '{"id": "SV-KAFKA-IN:static", "status": "fa')
if text is not None:
    with open(answer, "w", encoding="utf-8") as f:
        f.write(text)

fmt = os.environ.get("FAKE_LLM_FORMAT", "text")
if fmt == "json":
    print(json.dumps({"type": "result", "result": "готово", "total_cost_usd": cost}))
elif fmt == "stream-json":
    print(json.dumps({"type": "system", "subtype": "init"}))
    print(json.dumps({"type": "result", "result": "готово", "total_cost_usd": cost}))
else:
    print("готово")
sys.exit(3 if mode in ("exit3", "canned3") else 0)
