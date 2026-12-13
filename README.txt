для линукса и мака нужно раз разрешить выполнение скрипта

в терминале в папке проекта написать

chmod +x run.sh

если ошибок не было то запустить

./run.sh

Когда в терминале появится строка вроде Application startup complete, открой браузер и перейди по адресу:

http://localhost:8080/ — карта и выбор маршрута
http://localhost:8080/docs — документация API


Если произошла ошибка можно ввести просто эти команды вручную построчно

python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -e .
uvicorn app.main:app --reload --host 0.0.0.0 --port 8080



На Linux/macOS один раз разреши запуск командой chmod +x start_all.sh, а дальше запускай через ./start_all.sh. На Windows можно запускать start_all.bat из cmd или двойным кликом (если Docker Desktop уже запущен).