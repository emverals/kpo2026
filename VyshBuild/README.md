# ВышBuild

Учебный CI-лайт для приёма домашних работ (ДЗ №3 по КПО: синхронное межсервисное взаимодействие). Студент загружает работу, система сохраняет файл, статически проверяет, похожа ли она на собираемый проект, и возвращает отчёт; преподаватель видит сводку по заданию. Три процесса, три Docker-образа, три разделённых тома, единственный публичный вход через API Gateway.

## 1. Запуск и куда зайти

Нужны Docker и docker compose v2; Python 3.11+ для генерации примеров и тестов. Другой порт: `GATEWAY_PORT=9000 docker compose up --build`. Сбросить все данные: `docker compose down -v`.
```bash
cd VyshBuild
docker compose up --build          # три сервиса, первый запуск собирает образы
python examples/make_samples.py    # во втором терминале: создаёт examples/samples/
```

| Что | Адрес |
|---|---|
| Swagger Gateway (скрипты и стили отдаются из образа, без CDN и интернета) | `http://localhost:18083/docs`, схема `/openapi.json` |
| Дашборд преподавателя | `http://localhost:18083/dashboard` |
| Состояние сервисов | `http://localhost:18083/health` |
| Postman | импортировать `postman/VyshBuild.postman_collection.json`, `base_url` уже `http://localhost:18083`; файлы примеров при необходимости выбрать вручную из `examples/samples/` |

## 2. Состав и статусы

| Сервис | Отвечает за | Хранит | Том | Доступ |
|---|---|---|---|---|
| API Gateway (`gateway/`) | Публичный API, валидация, реестр сдач (кто, когда, задание), оркестрация «сохранить, затем проверить», HTML-карточка и дашборд | `submissions` (SQLite) | `gateway_data` | единственный опубликованный порт |
| File Storing Service (`file_store/`) | Принять байты, посчитать sha256, отдать файл и метаданные по `artifact_id` | файлы и `artifacts` (SQLite) | `store_data` | только внутренняя сеть |
| File Analysis Service (`file_analysis/`) | Забрать файл у Store по HTTP, статически проверить, сохранить и выдать отчёт | `reports` (SQLite) | `analysis_data` | только внутренняя сеть |

Общей базы нет, каждый сервис читает только свои таблицы: Store не знает о сдачах и студентах, Analysis не читает реестр и диск Store, Gateway не анализирует файлы и не хранит байты. Store и Analysis не публикуют порты, поэтому отказы демонстрируются через `docker compose stop`. Остальное в каталоге: `docker-compose.yml`, `examples/make_samples.py`, `postman/VyshBuild.postman_collection.json`, `tests/`.

Статусы сдачи в реестре: `received` (зарегистрирована) → `stored` (файл сохранён) → `success` | `failed` (есть отчёт, заполнены `report_id` и `success`). Если Store не ответил, сдача получает `store_failed`; если Analysis, то `analysis_failed`; в обоих случаях заполнены `error_code` и `error_message`. `received` и `stored` длятся доли секунды; застрявшая в них сдача означает перезапуск Gateway посреди цепочки (на дашборде «в обработке»).

## 3. Сценарий сдачи end-to-end

1. Клиент отправляет `POST /submissions` (multipart: `student`, `assignment`, `file`) в Gateway.
2. Gateway проверяет поля (`student` непустой; `assignment` из букв, цифр, `.`, `-`, `_`; оба до 100 символов) и размер файла (до 20 МиБ), затем регистрирует сдачу со статусом `received`.
3. Gateway вызывает Store: `POST /internal/artifacts`. Store пишет файл `files/<artifact_id>` в свой том, считает sha256, отвечает `201 {artifact_id, filename, content_type, size, sha256, created_at}`. Gateway сверяет ответ со схемой, ставит `artifact_id`, статус `stored`.
4. Gateway вызывает Analysis: `POST /internal/reports` с `{submission_id, artifact_id, filename, student, assignment}`. Analysis забирает файл у Store (`GET /internal/artifacts/{id}/content`), проверяет, сохраняет отчёт, отвечает `201` с полным отчётом.
5. Gateway сверяет отчёт со схемой, ставит `report_id` и статус `success` или `failed`. Клиент получает один ответ `201`: сдача, метаданные файла, отчёт и ссылки `links.self`, `links.artifact`, `links.artifact_content`, `links.report`, `links.report_card`. Таймауты вызовов: подключение 3 с; чтение 30 с для Store и 60 с для Analysis (у Analysis к Store 3 с и 20 с).

