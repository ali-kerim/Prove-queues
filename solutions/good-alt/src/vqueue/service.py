"""Процессор Kafka: telemetry.v1 -> queue.v1 + decision.v1.

Один процессор, одна консьюмер-группа, транзакция «читай-обработай-пиши»: выходы,
снимок состояния и офсеты входа фиксируются атомарно. Запуск:
    python -m vqueue.service --config site.json --bootstrap host:9092
"""
import argparse
import json
import logging
import os

from .engine import DECISION_TOPIC, QUEUE_TOPIC, Engine
from .site import load_site

IN_TOPIC = "telemetry.v1"
STATE_TOPIC = "vq.state.v1"     # compacted, 1 партиция, ключ "engine"
GROUP = "vq-processor"
SNAPSHOT_EVERY = 200            # сообщений между снимками

log = logging.getLogger("vqueue")


def _restore(engine, bootstrap):
    from confluent_kafka import Consumer, TopicPartition
    c = Consumer({"bootstrap.servers": bootstrap, "group.id": GROUP + "-restore",
                  "enable.auto.commit": False, "isolation.level": "read_committed"})
    try:
        lo, hi = c.get_watermark_offsets(TopicPartition(STATE_TOPIC, 0), timeout=10)
        if hi <= lo:
            return
        c.assign([TopicPartition(STATE_TOPIC, 0, hi - 1)])
        while True:
            m = c.poll(5.0)
            if m is None:
                return
            if m.error() is None:
                engine.restore(json.loads(m.value()))
                log.info("состояние восстановлено, now=%s", engine.fleet.now)
                return
    finally:
        c.close()


def main(argv=None):
    from confluent_kafka import Consumer, Producer
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--bootstrap", default=os.environ.get("KAFKA_BOOTSTRAP", "localhost:9092"))
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO)

    engine = Engine(load_site(args.config))
    _restore(engine, args.bootstrap)

    consumer = Consumer({"bootstrap.servers": args.bootstrap, "group.id": GROUP,
                         "enable.auto.commit": False, "auto.offset.reset": "earliest",
                         "isolation.level": "read_committed"})
    producer = Producer({"bootstrap.servers": args.bootstrap, "transactional.id": GROUP + "-tx",
                         "enable.idempotence": True})
    producer.init_transactions()
    consumer.subscribe([IN_TOPIC])

    since_snapshot = 0
    while True:
        batch = consumer.consume(num_messages=500, timeout=1.0)
        batch = [m for m in batch if m.error() is None]
        if not batch:
            continue
        producer.begin_transaction()
        for m in batch:
            try:
                outs = engine.handle(m.value())
            except Exception:   # одно сообщение не должно ронять сервис после рестарта
                log.exception("сообщение %s[%s]@%s пропущено", m.topic(), m.partition(), m.offset())
                outs = []
            for topic, key, value in outs:
                producer.produce(topic, key=key, value=json.dumps(value, ensure_ascii=False))
        since_snapshot += len(batch)
        if since_snapshot >= SNAPSHOT_EVERY:
            producer.produce(STATE_TOPIC, key="engine", value=json.dumps(engine.snapshot()))
            since_snapshot = 0
        producer.send_offsets_to_transaction(consumer.position(consumer.assignment()),
                                             consumer.consumer_group_metadata())
        producer.commit_transaction()


if __name__ == "__main__":
    main()
