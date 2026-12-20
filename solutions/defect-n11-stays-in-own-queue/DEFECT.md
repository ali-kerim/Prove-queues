# Дефект 11: defect-n11-stays-in-own-queue

Копия `solutions/good` с одним внесённым дефектом.

- **Что изменено.** После рекомендации машина остаётся в очереди своей станции, а не переходит в очередь рекомендованной.
- **Где.** `src/vq/engine.py`, `Engine.handle` и `Engine._decide`: `u.qst`.
- **Какое правило ТЗ нарушено.** После рекомендации машина стоит в очереди рекомендованной станции и не стоит в очереди своей.
- **Сценарий, на котором виден.** r-gain-exact-60.
- **Какая проверка должна поймать.** `R-MOVE:r-gain-exact-60:not-in-own-queue`.

## Результат `prove` (без LLM, `PROOF_LLM=false`)

Вердикт: `reject`; проверок `fail`: 4. Проверка из этого файла среди `fail`: да.

Список `fail`:
- `R-MOVE:r-gain-exact-60:in-recommended-queue`
- `R-MOVE:r-gain-exact-60:not-in-own-queue`
- `R-MOVE:r-tie-nearest:in-nearest-queue`
- `R-MOVE:r-wait-last-before-us:s2-order`

## Дифф относительно `solutions/good`

```diff
--- good/src/vq/engine.py	2026-12-20 18:42:19.440219000 +0300
+++ defect/src/vq/engine.py	2026-12-20 18:43:31.049428300 +0300
@@ -133,7 +133,7 @@
         # расчётный приезд
         v = self.c.speed_ms
         if u.state == TO_STATION:
-            u.qst = u.target
+            u.qst = u.own
             u.eta = round(ts + d_st[u.target] / v)
         elif u.state == WAITING:
             u.qst, u.eta = u.at, u.entry_ts
@@ -242,7 +242,7 @@
         if gain < self.c.min_gain_s:
             return (TOPIC_DECISION, u.uid, {**base, "result": "rejected", "reason": "no_gain"})
         u.target = best
-        u.qst = best
+        u.qst = u.own
         u.eta = round(ts + d_st[best] / v)
         return (TOPIC_DECISION, u.uid, {
             **base, "result": "recommended",
```
