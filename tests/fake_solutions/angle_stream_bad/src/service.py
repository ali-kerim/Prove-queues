"""Подставное решение: json.loads вне try в цикле консьюмера."""
import json
from confluent_kafka import Consumer, Producer


def main():
    consumer = Consumer({"group.id": "vq-processor"})
    producer = Producer({})
    consumer.subscribe(["telemetry.v1"])
    while True:
        m = consumer.poll(1.0)
        if m is None:
            continue
        msg = json.loads(m.value())
        producer.produce("queue.v1", key="S1", value=json.dumps(msg).encode())
        producer.produce("decision.v1", key="T-01", value=b"{}")
