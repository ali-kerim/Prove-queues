# Дефект 10: defect-n10-recommend-repeatedly

Копия `solutions/good` с одним внесённым дефектом.

- **Что изменено.** Рекомендация считается чаще одного раза за заезд (на каждом сообщении в радиусе 1500 м).
- **Где.** `src/vq/engine.py`, `Engine.handle`: убрана проверка `not u.evaluated`.
- **Какое правило ТЗ нарушено.** Рекомендация считается один раз за заезд.
- **Сценарий, на котором виден.** r-once-per-ride.
- **Какая проверка должна поймать.** `R-ONCE:r-once-per-ride:one-decision-per-ride`.

## Результат `prove` (без LLM, `PROOF_LLM=false`)

Вердикт: `reject`; проверок `fail`: 2. Проверка из этого файла среди `fail`: да.

Список `fail`:
- `R-ONCE:r-once-per-ride:one-decision-per-ride`
- `R-ONCE:r-once-per-ride:next-ride-after-station`

## Дифф относительно `solutions/good`

```diff
--- good/src/vq/engine.py	2026-12-20 18:42:19.440219000 +0300
+++ defect/src/vq/engine.py	2026-12-20 18:43:21.482226200 +0300
@@ -143,7 +143,7 @@
         else:
             u.qst, u.eta = u.at, None
 
-        if u.state == TO_STATION and not u.evaluated and d_st[u.own] < self.c.decision_radius_m:
+        if u.state == TO_STATION and d_st[u.own] < self.c.decision_radius_m:
             out.append(self._decide(u, d_st, ts))
 
         out.extend(self._publish_queues())
```
