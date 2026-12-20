# Дефект 2: defect-n02-eta-telemetry-speed

Копия `solutions/good` с одним внесённым дефектом.

- **Что изменено.** ETA считается по скорости из телеметрии, а не по расчётной 36 км/ч.
- **Где.** `src/vq/engine.py`, расчёт `u.eta` для «к станции».
- **Какое правило ТЗ нарушено.** Расчётная скорость движения для ETA — 36 км/ч, значение `speed_kmh` в сообщении на неё не влияет.
- **Сценарий, на котором виден.** st-speed-eta.
- **Какая проверка должна поймать.** `ST-SPEED:st-speed-eta:eta-by-k-speed`.

## Результат `prove` (без LLM, `PROOF_LLM=false`)

Вердикт: `reject`; проверок `fail`: 10. Проверка из этого файла среди `fail`: да.

Список `fail`:
- `Q-STALE-OCC:oc-free-230-silent:occupant-stale`
- `P-ON-CHANGE:p-on-change:time-shift-start`
- `P-ON-CHANGE:p-on-change:time-shift-later`
- `P-ON-CHANGE:p-on-change:newcomer-ahead`
- `Q-WAIT:q-stale-return:back-with-fresh`
- `R-MOVE:r-no-gain-below-60:stays-in-own-queue`
- `ST-AT:st-at-radius:inside-moving`
- `ST-SPEED:st-speed-eta:eta-by-k-speed`
- `ST-AT:st-still-threshold:speed-1-0`
- `ST-TO:st-unload-cycle:to-station`

## Дифф относительно `solutions/good`

```diff
--- good/src/vq/engine.py	2026-12-20 18:42:19.440219000 +0300
+++ defect/src/vq/engine.py	2026-12-20 18:43:19.709779200 +0300
@@ -134,7 +134,7 @@
         v = self.c.speed_ms
         if u.state == TO_STATION:
             u.qst = u.target
-            u.eta = round(ts + d_st[u.target] / v)
+            u.eta = round(ts + d_st[u.target] / (speed / 3.6 if speed > 0 else v))
         elif u.state == WAITING:
             u.qst, u.eta = u.at, u.entry_ts
         elif u.state == TO_UNLOAD:
```
