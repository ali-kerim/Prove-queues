import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SCENARIOS = ROOT / "generator" / "scenarios"


def copy_scenario(name="tz-example"):
    """Копия сценария во временной папке; вызывающий удаляет её через shutil.rmtree(dst.parent)."""
    tmp = Path(tempfile.mkdtemp())
    dst = tmp / name
    shutil.copytree(SCENARIOS / name, dst)
    return dst


def write(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
