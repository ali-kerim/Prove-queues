"""Прогон файла телеметрии без Kafka: та же Engine.handle_raw, что у консьюмера."""
from __future__ import annotations

import json
import os

from .config import Site
from .engine import TOPIC_DECISION, TOPIC_QUEUE, make_engine


def run_file(config_path: str, input_path: str, out_dir: str) -> None:
    engine = make_engine(Site.load(config_path))
    os.makedirs(out_dir, exist_ok=True)
    files = {TOPIC_QUEUE: "queue.v1.jsonl", TOPIC_DECISION: "decision.v1.jsonl"}
    with open(os.path.join(out_dir, files[TOPIC_QUEUE]), "w", encoding="utf-8", newline="\n") as fq, \
         open(os.path.join(out_dir, files[TOPIC_DECISION]), "w", encoding="utf-8", newline="\n") as fd, \
         open(input_path, encoding="utf-8", errors="replace") as fin:
        sinks = {TOPIC_QUEUE: fq, TOPIC_DECISION: fd}
        for line in fin:
            if not line.strip():
                continue
            try:
                outputs = engine.handle_raw(line)
            except Exception:  # одно сообщение не должно ронять прогон
                continue
            for topic, _key, value in outputs:
                sinks[topic].write(json.dumps(value, ensure_ascii=False) + "\n")
