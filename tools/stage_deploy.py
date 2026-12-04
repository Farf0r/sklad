#!/usr/bin/python3 -I
"""Доставка прошедшего CI образа на sklad-stage с проверкой и возвратом."""

import argparse
import json
import os
import re
import subprocess  # nosec B404 — запускаем фиксированные команды проверки релиза
import sys
from contextlib import closing
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from pathlib import Path

ROOT = Path("/opt/sklad-cd")
STATE = ROOT / "state" / "release.json"
IMAGE = "ghcr.io/farf0r/sklad"
SOURCE = "https://github.com/Farf0r/sklad"
RUNS = (
    "/repos/Farf0r/sklad/actions/workflows/ci.yml/runs"
    "?branch=develop&event=push&status=success&per_page=1"
)
PORT = 8080
MATERIAL = "LR6 smoke material"
ENV = {"PATH": "/usr/bin:/bin", "HOME": "/root", "LANG": "C.UTF-8"}


class DeployError(RuntimeError):
    """Выпуск не удаётся принять."""


def command(args, *, env=None, capture=False, timeout=180):
    try:
        result = subprocess.run(  # nosec B603 — абсолютные пути, аргументы без оболочки
            args,
            cwd=ROOT,
            env={**ENV, **(env or {})},
            check=True,
            text=True,
            stdout=subprocess.PIPE if capture else None,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise DeployError(f"{Path(args[0]).name} {args[1]}: {error}") from None
    return (result.stdout or "").strip()


def docker(*args, **kwargs):
    return command(["/usr/bin/docker", *args], **kwargs)


def compose(release, *args):
    return docker(
        "compose",
        "-p",
        "sklad-stage",
        "--env-file",
        str(ROOT / ".env"),
        "-f",
        str(ROOT / "compose.yaml"),
        "-f",
        str(ROOT / "compose.cd.yaml"),
        *args,
        env={"SKLAD_STAGE_IMAGE": release["image"], "SKLAD_PORT": str(PORT)},
    )


def image_release(ref, *, expected=None, tag=None):
    labels = (
        json.loads(
            docker("image", "inspect", "--format", "{{json .Config.Labels}}", ref, capture=True)
        )
        or {}
    )
    commit = labels.get("org.opencontainers.image.revision")
    if (
        labels.get("org.opencontainers.image.source") != SOURCE
        or not isinstance(commit, str)
        or not re.fullmatch(r"[a-f0-9]{40}", commit)
        or (expected is not None and commit != expected)
        or (tag is not None and tag.startswith("sha-") and tag != f"sha-{commit[:7]}")
    ):
        raise DeployError("Метки OCI не подтверждают репозиторий и коммит образа")
    digests = (
        json.loads(
            docker("image", "inspect", "--format", "{{json .RepoDigests}}", ref, capture=True)
        )
        or []
    )
    digest = next(
        (
            item
            for item in digests
            if re.fullmatch(re.escape(IMAGE) + r"@sha256:[a-f0-9]{64}", item)
        ),
        None,
    )
    if not digest:
        raise DeployError("У образа нет digest из GHCR этого проекта")
    return {"image": digest, "commit": commit, "tag": tag or f"sha-{commit[:7]}"}


def latest_run():
    headers = {
        "User-Agent": "sklad-stage-cd",
        "Accept": "application/vnd.github+json",
    }
    credential_path = ROOT / "github-actions-token"
    if credential_path.is_file():
        credential = credential_path.read_text(encoding="utf-8").strip()
        if not credential:
            raise DeployError("GitHub Actions API: файл github-actions-token пуст")
        headers["Authorization"] = f"Bearer {credential}"
    with closing(HTTPSConnection("api.github.com", timeout=12)) as connection:
        connection.request("GET", RUNS, headers=headers)
        response = connection.getresponse()
        if response.status != 200:
            if response.status in (403, 429) and response.getheader("X-RateLimit-Remaining") == "0":
                raise DeployError(f"GitHub Actions API: HTTP {response.status}, лимит исчерпан")
            raise DeployError(f"GitHub Actions API: HTTP {response.status}")
        runs = json.loads(response.read()).get("workflow_runs", [])
    if not runs:
        return None
    run = runs[0]
    commit = run.get("head_sha")
    if (
        run.get("event") != "push"
        or run.get("head_branch") != "develop"
        or run.get("conclusion") != "success"
        or (run.get("head_repository") or {}).get("full_name", "").lower() != "farf0r/sklad"
        or not isinstance(run.get("id"), int)
        or not isinstance(commit, str)
        or not re.fullmatch(r"[a-f0-9]{40}", commit)
    ):
        raise DeployError("GitHub не подтвердил успешный push в develop")
    return run["id"], commit


def smoke_password():
    path = ROOT / "smoke-password"
    if not path.is_file() or not (value := path.read_text(encoding="utf-8").rstrip("\n")):
        raise DeployError("Задайте пароль lr6-smoke в /opt/sklad-cd/smoke-password")
    return value


def verify(release, *, material=MATERIAL):
    if release.get("legacy"):
        with closing(HTTPConnection("127.0.0.1", PORT, timeout=6)) as connection:
            connection.request("GET", "/health")
            response = connection.getresponse()
            body = json.loads(response.read())
        if (
            response.status != 200
            or not isinstance(body, dict)
            or body.get("status") != "ok"
            or body.get("db") != "ok"
        ):
            raise DeployError("Исходный образ не прошёл /health")
        print("Исходный образ ЛР5: /health работает", flush=True)
        return
    command(
        [
            sys.executable,
            "-I",
            str(ROOT / "release_check.py"),
            "--commit",
            release["commit"],
            "--port",
            str(PORT),
            "--material",
            material,
        ],
        env={"SMOKE_PASSWORD": smoke_password()},
        timeout=30,
    )


def write_state(state):
    temporary = STATE.with_suffix(".tmp")
    with temporary.open("w", encoding="utf-8") as file:
        json.dump(state, file, ensure_ascii=False, indent=2)
        file.write("\n")
        file.flush()
        os.fsync(file.fileno())
    temporary.replace(STATE)


def state_of_stage():
    if STATE.is_file():
        return json.loads(STATE.read_text(encoding="utf-8"))
    container = docker(
        "ps",
        "-q",
        "--filter",
        "label=com.docker.compose.project=sklad-stage",
        "--filter",
        "label=com.docker.compose.service=app",
        capture=True,
    )
    if len(container.splitlines()) != 1 or not re.fullmatch(r"[a-f0-9]{12,64}", container):
        raise DeployError("Ожидался один работающий контейнер app проекта sklad-stage")
    actual = docker("inspect", "--format", "{{.Image}}", container, capture=True)
    current = image_release(actual)
    if current["tag"] == "sha-491c5f5":
        current["legacy"] = True
    verify(current)
    state = {"current": current, "previous": None, "seen_run": 0, "pending": None}
    write_state(state)
    return state


def start(release, *, material=MATERIAL):
    print(f"Запуск {release['tag']} ({release['commit']})", flush=True)
    compose(release, "up", "-d", "--no-build", "--pull", "never", "--wait", "--wait-timeout", "120")
    verify(release, material=material)


def recover(state):
    print(f"Возврат к {state['current']['tag']}", flush=True)
    start(state["current"])
    state["seen_run"] = max(state["seen_run"], state["pending"]["run"])
    state["pending"] = None
    write_state(state)
    print(f"Откат успешен: работает {state['current']['tag']}", flush=True)


def deploy(state, release, *, run_id=0, material=MATERIAL):
    smoke_password()
    compose(release, "config", "--quiet")
    state["pending"] = {"release": release, "run": run_id}
    write_state(state)
    try:
        start(release, material=material)
    except (DeployError, OSError, HTTPException, ValueError) as error:
        print(f"Релиз не принят: {error}", file=sys.stderr, flush=True)
        recover(state)
        raise DeployError(f"Релиз {release['tag']} отклонён") from None
    if release["image"] != state["current"]["image"]:
        state["previous"] = state["current"]
    state["current"] = release
    state["seen_run"] = max(state["seen_run"], run_id)
    state["pending"] = None
    write_state(state)
    print(f"Релиз принят: {release['tag']}", flush=True)


def main():
    import fcntl

    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for action in ("auto", "status", "rollback"):
        sub.add_parser(action)
    manual = sub.add_parser("deploy")
    manual.add_argument("tag")
    manual.add_argument("--material", default=MATERIAL)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        with (STATE.parent / "release.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            run_action(args, state_of_stage())
    except BlockingIOError:
        print("Уже идёт развёртывание или откат", file=sys.stderr)
        return 1
    except (DeployError, OSError, HTTPException, ValueError) as error:
        print(f"CD: {error}", file=sys.stderr)
        return 1
    return 0


def run_action(args, state):
    if args.action == "status":
        print(json.dumps(state, ensure_ascii=False, indent=2))
        return
    if state["pending"]:
        recover(state)
        raise DeployError("Восстановлен предыдущий релиз после незавершённой операции")
    if args.action == "rollback":
        if not state["previous"]:
            raise DeployError("Предыдущий релиз ещё не записан")
        deploy(state, state["previous"])
        return
    if args.action == "auto":
        run = latest_run()
        if run is None or run[0] <= state["seen_run"]:
            print("Новых успешных запусков CI на develop нет")
            return
        run_id, commit = run
        tag, material = f"sha-{commit[:7]}", MATERIAL
    else:
        run_id, commit = 0, None
        tag, material = args.tag, args.material
        if not re.fullmatch(r"(?:sha-[a-f0-9]{7}|\d+\.\d+\.\d+)", tag):
            raise DeployError("Укажите тег sha-XXXXXXX или номер версии X.Y.Z")
    smoke_password()
    ref = f"{IMAGE}:{tag}"
    print(f"Загрузка {ref}", flush=True)
    docker("pull", ref, timeout=240)
    candidate = image_release(ref, expected=commit, tag=tag)
    deploy(state, candidate, run_id=run_id, material=material)


if __name__ == "__main__":
    sys.exit(main())
