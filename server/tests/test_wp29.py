"""WP29 tests: single-round questions, smart defaults, BYOK answers fallback, and ?v=wp29 UI."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

UI_DIR = Path(__file__).resolve().parents[1] / "app" / "ui"


def test_wp29_ui_html_and_js_hooks() -> None:
    index_html = (UI_DIR / "index.html").read_text(encoding="utf-8")
    app_js = (UI_DIR / "app.js").read_text(encoding="utf-8")

    assert "styles.css?v=wp30" in index_html
    assert "app.js?v=wp30" in index_html
    assert 'id="newspec-stepper"' in index_html
    assert "Try a sample idea" in index_html

    for needle in (
        "single_round_questions: true",
        "submitQuickAnswers",
        "skip_remaining",
        "Answer questions",
        "For developers",
        "friendlyPipelineLabel",
        "No specification yet",
    ):
        assert needle in app_js

    res = subprocess.run(["node", "--check", str(UI_DIR / "app.js")], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr


def test_wp29_request_models_validation() -> None:
    from app.main import AnswersIn, CreateSession

    cs = CreateSession(idea="Build a habit tracker.", single_round_questions=True)
    assert cs.single_round_questions is True

    ans = AnswersIn(answers=[], use_defaults=True, skip_remaining=True)
    assert ans.use_defaults is True
    assert ans.skip_remaining is True


@pytest.mark.usefixtures("db_pool")
def test_wp29_ui_serves_v_wp29(fake_gateway, db_pool) -> None:
    from app.main import create_app
    from fastapi.testclient import TestClient

    app = create_app(gateway=fake_gateway)
    with TestClient(app) as client:
        resp = client.get("/ui/")
        assert resp.status_code == 200
        assert "styles.css?v=wp30" in resp.text
        assert "app.js?v=wp30" in resp.text


@pytest.mark.usefixtures("db_pool")
def test_wp29_single_round_questions_no_second_pause(db_pool) -> None:
    from app.gateway.fake import SequenceGateway
    from app.main import create_app
    from app.pipeline.orchestrator import PipelineContext, run_pipeline_job
    from app.speech.readiness import YOU_DECIDE_ANSWER
    from fastapi.testclient import TestClient

    transcript = (
        "I want a habit tracker web app with daily streaks, email reminders, and a weekly summary. "
        "Keep it simple with no login required so anyone can open it."
    )
    lint_json = json.dumps({
        "summary": "Habit tracker with daily streaks and email reminders.",
        "analysis": {
            "constraints": ["no login required"],
            "requirements": ["daily streaks", "email reminders"],
        },
        "self_corrections": [],
        "contradictions": [{
            "id": "c-1", "severity": "high",
            "quote_a": "email reminders", "quote_b": "no login required",
            "why": "Sending email reminders requires knowing the user's email address.",
        }],
        "missing_decisions": [{
            "id": "md-1", "topic": "Storage location",
            "why_it_matters": "Determines whether streaks sync across devices.",
        }],
        "questions": [{
            "id": "q-1", "question": "How should we get the user's email?",
            "relates_to": ["c-1"], "options": ["Optional email input", "Skip reminders"],
        }],
    })
    analyzer_json = json.dumps({
        "goals": ["Track daily habits"],
        "entities": ["habit", "checkin"],
        "features": ["Daily streaks", "Weekly summary"],
        "constraints": ["no login"],
        "ambiguities": [{
            "id": "AMB1", "text": "Store habits locally or in cloud?", "category": "data_ownership",
        }],
    })
    classifier_json = json.dumps({
        "labels": [{
            "id": "AMB1", "class": "blocking", "category": "data_ownership",
            "reason": "Affects persistence schema.", "confidence": 0.9,
        }],
    })
    spec_json = json.dumps({
        "summary": "Habit tracker web app.",
        "user_flows": ["User logs a daily habit check-in."],
        "features": [{"id": "F1", "title": "Daily streaks", "acceptance": ["Increments streak on check-in"]}],
        "non_functional": ["Fast load"],
    })
    contract_json = json.dumps({
        "title": "Habit API",
        "entities": [{"name": "Habit", "fields": [{"name": "id", "type": "string", "required": True}]}],
        "endpoints": [{
            "op_id": "createHabit", "method": "post", "path": "/habits",
            "uses_entities": ["Habit"], "description": "Create a habit",
        }],
    })
    decomp_json = json.dumps({
        "sub_specs": {
            "frontend": {
                "component": "frontend",
                "pages": [{"name": "Home", "endpoints": ["createHabit"]}],
                "endpoints": [],
                "entities": [],
                "contract_version": 1,
            },
            "backend": {
                "component": "backend",
                "pages": [],
                "endpoints": [{
                    "op_id": "createHabit", "method": "post", "path": "/habits",
                    "uses_entities": ["Habit"], "description": "Create a habit",
                }],
                "entities": ["Habit"],
                "contract_version": 1,
            },
            "database": {
                "component": "database",
                "pages": [],
                "endpoints": [],
                "entities": ["Habit"],
                "contract_version": 1,
            },
            "supporting": {
                "component": "supporting",
                "pages": [],
                "endpoints": [],
                "entities": [],
                "contract_version": 1,
            },
        }
    })
    speech_spec_json = json.dumps({
        "answer_conflicts": [],
        "spec_markdown": (
            "# Habit Tracker\n\n## Overview\nHabit tracker.\n\n## Assumptions\n- Smart defaults."
        ),
    })
    test_cases_json = json.dumps({"test_cases": []})
    diagrams_json = json.dumps({
        "flowchart": 'flowchart TD\n  A["Home"] --> B["Check in"]',
        "er_diagram": "erDiagram\n  HABIT {\n    string id PK\n  }",
    })

    gw = SequenceGateway([
        lint_json, analyzer_json, classifier_json, spec_json,
        contract_json, decomp_json, speech_spec_json, test_cases_json, diagrams_json,
    ])
    app = create_app(gateway=gw)
    with TestClient(app) as client:
        r = client.post(
            "/sessions",
            json={"idea": transcript, "input_type": "transcript", "single_round_questions": True},
            headers={"Idempotency-Key": "wp29-single-round-1"},
        )
        assert r.status_code == 201
        sid = r.json()["id"]

        import asyncio

        pctx = PipelineContext(app.state.pool, gw, max_questions=3)
        state1 = asyncio.run(run_pipeline_job(pctx, sid))
        assert state1 == "awaiting_user"

        ans = client.post(
            f"/sessions/{sid}/answers",
            json={"answers": [], "use_defaults": True, "skip_remaining": True},
            headers={"x-provider-api-key": "gsk_wp29_test_key"},
        )
        assert ans.status_code == 200
        assert ans.json()["remaining"] == 0
        assert app.state.ephemeral_keys[sid][0] == "gsk_wp29_test_key"

        # Should NOT pause a second time at question_gate; goes straight to ready
        state2 = asyncio.run(run_pipeline_job(pctx, sid))
        assert state2 == "ready"

        detail = client.get(f"/ui/api/sessions/{sid}")
        assert detail.status_code == 200
        pkg = detail.json()
        assert any("Single-round mode" in a["rationale"] for a in pkg["assumptions"])
        assert "## Overview" in pkg["speech"]["spec_markdown"]
        assert YOU_DECIDE_ANSWER
