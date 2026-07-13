"""ion_act/dotenv.py -- the minimal KEY=VALUE file loader for LLM config
(docs/04-llm-plugin.md Sec. 9's dependency-free alternative to python-dotenv).
"""

from ion_act.dotenv import load_env_file


def test_loads_key_value_pairs_into_environ(tmp_path, monkeypatch):
    monkeypatch.delenv("ION_ACT_LLM_BASE_URL", raising=False)
    monkeypatch.delenv("ION_ACT_LLM_MODEL", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text(
        "ION_ACT_LLM_BASE_URL=http://localhost:1234/v1\nION_ACT_LLM_MODEL=some-model\n",
        encoding="utf-8",
    )

    load_env_file(env_file)

    assert __import__("os").environ["ION_ACT_LLM_BASE_URL"] == "http://localhost:1234/v1"
    assert __import__("os").environ["ION_ACT_LLM_MODEL"] == "some-model"


def test_a_real_environment_variable_always_wins_over_the_file(tmp_path, monkeypatch):
    monkeypatch.setenv("ION_ACT_LLM_MODEL", "already-set-in-real-env")
    env_file = tmp_path / ".env"
    env_file.write_text("ION_ACT_LLM_MODEL=from-file\n", encoding="utf-8")

    load_env_file(env_file)

    import os

    assert os.environ["ION_ACT_LLM_MODEL"] == "already-set-in-real-env"


def test_ignores_blank_lines_and_comments(tmp_path, monkeypatch):
    monkeypatch.delenv("ION_ACT_LLM_TIMEOUT", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text(
        "\n# a comment\n   \n# ION_ACT_LLM_TIMEOUT=should_not_be_set\nION_ACT_LLM_TIMEOUT=45.0\n",
        encoding="utf-8",
    )

    load_env_file(env_file)

    import os

    assert os.environ["ION_ACT_LLM_TIMEOUT"] == "45.0"


def test_missing_file_is_a_silent_no_op(tmp_path):
    load_env_file(tmp_path / "does_not_exist.env")  # must not raise
