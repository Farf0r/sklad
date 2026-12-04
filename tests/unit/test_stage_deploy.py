from argparse import Namespace

import pytest

from tools import stage_deploy as cd

OLD = {"tag": "sha-1111111", "commit": "1" * 40, "image": f"{cd.IMAGE}@sha256:{'a' * 64}"}
NEW = {"tag": "sha-2222222", "commit": "2" * 40, "image": f"{cd.IMAGE}@sha256:{'b' * 64}"}


@pytest.fixture
def state(monkeypatch, tmp_path):
    monkeypatch.setattr(cd, "STATE", tmp_path / "release.json")
    monkeypatch.setattr(cd, "compose", lambda *_args: None)
    (tmp_path / "smoke-password").write_text("only-a-test-fixture", encoding="utf-8")
    monkeypatch.setattr(cd, "ROOT", tmp_path)
    return {"current": OLD, "previous": None, "seen_run": 10, "pending": None}


def test_accept_after_successful_check(state, monkeypatch):
    def checked(release, *, material):
        assert release == NEW
        assert material == cd.MATERIAL
        assert cd.state_of_stage()["pending"]["release"] == NEW

    monkeypatch.setattr(cd, "start", checked)
    cd.deploy(state, NEW, run_id=11)
    assert cd.state_of_stage() == {
        "current": NEW,
        "previous": OLD,
        "seen_run": 11,
        "pending": None,
    }


@pytest.mark.parametrize("reason", ["smoke failed", "app unhealthy"])
def test_rejected_release_returns_to_last_good_image(state, monkeypatch, reason):
    launched = []

    def start(release, **_kwargs):
        launched.append(release)
        if release == NEW:
            raise cd.DeployError(reason)

    monkeypatch.setattr(cd, "start", start)
    with pytest.raises(cd.DeployError, match="отклонён"):
        cd.deploy(state, NEW, run_id=11)
    assert launched == [NEW, OLD]
    assert cd.state_of_stage() == {
        "current": OLD,
        "previous": None,
        "seen_run": 11,
        "pending": None,
    }


def test_interrupted_deployment_is_recovered_before_polling(state, monkeypatch):
    launched = []
    state["pending"] = {"release": NEW, "run": 11}
    cd.write_state(state)
    monkeypatch.setattr(cd, "start", launched.append)
    with pytest.raises(cd.DeployError, match="незавершённой"):
        cd.run_action(Namespace(action="auto"), cd.state_of_stage())
    assert launched == [OLD]
    assert cd.state_of_stage()["pending"] is None
    assert cd.state_of_stage()["seen_run"] == 11


def test_registry_failure_does_not_change_the_current_release(state, monkeypatch):
    cd.write_state(state)

    def rejected(*args, **_kwargs):
        assert args == ("pull", f"{cd.IMAGE}:{NEW['tag']}")
        raise cd.DeployError("registry unavailable")

    monkeypatch.setattr(cd, "docker", rejected)
    args = Namespace(action="deploy", tag=NEW["tag"], material=cd.MATERIAL)
    with pytest.raises(cd.DeployError, match="registry unavailable"):
        cd.run_action(args, state)
    assert cd.state_of_stage() == state


def test_rollback_switches_to_previous_accepted_release(state, monkeypatch):
    state["previous"] = NEW
    launched = []
    monkeypatch.setattr(cd, "start", lambda release, **_kwargs: launched.append(release))
    cd.run_action(Namespace(action="rollback"), state)
    assert launched == [NEW]
    assert cd.state_of_stage()["current"] == NEW
    assert cd.state_of_stage()["previous"] == OLD


def test_missing_smoke_password_stops_before_changing_release(state):
    cd.write_state(state)
    (cd.ROOT / "smoke-password").unlink()
    with pytest.raises(cd.DeployError, match="пароль lr6-smoke"):
        cd.deploy(state, NEW)
    assert cd.state_of_stage() == state
