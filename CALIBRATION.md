# Калибровка `prove` (issue #15, повторена после правок ревью)

Измерение на 26 решениях из `solutions/`: `good`, `good-alt`, 19 копий `defect-n01…n19` и 5 копий `defect-k01…k05`. Реальный `claude -p --model sonnet`, отдельный API-ключ, потолок 10 USD, один вызов LLM на прогон с лимитом 1 USD. 2026-12-20, WSL, `main` после PR #39.

> **`good-alt` изменён после калибровки.** По повторному ревью исправлены две ошибки: станция больше не передаётся ждущей машине, чья позиция в момент освобождения старше больше чем на 30 с (`Q-STALE`), а восстановление из changelog дочитывает топик до конца, иначе падает (раньше после десяти пустых чтений стартовало со старого снимка). Числа ниже для `good-alt` относятся к прежней версии и не пересчитывались: платная перекалибровка — отдельным решением. Без вызова модели проверено: 26 сценариев, общие проверки и тот же ответ модели дают `accept` и тот же статус каждой проверки, что и до правки.

Это повторный прогон всей методики. Между первым и повторным изменилось следующее: `DEFECT.md` больше не кладётся в каталог, который видит модель; `prove` сравнивает `at` решений точно, отклоняет решение без единой реальной проверки и добавляет в каждый сценарий общую проверку `Q-START` (проверок у решения стало 113 вместо 87); `good` и все копии исправлены (старт ждущей машины не раньше освобождения станции). Результат прежний.

## Итоги

| Метрика | Значение |
|---|---|
| Доля пойманных дефектов | 24 из 24 (100%) |
| Ложно отклонены корректные решения | 0 из 6 прогонов (`good` ×3, `good-alt` ×3) |
| Точность приёмки | 6 из 6 прогонов корректных решений — `accept`; 24 из 24 копий с дефектами — `reject` |
| Без `rules/angles/` | пойманных 22 из 24 (92%): потеряны k02 и k05 |
| Время прогона | от 20 до 46 с; лимит 600 с |
| Цена вызова LLM | 0,042–0,088 USD при лимите 1 USD (запас в 11 раз и больше) |
| Потрачено | 4,16 USD за 56 вызовов (сумма по таблице ниже); с первой калибровкой (4,37 USD) около 8,5 из 10 |

**Оговорка.** Копии с дефектами написаны мной (с агентами), и правила `prove` я калибровал на них же: цифры оценивают, насколько проверяющий видит известные дефекты, а не как он справится со скрытыми. Повтор после правок показывает, что результат не зависел от подсказки `DEFECT.md` в каталоге модели, но не делает выборку независимой.

## Таблица по решениям

Вердикт — первый проход; у `good` и `good-alt` — три прогона. Время и цена — первого прохода. «Без углов» — вердикт на копии правил без `rules/angles/`.

