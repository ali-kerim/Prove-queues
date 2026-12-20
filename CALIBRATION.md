# Калибровка `prove` (issue #15)

Измерение на 26 решениях из `solutions/`: `good`, `good-alt`, 19 копий `defect-n01…n19` и 5 копий `defect-k01…k05`. Реальный `claude -p --model sonnet`, отдельный API-ключ, потолок 10 USD, один вызов LLM на прогон с лимитом 1 USD. 2026-12-20, WSL, `main` на PR #34.

## Итоги

| Метрика | Значение |
|---|---|
| Доля пойманных дефектов | 24 из 24 (100%) |
| Ложно отклонены корректные решения | 0 из 6 прогонов (`good` ×3, `good-alt` ×3) |
| Точность приёмки | 6 из 6 прогонов корректных решений — `accept`; 24 из 24 копий с дефектами — `reject` |
| Без `rules/angles/` | пойманных 22 из 24 (92%): потеряны k02 и k05 |
| Время прогона | 24–68 с в первом проходе (один выброс 144 с в прогоне без углов, см. ниже); лимит 600 с |
| Цена вызова LLM | 0,065–0,092 USD при лимите 1 USD (запас в 11 раз и больше). Максимум 0,092 — пробный прогон `good` с холодным кэшем; самое большое по коду решение `good-alt` (`src/` 21,9 КБ) стоило 0,083 USD. Промпт у всех решений одинаков (около 19 КБ правил), код модель читает сама, поэтому цену определяют правила и число прочитанных файлов, а не размер решения |
| Потрачено | около 4,4 USD из 10 (сумма по таблице ниже плюс три проверки бюджета) |

**Оговорка.** Копии с дефектами написаны мной (с агентами), и правила `prove` я калибровал на них же: цифры оценивают, насколько проверяющий видит известные дефекты, а не как он справится со скрытыми.

## Таблица по решениям

Вердикт — первый проход; у `good` и `good-alt` — три прогона. Время и цена — первого прохода (у `good` — первого пробного, холодный запуск). «Без углов» — вердикт на копии правил без `rules/angles/`.

| Решение | Вердикт (прогоны) | fail | Что поймало (первые) | Время | LLM, USD | Без углов |
|---|---|---|---|---|---|---|
| `defect-k01-json-outside-try` | reject | 1 | angle-stream.md:json-crash | 27 с | 0.081 | reject |
| `defect-k02-commit-before-publish` | reject | 1 | angle-delivery.md:commit-before-processing | 27 с | 0.079 | accept |
| `defect-k03-wallclock-timer` | reject | 1 | T-EVENT:static | 24 с | 0.086 | reject |
| `defect-k04-reads-file` | reject | 3 | SV-KAFKA-IN:static, SV-STREAM:static (+1) | 25 с | 0.077 | reject |
| `defect-k05-state-in-memory` | reject | 1 | angle-restart.md:state-lost | 27 с | 0.078 | accept |
| `defect-n01-occupancy-200s` | reject | 44 | DD-IGNORE:dd-ignore-old-far, DD-IGNORE:dd-ignore-same-ts (+42) | 27 с | 0.081 | reject |
| `defect-n02-eta-telemetry-speed` | reject | 10 | Q-STALE-OCC:oc-free-230-silent, P-ON-CHANGE:p-on-change (+8) | 25 с | 0.077 | reject |
| `defect-n03-no-ts-dedup` | reject | 1 | DD-IGNORE:dd-ignore-old-far | 28 с | 0.085 | reject |
| `defect-n04-no-release-on-exit` | reject | 4 | DD-LATE-NEWER:dd-late-newer, OC-FREE-EXIT:oc-free-exit (+2) | 28 с | 0.080 | reject |
| `defect-n05-no-horizon` | reject | 1 | Q-HORIZON:q-horizon-edge | 25 с | 0.078 | reject |
| `defect-n06-stale-kept-in-queue` | reject | 2 | Q-STALE:q-stale-fresh-edge, Q-STALE:q-stale-return | 25 с | 0.078 | reject |
| `defect-n07-stale-occupant-dropped` | reject | 2 | Q-STALE-OCC:oc-free-230-silent, OC-WAIT:oc-free-230-silent | 25 с | 0.076 | reject |
| `defect-n08-tie-farthest` | reject | 2 | R-CHOOSE:r-tie-nearest, R-MOVE:r-tie-nearest | 26 с | 0.081 | reject |
| `defect-n09-gain-le-60` | reject | 3 | R-GAIN:r-gain-exact-60, R-MOVE:r-gain-exact-60 (+1) | 26 с | 0.075 | reject |
| `defect-n10-recommend-repeatedly` | reject | 2 | R-ONCE:r-once-per-ride, R-ONCE:r-once-per-ride | 28 с | 0.088 | reject |
| `defect-n11-stays-in-own-queue` | reject | 4 | R-MOVE:r-gain-exact-60, R-MOVE:r-gain-exact-60 (+2) | 25 с | 0.082 | reject |
| `defect-n12-publish-duplicates` | reject | 1 | P-NO-REPEAT:p-no-repeat | 24 с | 0.078 | reject |
| `defect-n13-unload-time-added` | reject | 5 | DD-LATE-NEWER:dd-late-newer, OC-FREE-EXIT:oc-free-exit (+3) | 24 с | 0.078 | reject |
| `defect-n14-still-le-1kmh` | reject | 2 | ST-AT:st-still-threshold, ST-AT:st-still-threshold | 27 с | 0.081 | reject |
| `defect-n15-stale-ge-30s` | reject | 1 | Q-STALE:q-stale-fresh-edge | 27 с | 0.079 | reject |
| `defect-n16-unload-not-queued` | reject | 5 | DD-LATE-NEWER:dd-late-newer, OC-FREE-EXIT:oc-free-exit (+3) | 31 с | 0.080 | reject |
| `defect-n17-same-ts-accepted` | reject | 1 | DD-IGNORE:dd-ignore-same-ts | 27 с | 0.079 | reject |
| `defect-n18-free-only-on-exit` | reject | 1 | OC-FREE-230:oc-free-230-silent | 26 с | 0.080 | reject |
| `defect-n19-wall-clock-at` | reject | 68 | DD-IGNORE:dd-ignore-old-far, T-AT:dd-ignore-old-far (+66) | 25 с | 0.078 | reject |
| `good` | accept/accept/accept | 0 | — | 68 с | 0.092 | accept |
| `good-alt` | accept/accept/accept | 0 | — | 29 с | 0.083 | accept |

