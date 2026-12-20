# Дефект 9: defect-n09-gain-le-60

Копия `solutions/good` с одним внесённым дефектом.

- **Что изменено.** `<=` вместо `<` в пороге выигрыша 60 с: выигрыш ровно 60 с даёт отказ.
- **Где.** `src/vq/engine.py`, `Engine._decide`.
- **Какое правило ТЗ нарушено.** Рекомендация выдаётся при выигрыше не меньше 60 с.
- **Сценарий, на котором виден.** r-gain-exact-60.
- **Какая проверка должна поймать.** `R-GAIN:r-gain-exact-60:rec-on-threshold`.

## Результат `prove` (без LLM, `PROOF_LLM=false`)

Вердикт: `reject`; проверок `fail`: 3. Проверка из этого файла среди `fail`: да.

Список `fail`:
- `R-GAIN:r-gain-exact-60:rec-on-threshold`
- `R-MOVE:r-gain-exact-60:in-recommended-queue`
- `R-MOVE:r-gain-exact-60:not-in-own-queue`

## Дифф относительно `solutions/good`

```diff
--- good/src/vq/engine.py	2026-12-20 18:42:19.440219000 +0300
+++ defect/src/vq/engine.py	2026-12-20 18:43:21.256716600 +0300
@@ -239,7 +239,7 @@
             waits.append(0 if release is None else max(0, release - arrive))
         best = min(range(len(waits)), key=lambda s: (waits[s], s != u.own, d_st[s]))
         gain = waits[u.own] - waits[best]
-        if gain < self.c.min_gain_s:
+        if gain <= self.c.min_gain_s:
             return (TOPIC_DECISION, u.uid, {**base, "result": "rejected", "reason": "no_gain"})
         u.target = best
         u.qst = best
```
