"""ion_act/llm_client.py: config parsing from environment variables and
the token-estimate heuristic used for prompt budgeting. `chat()`'s actual
network behavior (missing package, unreachable server) is exercised
manually (docs/04-llm-plugin.md) rather than in the default test run,
since it either requires `openai` installed or a real/simulated network
call; every other LLM test mocks `chat` at the boundary instead.
"""

from ion_act.llm_client import LLMConfig, estimate_tokens


def test_from_env_returns_none_without_required_vars(monkeypatch):
    monkeypatch.delenv("ION_ACT_LLM_BASE_URL", raising=False)
    monkeypatch.delenv("ION_ACT_LLM_MODEL", raising=False)

    assert LLMConfig.from_env() is None


def test_from_env_requires_both_base_url_and_model(monkeypatch):
    monkeypatch.setenv("ION_ACT_LLM_BASE_URL", "http://localhost:11434/v1")
    monkeypatch.delenv("ION_ACT_LLM_MODEL", raising=False)

    assert LLMConfig.from_env() is None


def test_from_env_builds_a_config_with_defaults(monkeypatch):
    monkeypatch.setenv("ION_ACT_LLM_BASE_URL", "http://localhost:11434/v1")
    monkeypatch.setenv("ION_ACT_LLM_MODEL", "qwen2.5:7b")
    for var in (
        "ION_ACT_LLM_API_KEY",
        "ION_ACT_LLM_CONTEXT_WINDOW",
        "ION_ACT_LLM_MAX_RESPONSE_TOKENS",
        "ION_ACT_LLM_TEMPERATURE",
        "ION_ACT_LLM_TIMEOUT",
        "ION_ACT_LLM_MAX_HISTORY_EVENTS",
        "ION_ACT_LLM_MAX_WORDS",
        "ION_ACT_LLM_MAX_CHARS",
        "ION_ACT_LLM_CONFIDENCE_THRESHOLD",
        "ION_ACT_LLM_ALWAYS_CLASSIFY",
    ):
        monkeypatch.delenv(var, raising=False)

    config = LLMConfig.from_env()

    assert config.base_url == "http://localhost:11434/v1"
    assert config.model == "qwen2.5:7b"
    assert config.api_key == "not-needed"
    # defaults are sized for a small local model, not a hosted frontier one
    assert config.context_window == 4096
    assert config.max_response_tokens == 200
    assert config.max_history_events == 6
    assert config.max_words == 30
    assert config.max_chars == 400
    assert config.confidence_threshold == 0.5
    assert config.always_classify is False


def test_from_env_overrides_every_default(monkeypatch):
    monkeypatch.setenv("ION_ACT_LLM_BASE_URL", "http://localhost:1234/v1")
    monkeypatch.setenv("ION_ACT_LLM_MODEL", "local-model")
    monkeypatch.setenv("ION_ACT_LLM_API_KEY", "sk-test")
    monkeypatch.setenv("ION_ACT_LLM_CONTEXT_WINDOW", "8192")
    monkeypatch.setenv("ION_ACT_LLM_MAX_RESPONSE_TOKENS", "64")
    monkeypatch.setenv("ION_ACT_LLM_TEMPERATURE", "0.2")
    monkeypatch.setenv("ION_ACT_LLM_TIMEOUT", "5.0")
    monkeypatch.setenv("ION_ACT_LLM_MAX_HISTORY_EVENTS", "3")
    monkeypatch.setenv("ION_ACT_LLM_MAX_WORDS", "80")
    monkeypatch.setenv("ION_ACT_LLM_MAX_CHARS", "1000")
    monkeypatch.setenv("ION_ACT_LLM_CONFIDENCE_THRESHOLD", "0.8")
    monkeypatch.setenv("ION_ACT_LLM_ALWAYS_CLASSIFY", "true")

    config = LLMConfig.from_env()

    assert config.api_key == "sk-test"
    assert config.context_window == 8192
    assert config.max_response_tokens == 64
    assert config.temperature == 0.2
    assert config.timeout == 5.0
    assert config.max_history_events == 3
    assert config.max_words == 80
    assert config.max_chars == 1000
    assert config.confidence_threshold == 0.8
    assert config.always_classify is True


def test_a_large_cloud_config_and_a_small_local_config_are_both_representable(monkeypatch):
    """Not a behavior test so much as a documentation-by-example one: the
    same LLMConfig shape covers both ends of docs/04-llm-plugin.md's
    small-local vs large-cloud comparison, with no code changes."""
    small_local = LLMConfig(base_url="http://localhost:11434/v1", model="qwen2.5:7b")
    large_cloud = LLMConfig(
        base_url="https://api.openai.com/v1",
        model="gpt-4o",
        api_key="sk-real-key",
        context_window=128_000,
        max_history_events=50,
        max_words=80,
        max_chars=1000,
        always_classify=True,
    )

    assert large_cloud.context_window > small_local.context_window
    assert large_cloud.always_classify and not small_local.always_classify


def test_always_classify_env_var_accepts_common_truthy_spellings(monkeypatch):
    monkeypatch.setenv("ION_ACT_LLM_BASE_URL", "http://x")
    monkeypatch.setenv("ION_ACT_LLM_MODEL", "m")

    for truthy in ("true", "True", "1", "yes", "on"):
        monkeypatch.setenv("ION_ACT_LLM_ALWAYS_CLASSIFY", truthy)
        assert LLMConfig.from_env().always_classify is True, truthy

    for falsy in ("false", "0", "no", "off", ""):
        monkeypatch.setenv("ION_ACT_LLM_ALWAYS_CLASSIFY", falsy)
        assert LLMConfig.from_env().always_classify is False, falsy


def test_from_env_supports_a_custom_prefix(monkeypatch):
    monkeypatch.setenv("OTHER_BASE_URL", "http://localhost:9999/v1")
    monkeypatch.setenv("OTHER_MODEL", "some-model")

    config = LLMConfig.from_env(prefix="OTHER_")

    assert config.base_url == "http://localhost:9999/v1"
    assert config.model == "some-model"


def test_estimate_tokens_is_a_rough_length_based_heuristic():
    assert estimate_tokens("") == 1  # never zero -- always "costs" something
    assert estimate_tokens("abcd") == 1
    assert estimate_tokens("a" * 400) == 100
    assert estimate_tokens("short") < estimate_tokens("a much, much longer piece of text")
