# Дефект 13: defect-n13-unload-time-added

Копия `solutions/good` с одним внесённым дефектом.

- **Что изменено.** К разгрузке добавлено время на разгрузку (60 с); по ТЗ разгрузка мгновенная.
- **Где.** `src/vq/engine.py`, расчёт `u.eta` для «к разгрузке».
- **Какое правило ТЗ нарушено.** Время приезда машины, едущей к разгрузке, — путь до разгрузки и до станции со скоростью 36 км/ч, без остановки на разгрузку.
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
+++ defect/src/vq/engine.py	2026-12-20 18:43:22.203002300 +0300
@@ -139,7 +139,7 @@
             u.qst, u.eta = u.at, u.entry_ts
         elif u.state == TO_UNLOAD:
             u.qst = u.own
-            u.eta = round(ts + (d_unl + self.unl_to_st[u.own]) / v)
+            u.eta = round(ts + (d_unl + self.unl_to_st[u.own]) / v + 60)
         else:
             u.qst, u.eta = u.at, None
 
```
