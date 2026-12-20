# Дефект 5: defect-n05-no-horizon

Копия `solutions/good` с одним внесённым дефектом.

- **Что изменено.** Нет горизонта 30 мин: машины с ETA позже «сейчас» + 30 мин попадают в очередь.
- **Где.** `src/vq/engine.py`, `Engine._queues`.
- **Какое правило ТЗ нарушено.** В очередь не попадает машина с расчётным приездом позже чем через 30 мин.
- **Сценарий, на котором виден.** q-horizon-edge.
- **Какая проверка должна поймать.** `Q-HORIZON:q-horizon-edge:one-inside`.

## Результат `prove` (без LLM, `PROOF_LLM=false`)

Вердикт: `reject`; проверок `fail`: 1. Проверка из этого файла среди `fail`: да.

Список `fail`:
- `Q-HORIZON:q-horizon-edge:one-inside`

## Дифф относительно `solutions/good`

```diff
--- good/src/vq/engine.py	2026-12-20 18:42:19.440219000 +0300
+++ defect/src/vq/engine.py	2026-12-20 18:43:20.389467500 +0300
@@ -183,7 +183,7 @@
         for u in self.units.values():
             if u.last_ts is None or u.uid == exclude or u.state == SERVING:
                 continue
-            if now - u.last_ts > c.fresh_s or u.eta > now + c.horizon_s:
+            if now - u.last_ts > c.fresh_s:
                 continue
             per[u.qst].append((u.eta, u.uid))
         result = []
```
