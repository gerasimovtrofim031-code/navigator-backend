# Скрипты запуска

Все скрипты рассчитаны на запуск из любого каталога: они сами переходят в
корень проекта, создают `.venv`, ставят зависимости и поднимают
`app.main:app` на `18081` (`PORT`, `HOST`).

| Платформа | Только API | API + локальный OSRM в Docker |
| --- | --- | --- |
| Linux, macOS | `scripts/unix/run.sh` | `scripts/unix/start_all.sh` |
| Windows | `scripts/windows/run.bat` | `scripts/windows/start_all.bat` |

- `run` использует `OSRM_BASE_URL` из `.env` и не требует Docker.
- `start_all` пытается поднять контейнер OSRM; если Docker или каталог с
  графом недоступны, работает как `run`.
- Ключи и адреса задаются в `.env` (шаблон — `.env.example`), не в скриптах.
- Перед первым запуском на Linux/macOS: `chmod +x scripts/unix/*.sh`.
