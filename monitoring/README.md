# Наблюдаемость Склада

Стек запускается на Debian-стенде sklad-lr7 после успешной поставки образа с адресом `/metrics`. Prometheus читает метрики app через существующую сеть sklad-lr7_frontend. Node Exporter собирает CPU, память и диски хоста через монтирование файловой системы для чтения. Grafana получает настройки источника данных и панели при запуске.

Каталог `monitoring` копируется на стенд. Пароль администратора Grafana генерируется на стенде и передаётся Compose из локального `.env` с правами 0600. Prometheus и Grafana слушают петлевой интерфейс ВМ. Для доступа с учебного ноутбука используются SSH-туннели на локальные порты 19090 и 13000.

Запуск из каталога `monitoring` на ВМ:

```bash
sudo docker compose config --quiet
sudo docker compose pull
sudo docker compose run --rm --no-deps --entrypoint /bin/promtool prometheus check config /etc/prometheus/prometheus.yml
sudo docker compose run --rm --no-deps --entrypoint /bin/promtool -w /etc/prometheus prometheus test rules rules-test.yml
sudo docker compose up -d
```

## Диагностика и восстановление

1. Открыть Prometheus → Targets и проверить `sklad` и `node`. При доступной цели `up=1`. При неуспешной проверке готовности приложения `sklad_app_ready=0`.
2. Открыть Prometheus → Alerts. Правило `SkladUnavailable` переходит в Firing после 30 секунд отсутствия готовности или ответа от цели. Сопоставить время события с панелью Grafana.
3. На ВМ вызвать `curl -i http://127.0.0.1:8080/health` и проверить состояние контейнеров через `sudo docker ps -a`. При HTTP 503 с `db=unavailable` проверить журнал контейнера приложения и PostgreSQL. В JSON-журнале приложения искать `db_unavailable` и `request_id`. При недоступном порте проверить `ss -lnt`.
4. Если база была остановлена, выполнить `sudo docker start sklad-lr7-db-1` и дождаться `db=ok` на `/health`. Проверить восстановление `sklad_app_ready=1` и состояния Inactive у правила. При изменении версии также сверить SHA по `/version`.

Общее правило `SkladUnavailable` срабатывает после 30 секунд. Правило `SkladDatabaseReadFailed` указывает на проблему чтения данных через 10 секунд, пока сам сбор метрик доступен. Тесты правил проверяют более раннее срабатывание, подавление этого предупреждения при потере цели и сброс обоих состояний после восстановления БД.

Prometheus и Grafana хранят данные в именованных томах. На панели «Позиций к заказу» ноль означает, что все текущие остатки находятся на минимуме или выше него.
