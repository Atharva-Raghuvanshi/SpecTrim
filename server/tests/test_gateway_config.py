from pathlib import Path

import pytest
from app.gateway.config import ConfigError, GatewayConfig, StageModelCfg, load_models_config

REPO = Path(__file__).resolve().parents[2]
REAL_CONFIG = REPO / "config" / "models.yaml"

EXPECTED_STAGES = {
    "analyzer",
    "classifier",
    "question_gate",
    "spec_writer",
    "decomposer",
    "contract",
    "revision",
}

SPEECH_STAGES = {
    "lint",
    "speech_spec",
    "test_cases",
    "diagrams",
}


def test_real_models_yaml_loads_with_all_stages_pinned() -> None:
    cfg = load_models_config(REAL_CONFIG, active="single_model")
    assert EXPECTED_STAGES <= set(cfg.stages)
    for stage_cfg in cfg.stages.values():
        assert stage_cfg.model.startswith("groq/")


def test_real_models_yaml_gemini_profile() -> None:
    cfg = load_models_config(REAL_CONFIG, active="gemini")
    assert EXPECTED_STAGES <= set(cfg.stages)
    assert SPEECH_STAGES <= set(cfg.stages)
    for stage_cfg in cfg.stages.values():
        assert stage_cfg.model.startswith("gemini/")
    assert cfg.default.model == "gemini/gemini-3.8-flash"
    assert cfg.default.fallback_model == "gemini/gemini-3.5-flash-lite"
    assert cfg.for_stage("classifier").model == "gemini/gemini-3.5-flash-lite"
    assert cfg.for_stage("question_gate").model == "gemini/gemini-3.5-flash-lite"
    assert cfg.for_stage("analyzer").model == "gemini/gemini-3.8-flash"
    assert cfg.for_stage("spec_writer").model == "gemini/gemini-3.8-flash"
    assert cfg.for_stage("decomposer").model == "gemini/gemini-3.8-flash"
    assert cfg.for_stage("contract").model == "gemini/gemini-3.8-flash"
    assert cfg.for_stage("revision").model == "gemini/gemini-3.8-flash"
    assert cfg.for_stage("lint").model == "gemini/gemini-3.5-flash-lite"
    assert cfg.for_stage("speech_spec").model == "gemini/gemini-3.8-flash"
    assert cfg.for_stage("test_cases").model == "gemini/gemini-3.8-flash"
    assert cfg.for_stage("diagrams").model == "gemini/gemini-3.8-flash"


def test_real_models_yaml_gemini_free_profile() -> None:
    cfg = load_models_config(REAL_CONFIG, active="gemini_free")
    assert EXPECTED_STAGES <= set(cfg.stages)
    assert SPEECH_STAGES <= set(cfg.stages)
    assert cfg.default.model == "gemini/gemini-3.5-flash-lite"
    assert cfg.default.temperature is None
    assert cfg.default.reasoning_effort == "low"
    assert cfg.default.fallback_model is None
    for stage in EXPECTED_STAGES | SPEECH_STAGES:
        sc = cfg.for_stage(stage)
        assert sc.model == "gemini/gemini-3.5-flash-lite"
        assert sc.temperature is None
        assert sc.reasoning_effort == "low"


def test_gemini_38_rejects_minimal_reasoning_effort() -> None:
    with pytest.raises(ValueError, match="minimal"):
        StageModelCfg(model="gemini/gemini-3.8-flash", reasoning_effort="minimal")


def test_non_gemini_omitted_temperature_defaults_to_0_2() -> None:
    sc = StageModelCfg(model="groq/openai/gpt-oss-20b")
    assert sc.temperature == 0.2
    sc_g3 = StageModelCfg(model="gemini/gemini-3.5-flash-lite")
    assert sc_g3.temperature is None


def test_orchestrator_config_version_tracks_gemini_free(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.pipeline.orchestrator import PipelineContext, active_config_version

    monkeypatch.setenv("MODELS_CONFIG", str(REAL_CONFIG))
    monkeypatch.setenv("ACTIVE_CONFIG", "gemini_free")
    ctx = PipelineContext(pool=None, gateway=None)  # type: ignore[arg-type]
    assert active_config_version() == "gemini_free"
    assert ctx.config_version() == "gemini_free"


def test_orchestrator_config_version_tracks_active_profile(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.pipeline.hashing import input_hash
    from app.pipeline.orchestrator import PipelineContext, _ih, active_config_version
    from app.pipeline.prompts import render

    monkeypatch.delenv("ACTIVE_CONFIG", raising=False)
    monkeypatch.setenv("MODELS_CONFIG", str(REAL_CONFIG))
    ctx = PipelineContext(pool=None, gateway=None)  # type: ignore[arg-type]

    assert active_config_version() == "single_model"
    assert ctx.config_version() == "single_model"
    prompt_v, _ = render("classifier")
    assert _ih(ctx, "classifier", {}, None) == input_hash(
        "classifier", prompt_v, "groq/openai/gpt-oss-20b", "single_model", {}, None
    )

    monkeypatch.setenv("ACTIVE_CONFIG", "gemini")
    assert active_config_version() == "gemini"
    assert ctx.config_version() == "gemini"
    assert _ih(ctx, "classifier", {}, None) == input_hash(
        "classifier", prompt_v, "gemini/gemini-3.5-flash-lite", "gemini", {}, None
    )
    assert _ih(ctx, "classifier", {}, None) != input_hash(
        "classifier", prompt_v, "gemini/gemini-3.5-flash-lite", "single_model", {}, None
    )


def test_for_stage_known_and_unknown() -> None:
    cfg = GatewayConfig(
        default=StageModelCfg(model="groq/default"),
        stages={"classifier": StageModelCfg(model="groq/small", temperature=0.0, max_tokens=16)},
    )
    assert cfg.for_stage("classifier").model == "groq/small"
    assert cfg.for_stage("classifier").temperature == 0.0
    assert cfg.for_stage("nope").model == "groq/default"


def test_unknown_active_config_raises(tmp_path: Path) -> None:
    path = tmp_path / "models.yaml"
    path.write_text(
        "active: single_model\n"
        "configs:\n"
        "  single_model:\n"
        "    default: {model: groq/x}\n"
        "    stages: {}\n",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="nope"):
        load_models_config(path, active="nope")


def test_missing_file_raises() -> None:
    with pytest.raises(ConfigError, match="not found"):
        load_models_config(tmp_path_abs() / "absent.yaml")


def tmp_path_abs() -> Path:
    return Path(__file__).resolve().parent


def test_active_from_env_wins(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "models.yaml"
    path.write_text(
        "active: single_model\n"
        "configs:\n"
        "  single_model:\n"
        "    default: {model: groq/one}\n"
        "    stages: {}\n"
        "  dual_model:\n"
        "    default: {model: groq/two}\n"
        "    stages: {}\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("ACTIVE_CONFIG", "dual_model")
    cfg = load_models_config(path)
    assert cfg.default.model == "groq/two"