Остальные методы Gateway: `GET /submissions` (фильтры `assignment`, `student`, `status`; пагинация `limit` до 200 и `offset`), `GET /submissions/{id}`, `GET /assignments/{assignment_id}/dashboard`, `GET /reports/{report_id}`, `GET /reports/{report_id}/card` (HTML, тексты экранированы, CSP без скриптов), `GET /artifacts/{artifact_id}` (метаданные), `GET /artifacts/{artifact_id}/content` (скачивание, `Content-Disposition: attachment`), `GET /dashboard`, `GET /health`, `GET /docs`. Полное описание в Swagger.

## 4. Отказы, таймауты и судьба данных

Формат ошибки один для всех случаев: `{"error": {"code": "STORE_UNAVAILABLE", "message": "Сервис хранения файлов недоступен", "details": {"submission_id": "..."}}}`, `details` может быть `null`. Все ответы 503 содержат заголовок `Retry-After: 5`.

| Что случилось | Ответ клиенту | Статус сдачи | Что известно точно |
|---|---|---|---|
| Store остановлен (соединение отклонено) | `503 STORE_UNAVAILABLE`, `details.submission_id` | `store_failed` | Файла в Store нет, ссылки на файл в Gateway нет |
| Store не ответил за 30 с | `503 STORE_TIMEOUT`, `details.submission_id` | `store_failed` | Ссылки на файл в Gateway нет; записан ли файл в Store, неизвестно |
| Store ответил 5xx или не JSON | `503` с кодом Store либо `502 UPSTREAM_BAD_RESPONSE` | `store_failed` | Файл не подтверждён, ссылки на него нет |
| Analysis остановлен | `503 ANALYSIS_UNAVAILABLE`, `details.artifact_id` | `analysis_failed` | Файл сохранён и скачивается, отчёта нет |
| Analysis не ответил за 60 с | `503 ANALYSIS_TIMEOUT`, `details.artifact_id` | `analysis_failed` | Файл сохранён; ссылки на отчёт в Gateway нет, сохранился ли отчёт в Analysis, неизвестно |
| Analysis не получил файл у Store | `503 ARTIFACT_FETCH_FAILED` | `analysis_failed` | Файл в Store есть, отчёта нет |
| Analysis ответил не JSON или не по схеме | `502 UPSTREAM_BAD_RESPONSE` | `analysis_failed` | Файл в Store есть |
| Файл больше 20 МиБ | `413 FILE_TOO_LARGE`, сервисы не вызываются | сдача не регистрируется | Ничего не создано |
| Пустой `student`, недопустимый `assignment`, нет файла | `422 VALIDATION_ERROR` | ничего не создаётся | `details.errors` заполнен только у ошибок формы FastAPI (нет поля, поле длиннее 100 символов); у пустого `student` и неверного `assignment` только `message` |

Отсутствие ссылки у Gateway и отсутствие данных у сервиса это разные вещи. При таймауте Gateway не получает идентификатор: `artifact_id` или `report_id` остаются пустыми, соответствующих `links.*` нет, но результат на другом сервисе неизвестен, файл или отчёт могут быть записаны уже после того, как Gateway перестал ждать. Отсутствие данных подтверждает только сам сервис: `GET /artifacts/{id}` отвечает `404 ARTIFACT_NOT_FOUND` (Store), `GET /reports/{id}` отвечает `404 REPORT_NOT_FOUND` (Analysis). Если Analysis остановлен, `GET /reports/{id}` и `/reports/{id}/card` отвечают `503 ANALYSIS_UNAVAILABLE`, а реестр, сводка и дашборд работают, потому что читают базу Gateway. `GET /health` всегда отвечает 200 от самого Gateway и показывает `dependencies.store` и `dependencies.analysis`: `up` или `down (КОД)`.

