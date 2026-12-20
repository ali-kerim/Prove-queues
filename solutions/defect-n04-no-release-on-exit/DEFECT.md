# Дефект 4: defect-n04-no-release-on-exit

Копия `solutions/good` с одним внесённым дефектом.

- **Что изменено.** Станция не освобождается при выходе занявшей машины из радиуса (остаётся только освобождение через 230 с).
- **Где.** `src/vq/engine.py`, `Engine._free_time`.
- **Какое правило ТЗ нарушено.** Станция освобождается, когда прошло 230 с или занявшая машина вышла из радиуса, что раньше.
- **Сценарий, на котором виден.** oc-free-exit.
- **Какая проверка должна поймать.** `OC-FREE-EXIT:oc-free-exit:after-exit`.

## Результат `prove` (без LLM, `PROOF_LLM=false`)

Вердикт: `reject`; проверок `fail`: 4. Проверка из этого файла среди `fail`: да.

Список `fail`:
- `DD-LATE-NEWER:dd-late-newer:late-accepted`
- `OC-FREE-EXIT:oc-free-exit:after-exit`
- `OC-FREE-EXIT:oc-wait-handover:handover`
- `ST-UNLOAD:st-unload-cycle:to-unload`

## Дифф относительно `solutions/good`

```diff
--- good/src/vq/engine.py	2026-12-20 18:42:19.440219000 +0300
+++ defect/src/vq/engine.py	2026-12-20 18:43:20.159366700 +0300
@@ -156,7 +156,7 @@
         if occupant is None:
             return None
         end = t + self.c.occupy_s
-        return end if exit_ts is None else min(end, exit_ts)
+        return end
 
     def _busy(self, s: int, t: int) -> bool:
         f = self._free_time(s)
```
