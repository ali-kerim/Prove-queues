# Пример результата `prove`

Это вывод `prove` на копии с дефектом `solutions/defect-n05-no-horizon` (в ней убран горизонт очереди 30 минут, см. `solutions/defect-n05-no-horizon/DEFECT.md`). Вердикт `reject`: провалена одна проверка из 113, `Q-HORIZON:q-horizon-edge:one-inside` (в очереди S1 ожидали одну машину, получили две).

- `summary.txt` — краткая сводка: вердикт, сколько проверок, сколько не проверено.
- `verdict.json` — все проверки с id, статусом и пояснением (у проверок LLM в пояснении — файл и строка в коде решения).

Рабочие файлы прогона (`work/`: вход и выход каждого сценария, промпт и ответ LLM, копия решения) в пример не включены — они весят около 500 КБ. `prove` кладёт их в `<out>/work/`.

Команда (Sonnet, один вызов LLM, 29 с, 0,088 USD):

```bash
./prove --task test-task.md --solution solutions/defect-n05-no-horizon --out example-out
```
