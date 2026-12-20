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
import time

from .config import Site
from .engine import make_engine

log = logging.getLogger("vq.service")

GROUP = os.environ.get("VQ_GROUP", "vq-processor")
BOOTSTRAP = os.environ.get("VQ_BOOTSTRAP", "localhost:9092")
IN_TOPIC = os.environ.get("VQ_IN_TOPIC", "telemetry.v1")
STATE_FILE = os.environ.get("VQ_STATE_FILE", "state.json")
SNAPSHOT_EVERY = int(os.environ.get("VQ_SNAPSHOT_EVERY", "1000"))  # сообщений, не секунд
BATCH = 200
FORCE_PUBLISH_S = 5  # секунд тишины до принудительной публикации очередей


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
    from confluent_kafka import (OFFSET_BEGINNING, Consumer, KafkaError, Producer,  # ленивый импорт
                                 TopicPartition)

    logging.basicConfig(level=logging.INFO)
    site = Site.load(os.environ.get("VQ_SITE", "site.json"))
    engine = make_engine(site)

    snap = _load_snapshot()
    offsets: dict[str, int] = {}      # partition -> следующий offset для снимка
    if snap:
        engine.restore(snap["engine"])
        offsets = {k: int(v) for k, v in snap["offsets"].items()}
    # До этих offset выход уже опубликован до падения: при проигрывании от снимка
    # состояние восстанавливается, а публикации подавляются.
    replay_until: dict[int, int] = {}

    consumer = Consumer({
        "bootstrap.servers": BOOTSTRAP,
        "group.id": GROUP,
        "enable.auto.commit": False,
        "auto.offset.reset": "earliest",
    })
    producer = Producer({"bootstrap.servers": BOOTSTRAP, "enable.idempotence": True,
                         "acks": "all"})

    def on_assign(c, parts):
        committed = c.committed(parts, timeout=30)
        for p in parts:
            replay_until[p.partition] = max(0, next(
                (x.offset for x in committed if x.partition == p.partition and x.offset >= 0), 0))
            p.offset = offsets.get(str(p.partition), OFFSET_BEGINNING)  # без снимка — с начала топика
        c.assign(parts)

    consumer.subscribe([IN_TOPIC], on_assign=on_assign)
    since_snapshot = 0
    last_rx = time.time()
    try:
        while True:
            batch = consumer.consume(BATCH, timeout=1.0)
            if not batch:
                if time.time() - last_rx > FORCE_PUBLISH_S:
                    # поток затих: принудительно пересчитываем очереди на «сейчас»
                    engine.now = int(time.time())
                    for topic, key, value in engine._publish_queues():
                        producer.produce(topic, key=key,
                                         value=json.dumps(value, ensure_ascii=False))
                    producer.flush()
                    last_rx = time.time()
                continue
            last_rx = time.time()
            for msg in batch:
                if msg.error():
                    if msg.error().code() != KafkaError._PARTITION_EOF:
                        log.error("kafka error: %s", msg.error())
                    continue
                try:
                    outputs = engine.handle_raw(msg.value())
                except Exception:  # битое сообщение пропускаем, цикл не падает
                    log.exception("не удалось обработать сообщение %s/%s",
                                  msg.partition(), msg.offset())
                    outputs = []
                offsets[str(msg.partition())] = msg.offset() + 1
                since_snapshot += 1
                if msg.offset() < replay_until.get(msg.partition(), 0):
                    continue  # уже опубликовано до рестарта
                for topic, key, value in outputs:
                    producer.produce(topic, key=key,
                                     value=json.dumps(value, ensure_ascii=False))
            producer.flush()  # публикация доставлена ...
            if since_snapshot >= SNAPSHOT_EVERY:
                _save_snapshot(engine, offsets)
                since_snapshot = 0
            # ... и только потом offset; при проигрывании от снимка назад не откатываем
            consumer.commit(offsets=[
                TopicPartition(IN_TOPIC, int(p), max(o, replay_until.get(int(p), 0)))
                for p, o in offsets.items()], asynchronous=False)
    except KeyboardInterrupt:
        pass
    finally:
        consumer.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
