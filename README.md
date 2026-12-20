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
