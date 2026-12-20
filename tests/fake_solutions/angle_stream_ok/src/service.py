"""Подставное решение: json.loads в try, поля читаются без проверок (допустимо)."""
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
        try:
            msg = json.loads(m.value())
        except ValueError:
            continue
        producer.produce("queue.v1", key=msg["unit_uuid"], value=str(msg["ts"] + msg["lat"]).encode())
        producer.produce("decision.v1", key="T-01", value=b"{}")
