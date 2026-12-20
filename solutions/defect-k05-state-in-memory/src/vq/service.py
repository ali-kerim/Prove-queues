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
IN_TOPIC = os.environ.get("VQ_IN_TOPIC", "telemetry.v1")
BATCH = 200


def main() -> int:
    from confluent_kafka import (Consumer, KafkaError, Producer,  # ленивый импорт
                                 TopicPartition)

    logging.basicConfig(level=logging.INFO)
    site = Site.load(os.environ.get("VQ_SITE", "site.json"))
    engine = make_engine(site)

    consumer = Consumer({
        "bootstrap.servers": BOOTSTRAP,
        "group.id": GROUP,
        "enable.auto.commit": False,
        "auto.offset.reset": "earliest",
    })
    producer = Producer({"bootstrap.servers": BOOTSTRAP, "enable.idempotence": True,
                         "acks": "all"})

    offsets: dict[str, int] = {}      # partition -> следующий offset для коммита
    consumer.subscribe([IN_TOPIC])
    try:
        while True:
            batch = consumer.consume(BATCH, timeout=1.0)
            if not batch:
                continue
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
                for topic, key, value in outputs:
                    producer.produce(topic, key=key,
                                     value=json.dumps(value, ensure_ascii=False))
            producer.flush()  # публикация доставлена ...
            # ... и только потом offset
            consumer.commit(offsets=[
                TopicPartition(IN_TOPIC, int(p), o)
                for p, o in offsets.items()], asynchronous=False)
    except KeyboardInterrupt:
        pass
    finally:
        consumer.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
