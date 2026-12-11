"""Проверки стенда по результатам ansible-inventory и docker compose config."""

import json
import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from jinja2 import Environment, StrictUndefined
from yaml import safe_load

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SENSITIVE_VARS = {
    "ansible_password",
    "ansible_ssh_pass",
    "ansible_ssh_password",
    "ansible_become_pass",
    "ansible_become_password",
    "postgres_password",
    "sklad_db_password",
    "secret_key",
}
SHELL_MODULES = {
    "shell",
    "raw",
    "script",
    "ansible.builtin.shell",
    "ansible.builtin.raw",
    "ansible.builtin.script",
}


def command(*args, cwd=ROOT):
    return subprocess.check_output(args, cwd=cwd, encoding="utf-8")


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def check_no_shell(tasks):
    task_lists = ("pre_tasks", "tasks", "post_tasks", "handlers", "block", "rescue", "always")
    for task in tasks:
        require(not SHELL_MODULES.intersection(task), "В ролях допускаются модули без shell.")
        for key in task_lists:
            if key in task:
                check_no_shell(task[key])


def check_sources():
    paths = command("git", "ls-files", "-z", "--", "infra/ansible").split("\0")
    for raw_path in filter(None, paths):
        name = Path(raw_path).name
        require(
            name != ".env" and not name.startswith(".env.") and not name.endswith(".key"),
            f"В Git попал файл для локальных секретов: {raw_path}",
        )
    for category in ("tasks", "handlers"):
        for path in (HERE / "roles").glob(f"*/{category}/**/*.yml"):
            check_no_shell(safe_load(path.read_text(encoding="utf-8")))
    check_no_shell(safe_load((HERE / "site.yml").read_text(encoding="utf-8")))


def inventory(environment):
    data = json.loads(
        command(
            "ansible-inventory",
            "--playbook-dir",
            ".",
            "-i",
            f"inventories/{environment}/hosts.yml",
            "--list",
            cwd=HERE,
        )
    )
    host_vars = data["_meta"]["hostvars"]
    require(host_vars, f"{environment}: inventory не содержит узлов.")
    return host_vars


def compose_plan(values, work):
    source = HERE / "roles/sklad/templates/compose.ansible.yaml.j2"
    template = Environment(undefined=StrictUndefined).from_string(
        source.read_text(encoding="utf-8")
    )
    override = work / "compose.ansible.yaml"
    override.write_text(template.render(**values), encoding="utf-8")
    dummy_env = work / "fixture.env"
    # Эти значения используются только для разбора Compose в CI.
    names = ("POSTGRES_PASSWORD", "SKLAD_DB_PASSWORD", "SECRET_KEY")
    dummy_env.write_text("\n".join(f"{name}={'a' * 24}" for name in names) + "\n", encoding="utf-8")
    return json.loads(
        command(
            "docker",
            "compose",
            "--env-file",
            str(dummy_env),
            "-f",
            "compose.yaml",
            "-f",
            str(override),
            "config",
            "--format",
            "json",
        )
    )


def check_services(services, values):
    for name, service in services.items():
        require(not service.get("privileged"), f"{name}: разрешён привилегированный контейнер.")
        require(not service.get("cap_add"), f"{name}: добавлены capabilities.")
        require(service.get("network_mode") != "host", f"{name}: включена сеть хоста.")
        if name != "app":
            require(not service.get("ports"), f"{name}: обнаружен опубликованный порт.")
    app = services["app"]
    migrate = services["migrate"]
    for name, service in (("app", app), ("migrate", migrate)):
        require(service.get("image") == values["sklad_image"], f"{name}: неверный образ.")
        require(not service.get("build"), f"{name}: обнаружена сборка на целевой машине.")
        require(service.get("read_only"), f"{name}: корневая ФС разрешает запись.")
        require("ALL" in service.get("cap_drop", []), f"{name}: capabilities не сброшены.")
        require("no-new-privileges:true" in service.get("security_opt", []), f"{name}: нет NNP.")
    ports = app.get("ports", [])
    require(len(ports) == 1, "app: ожидается ровно один опубликованный порт.")
    port = ports[0]
    require(
        port["host_ip"] == "127.0.0.1"
        and str(port["published"]) == str(values["sklad_http_port"])
        and port["target"] == 8000,
        "app: порт опубликован вне loopback или расходится с inventory.",
    )


def main():
    check_sources()
    with TemporaryDirectory() as folder:
        for environment in ("stage", "dev"):
            for host, values in inventory(environment).items():
                require(values["sklad_environment"] == environment, f"{host}: неверное окружение.")
                require(
                    not SENSITIVE_VARS.intersection(key.casefold() for key in values),
                    f"{host}: в inventory обнаружена переменная для открытого секрета.",
                )
                require(
                    re.fullmatch(r"ghcr\.io/farf0r/sklad:sha-[0-9a-f]{7}", values["sklad_image"]),
                    f"{host}: нужен тег образа Склада по SHA.",
                )
                config = compose_plan(values, Path(folder))
                check_services(config["services"], values)
                print(f"{environment}/{host}: inventory, образ, права и порты проверены.")


if __name__ == "__main__":
    main()
