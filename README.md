# Агент контроля изменений конфигурационных файлов

Учебный проект: Python-агент сравнивает конфигурационные файлы с эталоном,
показывает различия по строкам, пишет журнал и умеет восстановить отдельный файл.

## Структура

```
C:\Users\Александр\linux\
├─ agent.py
├─ config.yaml
├─ .env.example
├─ requirements.txt
├─ README.md
└─ configs\
   ├─ nginx.conf
   ├─ app.ini
   └─ settings.yaml
```

## Установка

```powershell
cd C:\Users\Александр\linux
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

## Настройка

1. Скопируйте `.env.example` в `.env`.
2. Для Telegram-уведомлений заполните `TELEGRAM_BOT_TOKEN` и `TELEGRAM_CHAT_ID`,
   в `config.yaml` поставьте `telegram.enabled: true`.
3. Пути в `config.yaml` уже настроены на `C:/Users/Александр/linux`.

## Команды

```powershell
python agent.py init
python agent.py check
python agent.py diff nginx.conf
python agent.py restore nginx.conf
```

## Проверка результата

1. `python agent.py init`
2. Измените порт в `configs\nginx.conf`, удалите `configs\app.ini`,
   создайте `configs\new.yaml`.
3. `python agent.py check` — 3 расхождения.
4. `python agent.py restore app.ini` — подтвердите `y`.
5. `python agent.py check` — осталось 2 расхождения.

## Безопасность

- `.env` не коммитить.
- Токены и переписку не публиковать.