# Ansible для учебного окружения «Склад»

`inventories/stage` описывает стенд `sklad-lr7`. Управляющий узел — Debian на ВМ `sklad-stage` из ЛР6. VirtualBox даёт этой ВМ доступ к петлевому адресу Windows через `10.0.2.2`. Проброс порта 2227 переводит соединение на порт 22 стенда ЛР7.

`inventories/dev` описывает отдельное окружение разработки. Адрес рассчитан на отдельный проброс SSH с порта 2228. Пока этот стенд не создан, для dev проверяется только чтение inventory.

- `group_vars/all.yml` — общие параметры.
- `inventories/<окружение>/group_vars/all.yml` — параметры окружения.
- `inventories/<окружение>/host_vars/` — адреса и порты узлов.

Проверки на управляющей машине из каталога `infra/ansible`:

```bash
ansible-inventory --playbook-dir . -i inventories/stage/hosts.yml --graph
ansible-inventory --playbook-dir . -i inventories/dev/hosts.yml --graph
ansible sklad-lr7 --playbook-dir . -i inventories/stage/hosts.yml --ask-pass -m ansible.builtin.ping
```

Пароль SSH вводится по запросу Ansible. Секреты приложения передаются отдельно от inventory при применении ролей.
