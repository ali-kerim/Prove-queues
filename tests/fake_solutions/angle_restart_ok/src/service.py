"""Подставное решение: состояние в памяти, при старте топик читается с начала."""
import json
from confluent_kafka import Consumer, Producer, OFFSET_BEGINNING

recommended = set()


def on_assign(consumer, partitions):
    for p in partitions:
        p.offset = OFFSET_BEGINNING
    consumer.assign(partitions)


def main():
    consumer = Consumer({"group.id": "vq-processor", "enable.auto.commit": False})
    producer = Producer({})
    consumer.subscribe(["telemetry.v1"], on_assign=on_assign)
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