## 5. Проверка на собираемость и почему такой

Принципы: ничего не исполняется; архив не распаковывается на диск (читается в памяти через `zipfile`/`tarfile`, `extract`/`extractall` не вызываются, это проверяет тест); вердикт объясним, у каждой проверки статус, признак обязательности и текст. Шаги: открыть артефакт (для архива собрать список виртуальных файлов, отбросив `__MACOSX`, `.git`, `venv`, `node_modules`, `__pycache__`, `build`, `dist`, `target`); определить язык (дескриптор сборки даёт 10 баллов, каждый исходный файл 1, берётся максимум; ничего не найдено: «язык не распознан», в отчёте перечислены расширения внутри); выполнить проверки; собрать сводку. Сборка успешна тогда и только тогда, когда ни одна обязательная проверка не провалена.

Проверки: `file_not_empty` (размер больше 0); `archive_valid` и `safe_paths` (только для архива: открывается, не зашифрован, не пуст, в пределах лимитов; нет `..`, абсолютных путей и путей Windows, включая каталоги и симлинки); `source_code` (есть файл с расширением языка); `build_descriptor` (дескриптор есть и синтаксически корректен); `entry_point` (есть точка входа). Все обязательные, кроме дескриптора для Python.

| Язык | Дескриптор сборки | Точка входа |
|---|---|---|
| Python | `pyproject.toml` (секции `[project]`, `[tool.*]`, `[build-system]`), `requirements.txt` (не пуст), `setup.py`, `setup.cfg`, `Pipfile`, `environment.yml` | `main.py`, `app.py`, `__main__.py`, `manage.py`, `cli.py`, `run.py`, `if __name__ == "__main__"` в любом `.py` или `[project.scripts]` |
| Go | `go.mod` с `module` | `package main` и `func main(` в одном файле |
| Rust | `Cargo.toml` с `[package]` | `src/main.rs` или `src/lib.rs` |
| Java / Kotlin | `pom.xml` (`<project`, `<artifactId>`), `build.gradle(.kts)` (`plugins`, `apply`, `dependencies`) | `static void main(` или `fun main(` |
| C / C++ | `CMakeLists.txt` (`project(` и `add_executable(`/`add_library(`), `Makefile` (есть цель), `meson.build` | `int main(` |
| JavaScript / TypeScript | `package.json` (JSON-объект с `name`, `main` или `scripts`) | `main` в `package.json` либо `index.js`, `index.ts`, `main.js`, `main.ts`, `server.js`, `app.js` |

Дескриптор для Python не обязателен: одиночный `main.py` запускается и без `requirements.txt`, его отсутствие даёт `warning`, для остальных языков `failed`. Эвристика отвечает «похоже ли на собираемый проект», а не «собирается ли»: зависимости не разрешаются, типы не проверяются. Лимиты: 5000 записей в архиве, 64 МиБ распакованного объёма, степень сжатия выше 100 у файла больше 1 МиБ считается бомбой, для точки входа читается до 300 исходников по 1 МиБ. Поддерживаются `.zip`, `.tar`, `.tar.gz`, `.tgz`, `.tar.bz2`, `.tbz2`, `.tar.xz`; `.rar` и `.7z` отклоняются с просьбой пересобрать архив. Примеры `make_samples.py`: `ok_python.zip` и `ok_cpp.tar.gz` (зелёные), `main.py` (зелёный, дескриптор даёт `warning`), `readme_only.zip` (нет исходников, дескриптора и точки входа), `go_no_mod.zip` (нет `go.mod`), `broken.zip` (ZIP повреждён), последние три красные.

