"""Подставное корректное решение: читает Kafka, считает по ts сообщения."""
from confluent_kafka import Consumer, Producer


def handle(state, msg):
    state["now"] = max(state.get("now", 0), msg["ts"])
    return state["now"]


def main():
    consumer = Consumer({"group.id": "vq-processor"})
    producer = Producer({})
    consumer.subscribe(["telemetry.v1"])
    state = {}
    while True:
        m = consumer.poll(1.0)
        if m is None:
            continue
        handle(state, m)
        producer.produce("queue.v1", key="S1", value=b"{}")
        producer.produce("decision.v1", key="T-01", value=b"{}")
