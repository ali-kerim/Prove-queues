"""Перегенерация сценариев: python3 -m generator.gen [--check]"""
import sys
from pathlib import Path

from .builder import site_bytes
from .definitions import SCENARIOS

SCENARIOS_DIR = Path(__file__).resolve().parent.parent / "scenarios"


def render(scenario):
    """Файлы, которые строит генератор: площадка, вход и expected.json (описание сценария + эталонный расчёт)."""
    return {"site.json": site_bytes(), "telemetry.jsonl": scenario.telemetry_bytes(),
            "expected.json": scenario.expected_bytes()}


def regenerate(root=SCENARIOS_DIR, check=False):
    """Пишет файлы сценариев; при check=True ничего не пишет. Возвращает список расхождений."""
    diffs = []
    for name, build in SCENARIOS.items():
        for fname, data in render(build()).items():
            p = Path(root) / name / fname
            if not p.is_file() or p.read_bytes() != data:
                diffs.append("%s/%s" % (name, fname))
                if not check:
                    p.parent.mkdir(parents=True, exist_ok=True)
                    with open(p, "wb") as f:
                        f.write(data)
    return diffs


def main(argv):
    check = "--check" in argv
    diffs = regenerate(check=check)
    for d in diffs:
        print(("расходится: " if check else "обновлено: ") + d)
    if check and diffs:
        print("запустите: python3 -m generator.gen")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
