# Сценарии

Папки этой директории пишет генератор (`python3 -m generator.gen`), описания — в `generator/gen/definitions.py` и модулях рядом. Формат — [`generator/FORMAT.md`](../FORMAT.md), правила — [`rules/spec.md`](../../rules/spec.md).

## Состояние, занятие, очередь, время, дубли (`ST-*`, `OC-*`, `Q-*`, `T-*`, `DD-*`, `IN-BAD-LINE`, `RUN-*`)

Описаны в `generator/gen/defs_state.py`. Все — на базовой карте, 1–5 машин. У каждого сценария свои проверки; id проверки начинается с главного правила.

| Сценарий | Что проверяет | Главные правила |
|---|---|---|
| `st-still-threshold` | скорость ровно 1,0 км/ч — машина не «стоит» и станцию не занимает; 0,9 км/ч — занимает | `ST-AT`, `ST-SPEED` |
| `st-at-radius` | стоит в 58 м от станции — не «на станции»; внутри радиуса, но со скоростью 5 км/ч — тоже; остановилась в 42 м — занимает | `ST-AT`, `OC-OCCUPY` |
| `st-unload-cycle` | занявшая станцию уехала раньше 230 с «к разгрузке» (машина в очереди своей станции), приезд через разгрузку; пока машина в радиусе разгрузки — ещё «к разгрузке»; после — «к станции» | `ST-UNLOAD`, `ST-TO`, `Q-ETA-UNLOAD` |
| `st-speed-eta` | три машины «к станции» со скоростями 18, 90, 72 км/ч в телеметрии: приезд по 36 км/ч, порядок и ожидание | `ST-SPEED`, `Q-ETA-TO`, `Q-ORDER` |
| `oc-free-exit` | занявшая уехала раньше 230 с — следующая начинает по приезду, а не через 230 с | `OC-FREE-EXIT`, `OC-FREE-230` |
| `oc-free-230-silent` | занявшая замолчала: станция занята до расчётного освобождения (не выпадает по `Q-STALE`), затем свободна по времени | `Q-STALE-OCC`, `OC-FREE-230`, `OC-WAIT` |
| `oc-wait-order` | в радиусе занятой станции ждут две машины: порядок по приходу, начало и конец обслуживания | `Q-ORDER`, `OC-WAIT` |
| `oc-wait-handover` | занявшая уехала раньше 230 с — ждущая занимает станцию со своего следующего сообщения | `OC-FREE-EXIT`, `OC-WAIT` |
| `q-horizon-edge` | приезд через 1780 с — в очереди, через 1820 с — нет; через 40 с обе внутри горизонта | `Q-HORIZON`, `Q-START` |
| `q-stale-fresh-edge` | позиция старше «сейчас» на 30 с — ещё в очереди, на 31 с — исключена | `Q-STALE` |
| `q-stale-return` | едущая машина замолчала на 31 с и выпала; свежее сообщение возвращает её | `Q-STALE`, `Q-WAIT` |
| `t-now-max` | первое сообщение другой машины пришло с ts меньше «сейчас»: «сейчас» не уменьшается, `at` — наибольший ts | `T-NOW`, `T-AT` |
| `dd-late-newer` | отстающий поток машины: опоздавшие, но более новые сообщения учитываются — станция освобождается, ждущая занимает её | `DD-LATE-NEWER` |
| `dd-ignore-same-ts` | дубль, сообщение с тем же ts и другими координатами (очередь была бы другой), повтор старого сообщения — игнорируются целиком | `DD-IGNORE` |
| `in-bad-line` | обрезанный JSON, мусор и пустая строка среди нормальных: прогон идёт дальше | `IN-BAD-LINE` |
| `run-smoke` | две занятые станции, рекомендаций нет: файл `decision.v1.jsonl` пуст или отсутствует | `RUN-FILES`, `RUN-EXIT` |

### Правило → сценарии

В колонке «Главный» — сценарии, где правило стоит в начале id проверки; в колонке «Входит» — где оно среди правил, от которых зависит ответ.

