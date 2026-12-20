"""Сервис: консьюмер telemetry.v1 -> Engine -> producer queue.v1 / decision.v1.

Клиент Kafka (confluent-kafka) импортируется только здесь и только при запуске
сервиса; модуль обработки (engine) о Kafka не знает.

Запуск: python -m vq.service   (переменные окружения — в README).
"""
from __future__ import annotations

import json
import logging
import os
import sys

from .config import Site
from .engine import make_engine

log = logging.getLogger("vq.service")

GROUP = os.environ.get("VQ_GROUP", "vq-processor")
BOOTSTRAP = os.environ.get("VQ_BOOTSTRAP", "localhost:9092")
INPUT_FILE = os.environ.get("VQ_INPUT_FILE", "telemetry.jsonl")
STATE_FILE = os.environ.get("VQ_STATE_FILE", "state.json")
SNAPSHOT_EVERY = int(os.environ.get("VQ_SNAPSHOT_EVERY", "1000"))  # сообщений, не секунд
BATCH = 200


def _load_snapshot():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _save_snapshot(engine, offsets: dict) -> None:
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"offsets": offsets, "engine": engine.snapshot()}, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, STATE_FILE)


def main() -> int:
    from confluent_kafka import Producer  # ленивый импорт

    logging.basicConfig(level=logging.INFO)
    site = Site.load(os.environ.get("VQ_SITE", "site.json"))
    engine = make_engine(site)

    snap = _load_snapshot()
    offsets: dict[str, int] = {}      # partition -> следующий offset для снимка
    if snap:
        engine.restore(snap["engine"])
        offsets = {k: int(v) for k, v in snap["offsets"].items()}

    producer = Producer({"bootstrap.servers": BOOTSTRAP, "enable.idempotence": True,
                         "acks": "all"})

    since_snapshot = 0
    try:
        with open(INPUT_FILE, encoding="utf-8", errors="replace") as fin:
            for n, line in enumerate(fin):
                if n < offsets.get("0", 0):
                    continue  # до снимка уже учтено
                try:
                    outputs = engine.handle_raw(line)
                except Exception:  # битое сообщение пропускаем, цикл не падает
                    log.exception("не удалось обработать строку %s", n)
                    outputs = []
                offsets["0"] = n + 1
                since_snapshot += 1
                for topic, key, value in outputs:
                    producer.produce(topic, key=key,
                                     value=json.dumps(value, ensure_ascii=False))
                if since_snapshot >= SNAPSHOT_EVERY:
                    producer.flush()
                    _save_snapshot(engine, offsets)
                    since_snapshot = 0
        producer.flush()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
