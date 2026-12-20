# Дефект 8: defect-n08-tie-farthest

Копия `solutions/good` с одним внесённым дефектом.

- **Что изменено.** При равном ожидании двух чужих станций выбирается не ближайшая (дальняя).
- **Где.** `src/vq/engine.py`, `Engine._decide`: ключ выбора станции.
- **Какое правило ТЗ нарушено.** При равном ожидании выбирается ближайшая станция (видно по `to_station`).
- **Сценарий, на котором виден.** r-tie-nearest.
- **Какая проверка должна поймать.** `R-CHOOSE:r-tie-nearest:nearest-of-two-free`.

## Результат `prove` (без LLM, `PROOF_LLM=false`)

Вердикт: `reject`; проверок `fail`: 2. Проверка из этого файла среди `fail`: да.

Список `fail`:
- `R-CHOOSE:r-tie-nearest:nearest-of-two-free`
- `R-MOVE:r-tie-nearest:in-nearest-queue`

## Дифф относительно `solutions/good`

```diff
--- good/src/vq/engine.py	2026-12-20 18:42:19.440219000 +0300
+++ defect/src/vq/engine.py	2026-12-20 18:43:21.049800700 +0300
@@ -237,7 +237,7 @@
                 if eta is None or eta < arrive:
                     release = free
             waits.append(0 if release is None else max(0, release - arrive))
-        best = min(range(len(waits)), key=lambda s: (waits[s], s != u.own, d_st[s]))
+        best = min(range(len(waits)), key=lambda s: (waits[s], s != u.own, -d_st[s]))
         gain = waits[u.own] - waits[best]
         if gain < self.c.min_gain_s:
             return (TOPIC_DECISION, u.uid, {**base, "result": "rejected", "reason": "no_gain"})
```
