from sdlc import core


def _run(monkeypatch, env):
    seen = {}

    class R:
        stdout = '{"result": "ok"}'

    monkeypatch.setattr(core.subprocess, "run", lambda cmd, **k: seen.setdefault("cmd", cmd) and R())
    monkeypatch.setattr(core, "record", lambda *a: None)
    monkeypatch.setitem(core.AGENTS, "zz", dict(role="r", tools="Read"))
    core.sessions.pop("zz", None)
    for k in ("SDLC_MODEL", "SDLC_MODEL_ZZ"):
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    core.ask("zz", "hi")
    return seen["cmd"]


def test_no_model_flag_by_default(monkeypatch):
    assert "--model" not in _run(monkeypatch, {})


def test_global_and_agent_model(monkeypatch):
    c = _run(monkeypatch, {"SDLC_MODEL": "sonnet"})
    assert c[c.index("--model") + 1] == "sonnet"
    c = _run(monkeypatch, {"SDLC_MODEL": "sonnet", "SDLC_MODEL_ZZ": "haiku"})
    assert c[c.index("--model") + 1] == "haiku"
