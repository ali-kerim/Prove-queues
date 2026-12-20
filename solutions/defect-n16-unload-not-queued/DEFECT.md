# Дефект 16: defect-n16-unload-not-queued

Копия `solutions/good` с одним внесённым дефектом.

- **Что изменено.** Машины, едущие к разгрузке, не попадают в очередь своей станции.
- **Где.** `src/vq/engine.py`, `Engine._queues`.
- **Какое правило ТЗ нарушено.** Машина «к разгрузке» стоит в очереди своей станции с расчётным приездом.
- **Сценарий, на котором виден.** st-unload-cycle.
- **Какая проверка должна поймать.** `Q-ETA-UNLOAD:st-unload-cycle:inside-unload-radius`.

## Результат `prove` (без LLM, `PROOF_LLM=false`)

Вердикт: `reject`; проверок `fail`: 5. Проверка из этого файла среди `fail`: да.

Список `fail`:
- `DD-LATE-NEWER:dd-late-newer:late-accepted`
- `OC-FREE-EXIT:oc-free-exit:after-exit`
- `OC-FREE-EXIT:oc-wait-handover:handover`
- `ST-UNLOAD:st-unload-cycle:to-unload`
- `Q-ETA-UNLOAD:st-unload-cycle:inside-unload-radius`

## Дифф относительно `solutions/good`

```diff
--- good/src/vq/engine.py	2026-12-20 18:42:19.440219000 +0300
+++ defect/src/vq/engine.py	2026-12-20 18:43:22.930449200 +0300
@@ -181,7 +181,7 @@
         c = self.c
         per: list[list[tuple[int, str]]] = [[] for _ in self.site.stations]
         for u in self.units.values():
-            if u.last_ts is None or u.uid == exclude or u.state == SERVING:
+            if u.last_ts is None or u.uid == exclude or u.state in (SERVING, TO_UNLOAD):
                 continue
             if now - u.last_ts > c.fresh_s or u.eta > now + c.horizon_s:
                 continue
```
