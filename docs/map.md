# Карта репозитория

Куда открывать код. Границы системы и приёмка — в [architecture.md](architecture.md). Очередность работ — в [stages.md](stages.md). Этот файл не повторяет их.

## Текущий этап

Этап **2** в [stages.md](stages.md) закрыт на модели: обрыв одного звена приводит руку в одну позу, стоп отменяет отход. Страница программы — `/`, платы — `/color`, светодиод — `/color/lamp`. Дальше этап **3**, рука в аудитории. Прошивку звеньев ещё не писать и не разворачивать серверы головы, архива, SCADA и участка. Кадр `ARMF` не писать: защита канала — этап 10, в конце.

## Уровни

| Каталог | Сейчас | Куда смотреть |
| --- | --- | --- |
| `robot_pc` | Пульт точек, модель отхода, поиск ESP32, цвет W5500 | Точки входа ниже |
| `controller/w5500_evb_pico` | MicroPython: DHCP, объявление, TCP, светодиод, OLED | `main.py`, `config.py` |
| `controller/esp32` | Только заголовки буфера, отхода, маяка и мигания | `include/` |
| `messages` | Имена сообщений между уровнями | `messages/src/messages/` |
| `head`, `historian`, `scada`, `cell` | Классы-каркас, серверов нет | Пакет `src/<уровень>/` |

`messages` не заменяет локальные кадры между компьютером руки и платой. Кадры ESP32 — `robot_pc/src/robot_pc/link/beacon.py` и `robot_pc/src/robot_pc/contracts/discovery.py`. Кадры W5500 — `robot_pc/src/robot_pc/link/color.py`.

## Точки входа

Скрипты объявлены в `robot_pc/pyproject.toml`. Интерпретатор — Python 3.12+ из `.venv` в корне репозитория.

| Процесс | Запуск | Файл |
| --- | --- | --- |
| Пульт | `robot-pc-api`, `127.0.0.1:8080` | `robot_pc/src/robot_pc/api/__main__.py` |
| Связь | `robot-pc-link` | `robot_pc/src/robot_pc/link/__main__.py` |
| Зрение | `robot-pc-vision` | `robot_pc/src/robot_pc/vision/__main__.py` — сразу завершается |

Сборка HTTP — `robot_pc/src/robot_pc/api/app.py`. Страницы лежат в `robot_pc/src/robot_pc/web/`.

Прошивка W5500 копируется на плату отдельно. Pytest её не исполняет. Заметки по прошивке: `docs/прошивка_от_Аверченко.md`.

## Задача → файлы

Открывать только строку задачи.

| Задача | Файлы |
| --- | --- |
| Цвет W5500 | `robot_pc/src/robot_pc/link/color.py`, `color_hub.py`, `api/routes/color.py`, `web/color.html`, `controller/w5500_evb_pico/main.py`, `config.py`. Тест: `robot_pc/tests/test_color.py` |
| Поиск ESP32 | `link/discovery.py`, `listener.py`, `registry.py`, `interfaces.py`, `beacon.py`, `state.py`, `contracts/discovery.py`, `api/routes/discovery.py`. Тест: `tests/test_discovery.py` |
| Программа точек | `program/`, `api/routes/program.py`, `web/program.html`, `programs/demo.json`. Тесты: `tests/test_program_*.py` |
| Мигание с пульта | `link/blink.py`, `api/routes/panel.py`, `web/index.html`. Тест: `tests/test_panel.py` |
| Команды пульта | `api/routes/console.py`, `contracts/commands.py` |
| Зрение | `vision/`, наружу только `contracts/targets.py`. В буфер звеньев кадр не пишется |
| Полиномы и отход | `link/polynomial.py`, `link/joint_model.py`, `link/supervisor.py`, `programs/limits.json`. Тесты: `tests/test_polynomial.py`, `tests/test_joint_model.py`, `tests/test_supervisor.py`. Прошивку не писать |
| Приводы аудитории | Пока не писать. Этап 3 в `docs/stages.md`: геометрия руки, пределы каждого сустава, исполнение буфера на Nucleo |
| Защита канала | Пока не писать. Этап 10 в `docs/stages.md`, кадр `ARMF` в `docs/architecture.md` |
| Учёт, архив, SCADA, участок | `head/`, `historian/`, `scada/`, `cell/`, контракты в `messages/` |

Маршруты пульта: `/`, `/session`, `/session/login`, `/session/logout`, `/program`, `/program/document`, `/program/document/file`, `/program/pose`, `/program/preview`, `/program/inspect`, `/program/fault`, `/program/run`, `/program/step`, `/program/stop`, `/status`, `/blink`, `/health`, `/controllers`, `/console/commands`, `/video/live`, `/color`, `/color/lamp`, `/color/status`, `/color/pair`, `/color/unlock`, `/color/set`.

Браузер ходит только в пульт. Плату вызывает процесс связи или `ColorHub`.

## Проверки

Из каталога `robot_pc`:

```sh
../.venv/bin/python -m pytest
```

Каталог `src` подключён в `robot_pc/pyproject.toml`, отдельный `PYTHONPATH` не нужен. Тесты гоняют контракт кадров и ветки процесса связи на компьютере: маяк, мигание, объявление цвета и код с экрана. Кабель, DHCP, светодиод и OLED они не подтверждают. Прошивка ESP32 в репозитории — заголовки. MicroPython W5500 pytest не запускает.

## Что не индексировать

`.venv`, `venv`, `__pycache__`, `.pytest_cache`, сборки PlatformIO и прошивочные `*.elf`, `*.bin`, `*.map`. Список для Cursor — `.cursorignore`.
