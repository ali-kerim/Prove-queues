# prove — проверка решений ТЗ «виртуальные очереди»

> Черновик. Заполняется по ходу работы.

## Запуск

```bash
pip install -r requirements.txt
export PROOF_LLM='claude -p --model sonnet --setting-sources "" --strict-mcp-config --dangerously-skip-permissions'
./prove --task test-task.md --solution solutions/good --out out/good
```

## Устройство

_будет описано_

## Структура

| Путь | Что это |
|---|---|
| `rules/` | мета-правила для LLM |
| `rules/angles/` | новые углы |
| `prove` | пайплайн |
| `generator/` | генератор площадки, телеметрии и ожидаемого выхода |
| `solutions/` | решения, на которых проверялся `prove`; у копий с дефектом есть `DEFECT.md` |
| `example-out/` | результат `prove` на одной копии с дефектом |

## Работа с ИИ

_будет заполнено: инструменты, что делал агент и что мы, 2–3 пойманные ошибки LLM, время и деньги_

## Контрольный прогон на эталонных решениях

`prove` на `solutions/good` и `solutions/good-alt` (26 сценариев, 10 проверок LLM, Sonnet; по три прогона): все `accept`, 87 из 87 проверок `pass`, непроверенных нет. Расхождений между решениями, генератором и каталогом не найдено.

Среда измерения: WSL (Ubuntu) на Windows 10, Python 3.11; время зависит от машины.

| Решение | С LLM | Проверок | Стоимость LLM (измерена) |
|---|---|---|---|
| `good` | 35–68 с | 87 pass | 0,077–0,092 USD |
| `good-alt` | 29–39 с | 87 pass | 0,080–0,083 USD |

Стоимость взята из `total_cost_usd` ответа `claude -p --output-format json` (один вызов на прогон). Без LLM прогон бесплатный.

Калибровка на 26 решениях (24 копии с дефектами: 24 из 24 `reject`, без углов 22 из 24; ложных отклонений нет) — в [CALIBRATION.md](CALIBRATION.md).