## 6. Проверка через curl

```bash
BASE=http://localhost:18083; S=examples/samples
# Зелёная сдача: 201, status success, полный отчёт. Красная: тоже 201, но status failed
curl -s -X POST $BASE/submissions -F 'student=Иванов Иван' -F 'assignment=hw-1' -F "file=@$S/ok_python.zip"
curl -s -X POST $BASE/submissions -F 'student=Петров Пётр' -F 'assignment=hw-1' -F "file=@$S/readme_only.zip"
curl -s $BASE/assignments/hw-1/summary            # сводка по заданию
curl -s $BASE/reports/<report_id>/card            # HTML-карточка, report_id из ответа первой сдачи
# Отказ Store: 503 STORE_UNAVAILABLE, сдача store_failed, ссылки на файл нет
docker compose stop file-store
curl -s -X POST $BASE/submissions -F 'student=Сидоров Сидор' -F 'assignment=hw-1' -F "file=@$S/ok_python.zip"
curl -s $BASE/health                              # "store": "down (STORE_UNAVAILABLE)"
curl -s $BASE/assignments/hw-1/reports            # сдача со статусом store_failed
docker compose start file-store && sleep 5        # дать Store подняться, пока health не покажет "up"
# Отказ Analysis: 503 ANALYSIS_UNAVAILABLE, сдача analysis_failed, файл скачивается
docker compose stop file-analysis
curl -s -X POST $BASE/submissions -F 'student=Сидоров Сидор' -F 'assignment=hw-1' -F "file=@$S/ok_python.zip"
curl -s -o /dev/null -w "%{http_code}\n" $BASE/artifacts/<artifact_id>/content   # 200, artifact_id из details ошибки
docker compose start file-analysis
# Валидация: 422 VALIDATION_ERROR. Чужой отчёт: 404 REPORT_NOT_FOUND
curl -s -X POST $BASE/submissions -F 'student=  ' -F 'assignment=hw-1' -F "file=@$S/main.py"
curl -s -X POST $BASE/submissions -F 'student=Иванов Иван' -F 'assignment=hw/1' -F "file=@$S/main.py"
curl -s $BASE/reports/unknown
```

## 7. Сценарий в браузере

1. Отправить три сдачи с `assignment=hw-1`: `ok_python.zip`, `readme_only.zip`, `go_no_mod.zip` (curl из раздела 6 или Postman «02 Submit submission (green)» и «03 Submit submission (red: readme only)»). Все вернут `201`: система принимает любую сдачу, вердикт отдельный.
2. Открыть `http://localhost:18083/assignments/hw-1/dashboard`: вверху сводка (сдач, собралось, не собралось, в обработке, ошибки сервисов, процент успешных среди проверенных), ниже таблица: студент, задание, файл, время UTC, статус, ссылки.
3. Статусы: «собралось» (зелёный), «не собралось» (красный), «файл не сохранён» и «анализ не выполнен» (жёлтый, рядом текст ошибки), «принята, файл ещё не сохранён» и «файл сохранён, анализ не завершён» (серый, в обработке).
4. Нажать «карточка» у красной сдачи: вердикт, язык, размер, проверки с пометками OK / FAIL / WARN / SKIP и пояснения; у `readme_only.zip` в проверке `source_code` написано, что исходный код не найден, а внутри только `README.md`. У сдачи с сохранённым файлом есть ссылка «файл» на скачивание.
5. `GET /assignments/hw-1/summary` даёт ту же сводку в JSON, `GET /assignments/hw-1/reports` перечисляет все сдачи задания без обрезки. Общий дашборд `http://localhost:18083/dashboard` показывает таблицу по всем заданиям с переходом на задание; сдачи из сценариев отказа видны там же с жёлтым статусом и текстом ошибки.

## 8. Тесты

```bash
python -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```

