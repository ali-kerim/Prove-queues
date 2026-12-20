# Дефект 3: defect-n03-no-ts-dedup

Копия `solutions/good` с одним внесённым дефектом.

- **Что изменено.** Сообщения с `ts` не больше последнего учтённого `ts` той же машины не отбрасываются (дубли и пришедшие не по порядку).
- **Где.** `src/vq/engine.py`, начало `Engine.handle`: удалена проверка `ts <= u.last_ts`.
- **Какое правило ТЗ нарушено.** Сообщение с `ts` не новее последнего учтённого по этой машине игнорируется. Опоздавшее сообщение с более новым `ts` учитывается — это не дефект.
- **Сценарий, на котором виден.** dd-ignore-old-far.
- **Какая проверка должна поймать.** `DD-IGNORE:dd-ignore-old-far:old-far`.

## Результат `prove` (без LLM, `PROOF_LLM=false`)

Вердикт: `reject`; проверок `fail`: 1. Проверка из этого файла среди `fail`: да.

`fail`: `DD-IGNORE:dd-ignore-old-far:old-far` — очередь S1 на 2026-09-15T12:00:10Z: у T-02 `eta`, `service_start`, `free_at` на 193 с позже ожидаемого (получили 12:07:33Z вместо 12:04:20Z, допуск 2,5 с). Копия приняла сообщение T-02 с `ts` = T0 + 3 с и координатами в 4500 м от S1 и пересчитала приезд от него. Остальные сценарные проверки — `pass`; проверки LLM в этом прогоне не выполнялись. Решения `good` и `good-alt` на новом сценарии — `pass`.

## Дифф относительно `solutions/good`

```diff
--- good/src/vq/engine.py
+++ defect/src/vq/engine.py
@@ -91,8 +91,6 @@
         if u is None:
             return []
         ts = int(msg["ts"])
-        if u.last_ts is not None and ts <= u.last_ts:
-            return []  # дубль или нарушение порядка
         if self.now is None or ts > self.now:
             self.now = ts
         out: list[tuple[str, str, dict]] = []
```
