"""Подставное решение: автокоммит, но offset сохраняется вручную после обработки."""
import json
from confluent_kafka import Consumer, Producer


def main():
    consumer = Consumer({"group.id": "vq-processor", "enable.auto.commit": True,
                         "enable.auto.offset.store": False})
    producer = Producer({})
    consumer.subscribe(["telemetry.v1"])
    while True:
        m = consumer.poll(1.0)
        if m is None:
            continue
        try:
            msg = json.loads(m.value())
        except ValueError:
            consumer.store_offsets(message=m)
            continue
        producer.produce("queue.v1", key="S1", value=json.dumps(msg).encode())
        producer.produce("decision.v1", key="T-01", value=b"{}")
        producer.flush()
        consumer.store_offsets(message=m)
