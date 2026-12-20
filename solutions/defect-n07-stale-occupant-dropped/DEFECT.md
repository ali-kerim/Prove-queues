# Дефект 7: defect-n07-stale-occupant-dropped

Копия `solutions/good` с одним внесённым дефектом.

- **Что изменено.** Машина, занявшая станцию, исключается из очереди как устаревшая (позиция старше 30 с).
- **Где.** `src/vq/engine.py`, `Engine._queues`: условие добавления занявшей машины.
- **Какое правило ТЗ нарушено.** Занявшая станцию машина остаётся первой в очереди, даже если замолчала.
- **Сценарий, на котором виден.** oc-free-230-silent.
- **Какая проверка должна поймать.** `Q-STALE-OCC:oc-free-230-silent:occupant-stale`.

## Результат `prove` (без LLM, `PROOF_LLM=false`)

Вердикт: `reject`; проверок `fail`: 3. Проверка из этого файла среди `fail`: да.

Список `fail`:
- `Q-STALE-OCC:oc-free-230-silent:occupant-stale`
- `OC-WAIT:oc-free-230-silent:waiting-in-radius`
- `Q-START:oc-free-230-silent:no-overlap`

## Дифф относительно `solutions/good`

```diff
--- good/src/vq/engine.py
+++ defect/src/vq/engine.py
@@ -194,8 +194,9 @@
             occupant, t, _ = self.occ[s]
             if occupant is not None and occupant != exclude:
                 if self._busy(s, now):
-                    prev_free = t + c.occupy_s
-                    entries.append((occupant, None, t, prev_free, 0))
+                    if now - self.units[occupant].last_ts <= c.fresh_s:
+                        prev_free = t + c.occupy_s
+                        entries.append((occupant, None, t, prev_free, 0))
                 else:
                     # Станция уже свободна, но ждущая машина ещё не заняла её (сообщения от неё
                     # не было): начало обслуживания не раньше освобождения, а не её приезда.
```
