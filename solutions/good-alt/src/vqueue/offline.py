"""Прогон без Kafka: контракт `run --config --input --out`."""
import argparse
import json
import os
import sys

from .engine import DECISION_TOPIC, QUEUE_TOPIC, Engine
from .site import load_site


def main(argv=None):
    ap = argparse.ArgumentParser(prog="run")
    ap.add_argument("--config", required=True)
    ap.add_argument("--input", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)

    engine = Engine(load_site(args.config))
    os.makedirs(args.out, exist_ok=True)
    files = {QUEUE_TOPIC: open(os.path.join(args.out, "queue.v1.jsonl"), "w", encoding="utf-8"),
             DECISION_TOPIC: open(os.path.join(args.out, "decision.v1.jsonl"), "w", encoding="utf-8")}
    try:
        with open(args.input, encoding="utf-8", errors="replace") as src:
            for line in src:
                if not line.strip():
                    continue
                for topic, _key, value in engine.handle(line):
                    files[topic].write(json.dumps(value, ensure_ascii=False) + "\n")
    finally:
        for f in files.values():
            f.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
