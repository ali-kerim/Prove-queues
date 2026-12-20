# Дефект 19: defect-n19-wall-clock-at

Копия `solutions/good` с одним внесённым дефектом.

- **Что изменено.** В обработке сообщения используются часы компьютера: `at` публикации берётся по часам, а не по времени событий.
- **Где.** `src/vq/engine.py`, `Engine._publish_queues`: `at`.
- **Какое правило ТЗ нарушено.** Единственное «сейчас» — наибольший `ts` среди учтённых сообщений; часы компьютера не используются.
- **Сценарий, на котором виден.** любой (общая проверка на всех сценариях); например dd-ignore-same-ts.
- **Какая проверка должна поймать.** `T-AT:dd-ignore-same-ts:at-within-input`.

## Результат `prove` (без LLM, `PROOF_LLM=false`)

Вердикт: `reject`; проверок `fail`: 67. Проверка из этого файла среди `fail`: да.

Первые из 67 `fail`: `DD-IGNORE:dd-ignore-same-ts:ignored`, `T-AT:dd-ignore-same-ts:at-within-input`, `DD-LATE-NEWER:dd-late-newer:late-accepted`, `T-AT:dd-late-newer:at-within-input`, `IN-BAD-LINE:in-bad-line:after-truncated`, `IN-BAD-LINE:in-bad-line:several`, ...

## Дифф относительно `solutions/good`

```diff
--- good/src/vq/engine.py	2026-12-20 18:42:19.440219000 +0300
+++ defect/src/vq/engine.py	2026-12-20 18:43:23.522627200 +0300
@@ -211,7 +211,7 @@
             self.last_pub[s] = key
             sid = self.site.stations[s][0]
             out.append((TOPIC_QUEUE, sid, {
-                "station_uuid": sid, "at": iso(self.now),
+                "station_uuid": sid, "at": iso(int(time.time())),
                 "queue": [{"unit_uuid": uid,
                            "eta": None if eta is None else iso(eta),
                            "service_start": iso(start), "free_at": iso(free),
```