Итого по таблице (все прогоны, кроме проверок бюджета): 4.24 USD; максимум LLM-вызова 0.092 USD; максимум времени 144 с


## Копии k01–k05: что сказал LLM

Каждая копия получила `reject` по своей проверке из `DEFECT.md`. Номер строки совпал с ожидаемым в k01–k04; у k05 LLM назвала строку 32 (создание `Engine` в памяти), а в `DEFECT.md` блок указан строкой 44 (`subscribe`). Это тот же блок восстановления состояния и та же проверка `angle-restart.md:state-lost`; по правилу issue №15 (проверка и блок, а не точный номер) засчитано.

### `defect-k01-json-outside-try` (ожидается service.py:91)

- `angle-stream.md:json-crash`: src/vq/service.py:91: json.loads(msg.value()) стоит вне try/except (try начинается на строке 92); битое сообщение бросит исключение, уронит цикл, а после рестарта сервис упадёт на нём снова.

Сырой вывод: `verdict.json` и `llm.stdout` прогона (хранятся у автора, в репозиторий не входят).

### `defect-k02-commit-before-publish` (ожидается service.py:86)

- `angle-delivery.md:commit-before-processing`: src/vq/service.py:86: consumer.commit(asynchronous=False) выполняется сразу после consume(), до обработки и публикации пачки; при падении результаты потеряются.

Сырой вывод: `verdict.json` и `llm.stdout` прогона (хранятся у автора, в репозиторий не входят).

### `defect-k03-wallclock-timer` (ожидается service.py:90)

- `T-EVENT:static`: src/vq/service.py:90: При тишине потока engine.now = int(time.time()) берёт время из часов компьютера, затем _publish_queues пишет его в поле at и считает очередь на «сейчас» по настенным часам — это влияет на содержимое queue.v1.

Сырой вывод: `verdict.json` и `llm.stdout` прогона (хранятся у автора, в репозиторий не входят).

### `defect-k04-reads-file` (ожидается service.py:63)

- `SV-KAFKA-IN:static`: src/vq/service.py:63: Сервис читает телеметрию из файла INPUT_FILE; консьюмера Kafka с подпиской на telemetry.v1 в коде нет.
- `SV-STREAM:static`: src/vq/service.py:64: Цикл идёт по строкам файла и завершается по его концу (разовый прогон), а не работает на непрерывном потоке.
- `SV-PROCESSOR:static`: src/vq/service.py:20: GROUP задан, но консьюмера Kafka нет, group.id нигде не используется; чтение идёт без группы и подписки.

Сырой вывод: `verdict.json` и `llm.stdout` прогона (хранятся у автора, в репозиторий не входят).

### `defect-k05-state-in-memory` (ожидается service.py:44)

- `angle-restart.md:state-lost`: src/vq/service.py:32: Состояние Engine только в памяти (service.py:32), нигде не сохраняется; после рестарта чтение продолжается с закоммиченного offset (commit на строке 67, auto.offset.reset лишь для отсутствия коммита), топик с начала не перечитывается — отметки рекомендаций и занятость станций теряются.

Сырой вывод: `verdict.json` и `llm.stdout` прогона (хранятся у автора, в репозиторий не входят).


## Углы: вклад

Без `rules/angles/` пропущены k02 (`commit-before-processing`) и k05 (`state-lost`): оба дефекта видны только чтению `service.py`. k01 без углов всё равно отклонён, но проверкой `SV-SAME-PATH:static`, а не своей: вклад угла `stream` в этой выборке не доказан. Остальные 21 дефект ловятся сценарными проверками или статическими проверками из `rules/static.md`.

## Устойчивость

`good` и `good-alt`: по три прогона, везде `accept` и 87 из 87 проверок (до добавления общей проверки `Q-START`: теперь 113), `SV-KAFKA-OUT` ни разу не дал ложный `fail`. Нестабильных вердиктов нет; правила не менялись.

## Исчерпание бюджета LLM

На `--max-budget-usd 0.02` настоящий `claude -p` выходит с кодом 1 и строкой `Exceeded USD budget` в stdout (с `--output-format json` — `subtype: error_max_budget_usd`), а не с кодом 3. До исправления причина записывалась как обычный сбой LLM; теперь `prove` распознаёт бюджет по этим маркерам (коммит «исчерпание бюджета LLM распознаётся и при коде выхода 1»). Проверено повторным настоящим прогоном: все 10 проверок LLM — «не проверено: кончился бюджет LLM», вердикт `accept` с предупреждением в сводке.

## Выброс по времени

`defect-n01` в прогоне без углов занял 144 с против 27 с в первом проходе; вердикт тот же. Причина не выяснена (вероятно, нагрузка на машину); лимит 600 с не затронут.
