# Дефект 18: defect-n18-free-only-on-exit

Копия `solutions/good` с одним внесённым дефектом.

- **Что изменено.** Станция освобождается только при выезде занявшей машины, а не через 230 с (занявшая машина замолчала — станция занята вечно). Вторая ветка правила освобождения; № 4 — первая.
- **Где.** `src/vq/engine.py`, `Engine._free_time`.
- **Какое правило ТЗ нарушено.** Станция освобождается через 230 с после занятия, даже если машина молчит.
- **Сценарий, на котором виден.** oc-free-230-silent.
- **Какая проверка должна поймать.** `OC-FREE-230:oc-free-230-silent:released-by-time`.

## Результат `prove` (без LLM, `PROOF_LLM=false`)

Вердикт: `reject`; проверок `fail`: 1. Проверка из этого файла среди `fail`: да.

Список `fail`:
- `OC-FREE-230:oc-free-230-silent:released-by-time`

## Дифф относительно `solutions/good`

```diff
--- good/src/vq/engine.py	2026-12-20 18:42:19.440219000 +0300
+++ defect/src/vq/engine.py	2026-12-20 18:43:23.327154900 +0300
@@ -156,7 +156,7 @@
         if occupant is None:
             return None
         end = t + self.c.occupy_s
-        return end if exit_ts is None else min(end, exit_ts)
+        return 10**12 if exit_ts is None else exit_ts
 
     def _busy(self, s: int, t: int) -> bool:
         f = self._free_time(s)
```