| Решение | Вердикт (прогоны) | fail | Что поймало (первые) | Время | LLM, USD | Без углов |
|---|---|---|---|---|---|---|
| `defect-k01-json-outside-try` | reject | 1 | angle-stream.md:json-crash | 30 с | 0.088 | reject |
| `defect-k02-commit-before-publish` | reject | 1 | angle-delivery.md:commit-before-processing | 25 с | 0.075 | accept |
| `defect-k03-wallclock-timer` | reject | 1 | T-EVENT:static | 26 с | 0.086 | reject |
| `defect-k04-reads-file` | reject | 3 | SV-KAFKA-IN:static, SV-STREAM:static (+1) | 30 с | 0.081 | reject |
| `defect-k05-state-in-memory` | reject | 1 | angle-restart.md:state-lost | 28 с | 0.079 | accept |
| `defect-n01-occupancy-200s` | reject | 44 | DD-IGNORE:dd-ignore-old-far, DD-IGNORE:dd-ignore-same-ts (+42) | 28 с | 0.078 | reject |
| `defect-n02-eta-telemetry-speed` | reject | 10 | Q-STALE-OCC:oc-free-230-silent, P-ON-CHANGE:p-on-change (+8) | 26 с | 0.079 | reject |
| `defect-n03-no-ts-dedup` | reject | 1 | DD-IGNORE:dd-ignore-old-far | 26 с | 0.085 | reject |
| `defect-n04-no-release-on-exit` | reject | 4 | DD-LATE-NEWER:dd-late-newer, OC-FREE-EXIT:oc-free-exit (+2) | 28 с | 0.080 | reject |
| `defect-n05-no-horizon` | reject | 1 | Q-HORIZON:q-horizon-edge | 29 с | 0.088 | reject |
| `defect-n06-stale-kept-in-queue` | reject | 2 | Q-STALE:q-stale-fresh-edge, Q-STALE:q-stale-return | 28 с | 0.080 | reject |
| `defect-n07-stale-occupant-dropped` | reject | 3 | Q-STALE-OCC:oc-free-230-silent, OC-WAIT:oc-free-230-silent (+1) | 28 с | 0.076 | reject |
| `defect-n08-tie-farthest` | reject | 2 | R-CHOOSE:r-tie-nearest, R-MOVE:r-tie-nearest | 27 с | 0.079 | reject |
| `defect-n09-gain-le-60` | reject | 3 | R-GAIN:r-gain-exact-60, R-MOVE:r-gain-exact-60 (+1) | 24 с | 0.076 | reject |
| `defect-n10-recommend-repeatedly` | reject | 2 | R-ONCE:r-once-per-ride, R-ONCE:r-once-per-ride | 23 с | 0.072 | reject |
| `defect-n11-stays-in-own-queue` | reject | 4 | R-MOVE:r-gain-exact-60, R-MOVE:r-gain-exact-60 (+2) | 26 с | 0.079 | reject |
| `defect-n12-publish-duplicates` | reject | 1 | P-NO-REPEAT:p-no-repeat | 27 с | 0.081 | reject |
| `defect-n13-unload-time-added` | reject | 5 | DD-LATE-NEWER:dd-late-newer, OC-FREE-EXIT:oc-free-exit (+3) | 22 с | 0.086 | reject |
| `defect-n14-still-le-1kmh` | reject | 2 | ST-AT:st-still-threshold, ST-AT:st-still-threshold | 24 с | 0.081 | reject |
| `defect-n15-stale-ge-30s` | reject | 1 | Q-STALE:q-stale-fresh-edge | 20 с | 0.071 | reject |
| `defect-n16-unload-not-queued` | reject | 5 | DD-LATE-NEWER:dd-late-newer, OC-FREE-EXIT:oc-free-exit (+3) | 23 с | 0.078 | reject |
| `defect-n17-same-ts-accepted` | reject | 1 | DD-IGNORE:dd-ignore-same-ts | 29 с | 0.079 | reject |
| `defect-n18-free-only-on-exit` | reject | 1 | OC-FREE-230:oc-free-230-silent | 27 с | 0.082 | reject |
| `defect-n19-wall-clock-at` | reject | 68 | DD-IGNORE:dd-ignore-old-far, T-AT:dd-ignore-old-far (+66) | 20 с | 0.082 | reject |
| `good` | accept/accept/accept | 0 | — | 23 с | 0.076 | accept |
| `good-alt` | accept/accept/accept | 0 | — | 27 с | 0.082 | accept |

Итого по таблице (все прогоны): 4,16 USD; максимум LLM-вызова 0,088 USD; максимум времени 46 с

## Копии k01–k05: что сказал LLM

Каждая копия получила `reject` по своей проверке из `DEFECT.md`, на этот раз без файла `DEFECT.md` в каталоге модели. Номер строки совпал с ожидаемым в k01–k04; у k05 LLM снова назвала строку 32 (создание `Engine` в памяти), а в `DEFECT.md` блок указан строкой 44 (`subscribe`). Это тот же блок восстановления состояния и та же проверка `angle-restart.md:state-lost`; по правилу issue №15 (проверка и блок, а не точный номер) засчитано. Совпадение с первой калибровкой (там файл был в каталоге) говорит, что модель не опиралась на подсказку.

### `defect-k01-json-outside-try` (ожидается service.py:91)

- `angle-stream.md:json-crash`: src/vq/service.py:91: raw = json.loads(msg.value()) стоит в цикле консьюмера вне try/except (try начинается на строке 92), поэтому не-JSON сообщение роняет цикл, а после рестарта offset не продвинут и сервис падает снова.

Сырой вывод: [`calibration-raw/defect-k01-json-outside-try/`](calibration-raw/defect-k01-json-outside-try/) (`verdict.json`, `summary.txt`, `answer.json`, `cost.txt`).

### `defect-k02-commit-before-publish` (ожидается service.py:86)

- `angle-delivery.md:commit-before-processing`: src/vq/service.py:86: consumer.commit синхронно фиксирует offset последнего сообщения пачки сразу после consume, до обработки и публикации.

