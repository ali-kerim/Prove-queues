"""Подставное решение: «сейчас» берёт из часов компьютера."""
import datetime

from confluent_kafka import Consumer, Producer


def handle(state, msg):
    state["at"] = datetime.datetime.now()
    return state["at"]


def main():
    consumer = Consumer({"group.id": "vq-processor"})
    producer = Producer({})
    consumer.subscribe(["telemetry.v1"])
    state = {}
    while True:
        m = consumer.poll(1.0)
        if m is not None:
            handle(state, m)
            producer.produce("queue.v1", key="S1", value=b"{}")
            producer.produce("decision.v1", key="T-01", value=b"{}")
