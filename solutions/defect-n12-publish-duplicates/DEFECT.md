# Дефект 12: defect-n12-publish-duplicates

Копия `solutions/good` с одним внесённым дефектом.

- **Что изменено.** Одинаковые очереди публикуются подряд: удалено подавление повторов.
- **Где.** `src/vq/engine.py`, `Engine._publish_queues`.
- **Какое правило ТЗ нарушено.** `queue.v1` публикуется только при изменении очереди станции.
- **Сценарий, на котором виден.** p-no-repeat.
- **Какая проверка должна поймать.** `P-NO-REPEAT:p-no-repeat:no-identical-in-row`.

## Результат `prove` (без LLM, `PROOF_LLM=false`)

Вердикт: `reject`; проверок `fail`: 1. Проверка из этого файла среди `fail`: да.

Список `fail`:
- `P-NO-REPEAT:p-no-repeat:no-identical-in-row`

## Дифф относительно `solutions/good`

```diff
--- good/src/vq/engine.py
+++ defect/src/vq/engine.py
@@ -211,8 +211,6 @@
         out = []
         for s, entries in enumerate(self._queues(self.now)):
             key = tuple(entries)
-            if key == self.last_pub[s]:
-                continue
             self.last_pub[s] = key
             sid = self.site.stations[s][0]
             out.append((TOPIC_QUEUE, sid, {
```