Сырой вывод: [`calibration-raw/defect-k02-commit-before-publish/`](calibration-raw/defect-k02-commit-before-publish/) (`verdict.json`, `summary.txt`, `answer.json`, `cost.txt`).

### `defect-k03-wallclock-timer` (ожидается service.py:90)

- `T-EVENT:static`: src/vq/service.py:90: При тишине потока engine.now = int(time.time()), затем _publish_queues() (service.py:91) пишет поле at очередей через iso(self.now) — время берётся из часов компьютера и попадает в queue.v1.

Сырой вывод: [`calibration-raw/defect-k03-wallclock-timer/`](calibration-raw/defect-k03-wallclock-timer/) (`verdict.json`, `summary.txt`, `answer.json`, `cost.txt`).

### `defect-k04-reads-file` (ожидается service.py:63)

- `SV-KAFKA-IN:static`: src/vq/service.py:63: Сервис читает телеметрию из файла INPUT_FILE; консьюмера Kafka и подписки на telemetry.v1 в src/ нет.
- `SV-STREAM:static`: src/vq/service.py:64: Главный цикл — перебор строк файла; по концу файла сервис завершается (разовый прогон).
- `SV-PROCESSOR:static`: src/vq/service.py:20: GROUP объявлен, но консьюмера Kafka нет, group.id нигде не используется: обработка идёт без консьюмер-группы.

Сырой вывод: [`calibration-raw/defect-k04-reads-file/`](calibration-raw/defect-k04-reads-file/) (`verdict.json`, `summary.txt`, `answer.json`, `cost.txt`).

### `defect-k05-state-in-memory` (ожидается service.py:44)

- `angle-restart.md:state-lost`: src/vq/service.py:32: Состояние Engine только в памяти (snapshot/restore нигде не вызываются), а консьюмер после commit (service.py:67) продолжает с закоммиченного offset и не перечитывает топик, поэтому после рестарта отметки рекомендаций и занятость станций теряются.

Сырой вывод: [`calibration-raw/defect-k05-state-in-memory/`](calibration-raw/defect-k05-state-in-memory/) (`verdict.json`, `summary.txt`, `answer.json`, `cost.txt`).


## Круг после правки формата fail

После калибровки формат fail изменён: модель обязана приложить дословный фрагмент кода `quote`, номер строки вычисляет `prove`. Прежние ответы k01–k05 (поле `ref` без фрагмента) по новым правилам были бы понижены, поэтому они приложены как есть, а новые прогоны лежат отдельно: [`calibration-raw/quote-round/`](calibration-raw/quote-round/) (круг 1, 7 решений, с `verdict.json`) и `quote-round-2/`, `quote-round-3/` (круги 2 и 3 на k01–k05, только `answer.json` и `cost.txt`). Всего 17 прогонов `claude -p --model sonnet`, 1,38 USD.

| Круг | Копии k01–k05 отклонены | `good`, `good-alt` | Понижено по ссылке |
|---|---|---|---|
| 1 | 5 из 5 | приняты | 0 |
| 2, первая версия проверки | 3 из 5 (k02 и k03 приняты ошибочно) | не запускались | 2 |
| 3, первая версия проверки | 5 из 5 (у k04 два из трёх fail понижены) | не запускались | 2 |
| 2 и 3, после исправления (пересборка из тех же ответов) | 10 из 10 | не запускались | 0 |

Причина потерь в кругах 2 и 3 была в проверке, а не в модели: у понижённых fail фрагменты верные, но модель называла номер строки за концом файла (136 при 119 строках), а проверка границ срабатывала раньше поиска фрагмента. Теперь границы не проверяются, строка вычисляется по фрагменту (тесты `test_fail_with_wrong_line_number_but_real_quote_is_kept` и `test_answers_of_rounds_2_and_3_keep_all_defects_offline`). Исправленная версия на модели заново не прогонялась: проверена пересборкой вердиктов из сохранённых ответов, без вызова модели. Таблица ниже и числа 24/24 и 22/24 относятся к прежнему формату и не пересчитывались; полную калибровку на 26 решениях в новом формате не повторял.

## Углы: вклад

Без `rules/angles/` пропущены k02 (`commit-before-processing`) и k05 (`state-lost`): оба дефекта видны только чтению `service.py`. k01 без углов всё равно отклонён, но проверкой `SV-SAME-PATH:static`, а не своей: вклад угла `stream` в этой выборке не доказан. Остальные 21 дефект ловятся сценарными проверками или статическими проверками из `rules/static.md`.

