# Дефект 15: defect-n15-stale-ge-30s

Копия `solutions/good` с одним внесённым дефектом.

- **Что изменено.** `>=` вместо `>` в пороге устаревания 30 с в очереди: позиция возрастом ровно 30 с считается устаревшей. (Порог отказа `stale_telemetry` в `_decide` оставлен без изменений.)
- **Где.** `src/vq/engine.py`, `Engine._queues`.
- **Какое правило ТЗ нарушено.** Позиция устарела, если старше 30 с; возраст ровно 30 с — свежая.
- **Сценарий, на котором виден.** q-stale-fresh-edge.
- **Какая проверка должна поймать.** `Q-STALE:q-stale-fresh-edge:age-30`.

## Результат `prove` (без LLM, `PROOF_LLM=false`)

Вердикт: `reject`; проверок `fail`: 1. Проверка из этого файла среди `fail`: да.

Список `fail`:
- `Q-STALE:q-stale-fresh-edge:age-30`

## Дифф относительно `solutions/good`

```diff
--- good/src/vq/engine.py	2026-12-20 18:42:19.440219000 +0300
+++ defect/src/vq/engine.py	2026-12-20 18:43:22.727871500 +0300
@@ -183,7 +183,7 @@
         for u in self.units.values():
             if u.last_ts is None or u.uid == exclude or u.state == SERVING:
                 continue
-            if now - u.last_ts > c.fresh_s or u.eta > now + c.horizon_s:
+            if now - u.last_ts >= c.fresh_s or u.eta > now + c.horizon_s:
                 continue
             per[u.qst].append((u.eta, u.uid))
         result = []
```
