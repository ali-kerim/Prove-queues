"""Подставное решение: состояние только в памяти, чтение с закоммиченного offset."""
import json
from confluent_kafka import Consumer, Producer

recommended = set()


def main():
    consumer = Consumer({"group.id": "vq-processor", "enable.auto.commit": True,
                         "auto.offset.reset": "latest"})
    producer = Producer({})
    consumer.subscribe(["telemetry.v1"])
    while True:
        m = consumer.poll(1.0)
        if m is None:
            continue
        try:
            msg = json.loads(m.value())
        except ValueError:
            continue
        if msg["unit_uuid"] not in recommended:
            recommended.add(msg["unit_uuid"])
            producer.produce("decision.v1", key=msg["unit_uuid"], value=b"{}")
        producer.produce("queue.v1", key="S1", value=b"{}")