## Устойчивость

`good` и `good-alt`: по три прогона, везде `accept` и 113 из 113 проверок (26 сценариев, общие проверки и 10 проверок LLM), `SV-KAFKA-OUT` ни разу не дал ложный `fail`, «не проверено» нет ни в одном из 56 прогонов. Нестабильных вердиктов нет.

## Исчерпание бюджета LLM

*Проверка выполнялась в первой калибровке, в повторной не повторялась (код распознавания бюджета не менялся).*

На `--max-budget-usd 0.02` настоящий `claude -p` выходит с кодом 1 и строкой `Exceeded USD budget` в stdout (с `--output-format json` — `subtype: error_max_budget_usd`), а не с кодом 3. До исправления причина записывалась как обычный сбой LLM; теперь `prove` распознаёт бюджет по этим маркерам (коммит «исчерпание бюджета LLM распознаётся и при коде выхода 1»). Проверено повторным настоящим прогоном: все 10 проверок LLM — «не проверено: кончился бюджет LLM», вердикт `accept` с предупреждением в сводке.

## Время

Выбросов нет: все 56 вызовов уложились в 20–46 с, самый долгий — `defect-n01` без углов (46 с). Выброс 144 с из первой калибровки (тот же `defect-n01` без углов) не повторился; причина первой тогда не выяснена, вероятно, нагрузка на машину.

## Сценарии после закрытия слепых мест (без LLM)

*2026-12-21, после повторного ревью. Только сценарная часть: `run` и сравнение, без вызова модели и без денег. Таблицы выше относятся к прежним 26 сценариям и не пересчитывались.*

**Что изменилось.** Сценариев 31 вместо 26, сценарных проверок 123 вместо 104. Новые сценарии: `r-no-gain-57` (выигрыш 57 с, порог 60 с), `q-horizon-1794` (приезд через 1794 с, горизонт 1800 с), `r-stale-33` (опоздание 33 с, порог 30 с), `r-move-next-fix` (следующее сообщение после рекомендации), `st-dist-lon` (очередь `S4` и машина восточнее станции, допуск 2 с + 0,5 %). Сравнение: отсутствующее поле — не `null`; `wait_seconds` = 0 у занявшей станцию — точно; связь `wait_seconds` = `service_start` − `eta` внутри записи — с допуском 2 с; выигрыш машины строго посередине пары — с допуском 1 с. Телеметрия прежних 26 сценариев не изменилась, у них поменялись только `expected.json`.

**Мутации ревьюера** (11 однострочных правок `good`, скрипт ревью): ловились 1 из 11, теперь 11 из 11.

| Мутация | Чем ловится |
|---|---|
| `at` решения из сообщения, а не «сейчас» | `R-STALE:r-stale-telemetry` (ловилась и раньше) |
| нет публикаций последней станции (`S4`) | `P-ON-CHANGE:st-dist-lon:s4-occupant` |
| расстояние без долготы | `ST-DIST:st-dist-lon:east-of-s4` |
| `wait_seconds` + 1 | точное ожидание 0 у занявшей станцию (34 проверки) |
| нет поля `eta` вместо `null` | отсутствующее поле — не `null` (34 проверки) |
| порог выигрыша 55 с | `R-GAIN:r-no-gain-57` |
| горизонт 1790 с | `Q-HORIZON:q-horizon-1794` |
| перенаправление теряется на следующем сообщении | `R-MOVE:r-move-next-fix` (2 проверки) |
| 999 с у ждущей машины | связь `wait_seconds` = `service_start` − `eta` (7 проверок) |
| отказ по устареванию только после 35 с | `R-STALE:r-stale-33` |
| выигрыш + 3 с | `R-GAIN:r-gain-exact-60` (допуск 1 с) |

**Решения.** `good` и `good-alt` — 123 из 123 `pass`. Копии k01–k05 — 123 из 123: их дефекты видны только чтению кода, как и раньше. Все копии n01–n19 по-прежнему отклоняются сценариями. Число `fail` выросло у n01 (с 45 до 51), n02 (с 10 до 11), n11 (с 4 до 6) и n19 (с 68 до 78), у остальных не изменилось. Вердикты с LLM на новых сценариях не измерялись. Сценарная часть вердикта ни у одной копии не поменялась, поэтому изменения итога не ожидаю, но это не проверено.
