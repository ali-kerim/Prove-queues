# Дефект 1: defect-n01-occupancy-200s

Копия `solutions/good` с одним внесённым дефектом.

- **Что изменено.** Станция занята 200 с вместо 230 (200 с обслуживания + 30 с манёвра).
- **Где.** `src/vq/config.py`, `Constants.occupy_s`.
- **Какое правило ТЗ нарушено.** Занятие станции длится 230 с: 200 с обслуживания и 30 с на манёвр.
- **Сценарий, на котором виден.** oc-free-230-silent.
- **Какая проверка должна поймать.** `OC-FREE-230:oc-free-230-silent:released-by-time`.

## Результат `prove` (без LLM, `PROOF_LLM=false`)

Вердикт: `reject`; проверок `fail`: 44. Проверка из этого файла среди `fail`: да.

Первые из 44 `fail`: `DD-IGNORE:dd-ignore-same-ts:ignored`, `DD-LATE-NEWER:dd-late-newer:late-accepted`, `IN-BAD-LINE:in-bad-line:after-truncated`, `IN-BAD-LINE:in-bad-line:several`, `Q-STALE-OCC:oc-free-230-silent:occupant-stale`, `OC-WAIT:oc-free-230-silent:waiting-in-radius`, ...

## Дифф относительно `solutions/good`

```diff
--- good/src/vq/config.py	2026-12-20 18:42:19.438692400 +0300
+++ defect/src/vq/config.py	2026-12-20 18:43:19.497227600 +0300
@@ -25,7 +25,7 @@
     @property
     def occupy_s(self) -> int:
         """Сколько станция занята одной машиной: обслуживание + манёвр (230 с)."""
-        return self.service_s + self.maneuver_s
+        return self.service_s
 
 
 @dataclass(frozen=True)
```
