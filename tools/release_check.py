"""Проверка релиза на локальном порту стенда после развёртывания."""

import argparse
import getpass
import json
import os
import sys
from contextlib import closing
from http.client import HTTPConnection, HTTPException
from http.cookies import CookieError, SimpleCookie


class CheckFailed(RuntimeError):
    """Релиз не прошёл одну из проверок."""


def request_json(connection, method, path, *, data=None, cookie=None):
    headers = {"Accept": "application/json"}
    body = None
    if data is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(data)
    if cookie is not None:
        headers["Cookie"] = cookie
    connection.request(method, path, body=body, headers=headers)
    response = connection.getresponse()
    content = response.read()
    if response.status != 200:
        raise CheckFailed(f"{method} {path}: HTTP {response.status}")
    return json.loads(content), response.getheader("Set-Cookie", "")


def check_release(port, commit, username, password, material):
    with closing(HTTPConnection("127.0.0.1", port, timeout=5)) as connection:
        health, _ = request_json(connection, "GET", "/health")
        if not isinstance(health, dict) or health.get("status") != "ok" or health.get("db") != "ok":
            raise CheckFailed("/health: приложение или БД не готовы")

        version, _ = request_json(connection, "GET", "/version")
        if (
            not isinstance(version, dict)
            or not version.get("version")
            or version.get("version") != health.get("version")
            or version.get("commit") != commit
        ):
            raise CheckFailed("/version: запущена другая версия или другой коммит")
        print(f"Версия {version['version']}, коммит {commit}")

        _, session_header = request_json(
            connection, "POST", "/api/auth/login", data={"username": username, "password": password}
        )
        cookies = SimpleCookie(session_header)
        if "session" not in cookies:
            raise CheckFailed("Вход не вернул сессию")

        materials, _ = request_json(
            connection,
            "GET",
            "/api/materials?needs_order=true",
            cookie=f"session={cookies['session'].coded_value}",
        )
        if not isinstance(materials, list) or not any(
            isinstance(row, dict) and row.get("name") == material and row.get("needs_order") is True
            for row in materials
        ):
            raise CheckFailed(f"В списке к заказу нет контрольного материала «{material}»")
    print(f"Проверка релиза пройдена: кладовщик видит «{material}» в списке к заказу")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--commit", required=True, help="полный SHA развёрнутого коммита")
    parser.add_argument("--port", type=int, default=8080, help="локальный порт приложения")
    parser.add_argument("--username", default="lr6-smoke")
    parser.add_argument("--material", default="LR6 smoke material")
    args = parser.parse_args()
    password = os.environ.get("SMOKE_PASSWORD")
    if password is None and sys.stdin.isatty():
        password = getpass.getpass(f"Пароль {args.username}: ")
    if not password:
        parser.error("задайте SMOKE_PASSWORD или запустите проверку в терминале")
    try:
        check_release(args.port, args.commit, args.username, password, args.material)
    except (CheckFailed, OSError, HTTPException, ValueError, CookieError) as error:
        print(f"Проверка релиза не пройдена: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
