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

log = logging.getLogger("vqueue")


def last_state_record(consumer, tp, lo, hi, max_idle_polls=60):
    """Читает changelog с начала до high watermark и возвращает последнюю запись с данными.

    Последний офсет топика при транзакциях обычно занят маркером фиксации, поэтому
    читать только `hi - 1` нельзя: маркеры consumer не отдаёт, а `hi - 1` может быть пуст.

    Конец чтения — только позиция `hi`. Пустой poll не значит «данных больше нет»:
    брокер мог задержать выдачу, а за прочитанным снимком может стоять более новый,
    с которым уже закоммичен офсет входа. Вернуть старый — потерять сообщения между
    снимками. Если позиция `hi` не достигнута за `max_idle_polls` пустых poll подряд,
    это ошибка: процесс падает и перезапускается, а не стартует с неполным состоянием.
    """
    if hi <= lo:
        return None
    consumer.assign([tp])
    last = None
    idle = 0
    while _position(consumer, tp) < hi:
        if idle >= max_idle_polls:
            raise RuntimeError(f"changelog {STATE_TOPIC} не дочитан до офсета {hi}: "
                               f"позиция {_position(consumer, tp)}, {idle} пустых poll подряд")
        m = consumer.poll(1.0)
        if m is None or m.error() is not None:
            # пустой poll или ошибка (её offset может быть None): данных не прибавилось,
            # поток одних ошибок тоже упирается в лимит, а не крутит цикл бесконечно
            idle += 1
        else:
            idle = 0
            if m.value() is not None:
                last = m.value()
    return last


def _position(consumer, tp):
    """Позиция консьюмера; -1 если неизвестна (отрицательные служебные значения)."""
    try:
        off = consumer.position([tp])[0].offset
    except Exception:
        return -1
    return off if isinstance(off, int) and off >= 0 else -1


def _restore(engine, bootstrap):
    from confluent_kafka import Consumer, TopicPartition
    c = Consumer({"bootstrap.servers": bootstrap, "group.id": GROUP + "-restore",
                  "enable.auto.commit": False, "isolation.level": "read_committed"})
    try:
        tp = TopicPartition(STATE_TOPIC, 0, 0)
        lo, hi = c.get_watermark_offsets(tp, timeout=10)
        if hi <= lo:
            return
        tp.offset = lo
        raw = last_state_record(c, tp, lo, hi)
        if raw is not None:
            engine.restore(json.loads(raw))
            log.info("состояние восстановлено, now=%s", engine.fleet.now)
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
    # Сначала init_transactions: он отсекает прежний экземпляр с тем же transactional.id
    # и откатывает его незавершённую транзакцию. Только после этого changelog можно
    # дочитать до high watermark при read_committed; иначе чтение упрётся в открытую
    # транзакцию упавшего экземпляра.
    producer = Producer({"bootstrap.servers": args.bootstrap, "transactional.id": GROUP + "-tx",
                         "enable.idempotence": True})
    producer.init_transactions()
    _restore(engine, args.bootstrap)

    consumer = Consumer({"bootstrap.servers": args.bootstrap, "group.id": GROUP,
                         "enable.auto.commit": False, "auto.offset.reset": "earliest",
                         "isolation.level": "read_committed"})
    consumer.subscribe([IN_TOPIC])

    while True:
        batch = consumer.consume(num_messages=500, timeout=1.0)
        batch = [m for m in batch if m.error() is None]
        if batch:
            process_batch(engine, producer, consumer, batch)


def process_batch(engine, producer, consumer, batch):
    """Одна транзакция: выходы пачки, снимок состояния и офсеты входа фиксируются вместе.

    Снимок пишется в КАЖДОЙ транзакции: офсет входа продвигается каждой транзакцией,
    и состояние, восстановленное из снимка, обязано соответствовать именно этому офсету.
    Иначе после падения сообщения между старым снимком и закоммиченным офсетом
    не попали бы в состояние, а читать их заново никто не стал бы.
    """
    producer.begin_transaction()
    for m in batch:
        try:
            outs = engine.handle(m.value())
        except Exception:   # одно сообщение не должно ронять сервис после рестарта
            log.exception("сообщение %s[%s]@%s пропущено", m.topic(), m.partition(), m.offset())
            outs = []
        for topic, key, value in outs:
            producer.produce(topic, key=key, value=json.dumps(value, ensure_ascii=False))
    producer.produce(STATE_TOPIC, key="engine", value=json.dumps(engine.snapshot()))
    producer.send_offsets_to_transaction(consumer.position(consumer.assignment()),
                                         consumer.consumer_group_metadata())
    producer.commit_transaction()


if __name__ == "__main__":
    main()
