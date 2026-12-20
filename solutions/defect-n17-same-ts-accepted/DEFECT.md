# Дефект 17: defect-n17-same-ts-accepted

Копия `solutions/good` с одним внесённым дефектом.

- **Что изменено.** Сообщение с тем же `ts` и другими координатами учитывается (отбрасываются только сообщения с `ts` меньше последнего).
- **Где.** `src/vq/engine.py`, начало `Engine.handle`: `<=` заменено на `<`.
- **Какое правило ТЗ нарушено.** Сообщение с `ts`, равным уже учтённому, игнорируется.
- **Сценарий, на котором виден.** dd-ignore-same-ts.
- **Какая проверка должна поймать.** `DD-IGNORE:dd-ignore-same-ts:ignored`.

## Результат `prove` (без LLM, `PROOF_LLM=false`)

Вердикт: `reject`; проверок `fail`: 1. Проверка из этого файла среди `fail`: да.

Список `fail`:
- `DD-IGNORE:dd-ignore-same-ts:ignored`

## Дифф относительно `solutions/good`

```diff
--- good/src/vq/engine.py	2026-12-20 18:42:19.440219000 +0300
+++ defect/src/vq/engine.py	2026-12-20 18:43:23.128653000 +0300
@@ -91,7 +91,7 @@
         if u is None:
             return []
         ts = int(msg["ts"])
-        if u.last_ts is not None and ts <= u.last_ts:
+        if u.last_ts is not None and ts < u.last_ts:
             return []  # дубль или нарушение порядка
         if self.now is None or ts > self.now:
             self.now = ts
```