Тесты не требуют Docker: три приложения поднимаются в одном процессе и общаются по HTTP через ASGI-транспорт. Файлы: `test_heuristics.py` (зелёные и красные сдачи по всем языкам, опасные пути, архивная бомба, битые дескрипторы), `test_store.py` и `test_store_response.py` (сохранение, выдача, лимит, формат 422), `test_analysis.py` (отчёт, загрузка файла у Store, отказы Store), `test_gateway.py` (ответ `201` со ссылками, реестр, сводка, HTML, `/health`, Swagger), `test_gateway_failures.py` (недоступность, таймауты, 5xx, не-JSON, лимит, валидация), `test_e2e.py` (полная цепочка и отказы), `test_regressions.py` (больше 200 сдач, `package.json` не объект, опасные имена членов архива, отсутствие распаковки на диск), `test_swagger.py` (`/docs` без внешних адресов). Число тестов здесь не фиксируется, его показывает вывод pytest; 37 HTTP-проверок в реальных Docker-контейнерах выполнено агентами при подготовке, все прошли.

## 9. Запуск без Docker

```bash
python -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/uvicorn file_store.main:app --port 8001        # терминал 1
.venv/bin/uvicorn file_analysis.main:app --port 8002     # терминал 2
.venv/bin/uvicorn gateway.main:app --port 8003           # терминал 3, Gateway на http://localhost:8003
```

Данные лягут в `data/` рядом с кодом. Переменные окружения (в compose уже заданы, это справочник): Gateway `GATEWAY_STORE_URL` и `GATEWAY_ANALYSIS_URL` (`http://localhost:8001`, `http://localhost:8002`), `GATEWAY_CONNECT_TIMEOUT`, `GATEWAY_STORE_TIMEOUT`, `GATEWAY_ANALYSIS_TIMEOUT`, `GATEWAY_HEALTH_TIMEOUT` (3, 30, 60, 2 с), `GATEWAY_MAX_UPLOAD_BYTES` (20971520), `GATEWAY_DB_PATH` (`data/gateway/gateway.db`); Store `STORE_DB_PATH`, `STORE_FILES_DIR`, `STORE_MAX_UPLOAD_BYTES` (`data/store/store.db`, `data/store/files`, 20971520); Analysis `ANALYSIS_STORE_URL`, `ANALYSIS_CONNECT_TIMEOUT`, `ANALYSIS_READ_TIMEOUT`, `ANALYSIS_MAX_DOWNLOAD_BYTES`, `ANALYSIS_DB_PATH` (`http://localhost:8001`, 3, 20, 67108864, `data/analysis/reports.db`). Межсервисные клиенты создаются с `trust_env=False`: прокси хоста во внутренние вызовы не подставляются.

## 10. Участие ИИ

При работе над заданием я задавал ИИ вопросы по реализации и консультировался с ним. Проверку готового решения выполнял совместно с ИИ.

## 11. Ограничения и пример расширения

- Нет авторизации: роли студент и преподаватель разделены только сценариями (разрешено заданием).
- Нет политики повторных сдач (каждая отправка новая запись) и нет retry с очередью: сценарий обязан быть синхронным. Возможное развитие: колонка `attempt` и retry с идемпотентным ключом.
- Вложенные архивы не раскрываются, `.rar` и `.7z` не поддерживаются. Файлы лежат в томе, замена на S3-совместимое хранилище затрагивает только `file_store/storage.py`.

Пример расширения на защите (новая проверка «есть тесты»): добавить в `file_analysis/checks.py` функцию, которая принимает `AnalysisContext` и возвращает `(status, detail)`, затем одну строку в кортеж `CHECKS` в `file_analysis/heuristics.py`. Обязательность задаётся в `is_required` (`checks.py`); вердикт и сводка пересчитываются сами, отчёт попадает в JSON и на карточку без правок Gateway. Настоящая сборка в песочнице добавляется так же, отдельной проверкой и статусом `building`.