| Правило | Главный | Входит |
|---|---|---|
| `ST-AT` | `st-still-threshold`, `st-at-radius` | |
| `ST-UNLOAD` | `st-unload-cycle` | `oc-free-exit`, `oc-wait-handover`, `dd-late-newer` |
| `ST-TO` | `st-unload-cycle` | `st-still-threshold`, `st-at-radius`, `st-speed-eta` |
| `ST-DIST` | | `st-unload-cycle`, `st-at-radius`, `st-speed-eta` |
| `ST-SPEED` | `st-speed-eta` | `st-still-threshold` |
| `T-NOW` | `t-now-max` | почти все сценарии |
| `T-AT` | | `t-now-max` и все сценарии с `queue` (кроме них `prove` сам проверяет, что `at` не больше наибольшего `ts` входа: `T-AT:<сценарий>:at-within-input`) |
| `T-EVENT` | | `t-now-max` (даты 2026 года: по часам компьютера `at` не получится) |
| `T-ISO` | | `t-now-max`, `run-smoke` (времена сравниваются как моменты) |
| `OC-OCCUPY` | `st-at-radius` | `st-still-threshold`, `oc-wait-order`, `oc-wait-handover`, `oc-free-exit`, `oc-free-230-silent`, `dd-late-newer`, `t-now-max`, `run-smoke` |
| `OC-FREE-230` | `oc-free-230-silent` | `oc-free-exit` |
| `OC-FREE-EXIT` | `oc-free-exit`, `oc-wait-handover` | `st-unload-cycle`, `dd-late-newer` |
| `OC-WAIT` | `oc-free-230-silent`, `oc-wait-handover` | `oc-wait-order`, `q-stale-fresh-edge` |
| `Q-MEMBERS` | | `st-unload-cycle`, `st-speed-eta`, `q-horizon-edge`, `q-stale-fresh-edge`, `q-stale-return` |
| `Q-ETA-TO` | | `st-speed-eta`, `st-at-radius`, `st-still-threshold`, `st-unload-cycle`, `oc-free-exit`, `oc-free-230-silent`, `q-horizon-edge`, `q-stale-return`, `dd-ignore-same-ts`, `in-bad-line` |
| `Q-ETA-UNLOAD` | `st-unload-cycle` | `oc-free-exit`, `oc-wait-handover`, `dd-late-newer` |
| `Q-ORDER` | `oc-wait-order` | `st-speed-eta`, `oc-free-exit`, `oc-wait-handover`, `q-horizon-edge`, `q-stale-return` |
| `Q-START` | `q-horizon-edge` | почти все сценарии с очередью |
| `Q-FREE` | | `st-speed-eta`, `oc-wait-order`, `oc-wait-handover`, `oc-free-230-silent`, `q-stale-fresh-edge`, `st-still-threshold` |
| `Q-WAIT` | `q-stale-return` | `st-speed-eta`, `oc-free-exit`, `oc-free-230-silent`, `q-horizon-edge`, `dd-ignore-same-ts`, `in-bad-line`, `st-still-threshold` |
| `Q-OCCUPANT` | `run-smoke` | `st-at-radius`, `oc-wait-order`, `oc-wait-handover`, `oc-free-exit`, `oc-free-230-silent`, `dd-late-newer`, `dd-ignore-same-ts`, `in-bad-line`, `q-stale-fresh-edge`, `q-stale-return`, `t-now-max` |
| `Q-HORIZON` | `q-horizon-edge` | |
| `Q-STALE` | `q-stale-fresh-edge`, `q-stale-return` | `oc-free-230-silent` |
| `Q-STALE-OCC` | `oc-free-230-silent` | |
| `DD-IGNORE` | `dd-ignore-same-ts` | `dd-late-newer` |
| `DD-LATE-NEWER` | `dd-late-newer` | `t-now-max` |
| `IN-BAD-LINE` | `in-bad-line` | |
| `RUN-EXIT` | | `run-smoke` (код выхода не 0 — `fail` всех проверок любого сценария) |
| `RUN-FILES` | `run-smoke` | |

Правила `ST-DIST`, `T-AT`, `Q-MEMBERS`, `Q-ETA-TO`, `Q-FREE` покрыты только через колонку «Входит»: они входят в проверки других правил. Отдельного наблюдаемого выхода у них нет: расстояние, поле `at`, состав очереди, приезд «к станции» и `free_at` видны лишь в составе публикации `queue.v1`, которую сравнивает проверка главного правила. Искусственных проверок на них не строим. `T-AT` дополнительно проверяет общая проверка `prove` (`at` не больше наибольшего `ts` входа).

`RUN-EXIT` и `T-ISO` отдельных проверок не имеют: они указаны в `rules` проверок `run-smoke` и `t-now-max`.

### Как строятся спорные места

- **Скорость подъезда.** Машина, которая подъезжает к своей станции и пересекает 1500 м, идёт со скоростью 60 км/ч (шаг 16,67 м): при шаге 10 м (36 км/ч) среди расстояний до станции обязательно окажется значение ближе 7,5 м к порогу (`A-THRESHOLD`). Фаза подобрана: 1508,33 / 1491,67 м у порога решения и 58,33 / 41,67 м у радиуса станции — запас 8,33 м.
- **Ждущие машины.** Несколько машин в очереди у одной станции строятся так, чтобы расчёты рекомендаций не запускались или были заведомо `no_gain`: ждущая машина — это первое сообщение «на станции», а едущая к станции приезжает к освобождению (выигрыш около 40 с, не 60 с). У ждущих `eta` и `wait_seconds` не сравниваются (`A-WAITER-ETA`). В момент освобождения станции в радиусе ждёт не больше одной машины, и её сообщений в момент освобождения нет (`A-WHO-OCCUPIES`).
- **Устаревание.** Границу 30 с / 31 с проверяют по ждущей машине и по занявшей: у едущей машины `eta` зависит от её `ts`, а он на границе не равен «сейчас» (`A-ETA-BASE`). Едущая машина проверяется только в исключённом состоянии и в момент возврата со свежим `ts`.
- **Отстающий поток.** В `dd-late-newer` опоздание каждого сообщения — не больше 10 с (`IN-FORMAT`: до 60 с). Опоздавшая машина догоняет поток до контрольной точки: её последнее сообщение — с `ts` = «сейчас».
- **Один ts, другие координаты.** В `dd-ignore-same-ts` сообщение с тем же `ts` на 100 м ближе — не «скачок на километры»; без `DD-IGNORE` приезд сдвинулся бы на 10 с.

### Известное ограничение

Граница устаревания 30 с / 31 с (`Q-STALE`) проверяется по ждущей и по занявшей станцию машине. По едущей «к станции» машине она не проверяется: у такой машины приезд зависит от `ts` её последнего сообщения, а на границе этот `ts` не равен «сейчас», то есть выходит за способ построения из `A-ETA-BASE`. Едущая машина проверяется только в исключённом состоянии (31 с) и после возврата со свежим `ts`.

Мутация горизонта `Q-HORIZON` `>` → `>=` сценариями не ловится намеренно: приезд отстоит от горизонта 30 мин минимум на 20 с (запас у порогов, `A-THRESHOLD`), равенство в сценариях невозможно.
