#!/bin/bash
# Запуск тестов из корня репозитория (Linux/WSL): bash tests/run_wsl.sh
# Долгие тесты (50 копий): PROVE_LONG_TESTS=1 bash tests/run_wsl.sh -k long
cd "$(dirname "$0")/.." && exec python3 -m unittest discover -s tests -v "$@"
