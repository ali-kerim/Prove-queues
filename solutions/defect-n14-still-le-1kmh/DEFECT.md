# Дефект 14: defect-n14-still-le-1kmh

Копия `solutions/good` с одним внесённым дефектом.

- **Что изменено.** `<=` вместо `<` в пороге «стоит» 1 км/ч: скорость ровно 1 км/ч считается стоянкой.
- **Где.** `src/vq/engine.py`, `Engine.handle`.
- **Какое правило ТЗ нарушено.** Машина стоит, если скорость строго меньше 1 км/ч.
- **Сценарий, на котором виден.** st-still-threshold.
- **Какая проверка должна поймать.** `ST-AT:st-still-threshold:speed-1-0`.

## Результат `prove` (без LLM, `PROOF_LLM=false`)

Вердикт: `reject`; проверок `fail`: 2. Проверка из этого файла среди `fail`: да.

Список `fail`:
- `ST-AT:st-still-threshold:speed-1-0`
- `ST-AT:st-still-threshold:speed-0-9`

## Дифф относительно `solutions/good`

```diff
--- good/src/vq/engine.py	2026-12-20 18:42:19.440219000 +0300
+++ defect/src/vq/engine.py	2026-12-20 18:43:22.423907600 +0300
@@ -99,7 +99,7 @@
         first = u.last_ts is None
         u.last_ts = ts
         speed = msg["speed_kmh"]
-        stopped = speed < self.c.stopped_kmh
+        stopped = speed <= self.c.stopped_kmh
         site = self.site
         d_st = [distance_m(msg["lat"], msg["lon"], s[1], s[2]) for s in site.stations]
         d_unl = distance_m(msg["lat"], msg["lon"], site.unload[0], site.unload[1])
```
