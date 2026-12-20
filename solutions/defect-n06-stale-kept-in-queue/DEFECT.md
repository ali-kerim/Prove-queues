# Дефект 6: defect-n06-stale-kept-in-queue

Копия `solutions/good` с одним внесённым дефектом.

- **Что изменено.** Устаревшая позиция (старше 30 с) не исключается из очереди.
- **Где.** `src/vq/engine.py`, `Engine._queues`.
- **Какое правило ТЗ нарушено.** Машина с последней позицией старше 30 с в очередь не попадает.
- **Сценарий, на котором виден.** q-stale-fresh-edge.
- **Какая проверка должна поймать.** `Q-STALE:q-stale-fresh-edge:age-31`.

## Результат `prove` (без LLM, `PROOF_LLM=false`)

Вердикт: `reject`; проверок `fail`: 2. Проверка из этого файла среди `fail`: да.

Список `fail`:
- `Q-STALE:q-stale-fresh-edge:age-31`
- `Q-STALE:q-stale-return:excluded`

## Дифф относительно `solutions/good`

```diff
--- good/src/vq/engine.py	2026-12-20 18:42:19.440219000 +0300
+++ defect/src/vq/engine.py	2026-12-20 18:43:20.614050400 +0300
@@ -183,7 +183,7 @@
         for u in self.units.values():
             if u.last_ts is None or u.uid == exclude or u.state == SERVING:
                 continue
-            if now - u.last_ts > c.fresh_s or u.eta > now + c.horizon_s:
+            if u.eta > now + c.horizon_s:
                 continue
             per[u.qst].append((u.eta, u.uid))
         result = []
```
