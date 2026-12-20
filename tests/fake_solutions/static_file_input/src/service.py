"""Подставное решение: вход читает из файла, а не из Kafka."""
import json


def main(path):
    with open(path) as f:
        for line in f:
            try:
                print(json.loads(line))
            except ValueError:
                pass
