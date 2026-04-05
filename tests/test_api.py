from __future__ import annotations

import shutil
from pathlib import Path

from fastapi.testclient import TestClient

from app.api.main import create_app
from config import get_settings
from schemas.common import NodeName, TokenUsage
from schemas.control import FullTextReadinessReport
from services.openai_client import ModelCallRecord


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _configure_model_mode_stubs(client: TestClient, monkeypatch, model_name: str = "deepseek-reasoner") -> None:
    settings = client.app.state.settings
    orchestrator = client.app.state.orchestrator

    settings.commercial_adapter_generation_mode = "model"
    settings.episode_planner_generation_mode = "model"
    settings.script_writer_generation_mode = "model"
    settings.qa_growth_generation_mode = "model"
    settings.commercial_adapter_model_fallback_to_heuristic = False
    settings.episode_planner_model_fallback_to_heuristic = False
    settings.script_writer_model_fallback_to_heuristic = False
    settings.qa_growth_model_fallback_to_heuristic = False

    stub_targets = {
        NodeName.commercial_adapter: "reference_heuristic_strategy",
        NodeName.episode_planner: "reference_heuristic_plan",
        NodeName.script_writer: "reference_heuristic_scripts",
        NodeName.qa_growth: "reference_heuristic_qa",
    }

    for node_name, reference_key in stub_targets.items():
        agent = orchestrator.agents[node_name]

        def fake_structured_response(*, node_name, prompt, input_payload, response_model, _agent=agent, _reference_key=reference_key):
            _agent.openai_client._last_call_record = ModelCallRecord(
                actual_model_called=True,
                actual_model_id=model_name,
                token_usage=TokenUsage(input_tokens=111, output_tokens=222, total_tokens=333),
            )
            return response_model(**input_payload[_reference_key])

        monkeypatch.setattr(agent.openai_client, "structured_response", fake_structured_response)


def test_upload_and_run_pipeline(client, sample_file_path):
    with sample_file_path.open("rb") as handle:
        upload_response = client.post(
            "/novels/upload",
            files={"file": ("sample_novel.txt", handle, "text/plain")},
        )
    assert upload_response.status_code == 200
    novel_id = upload_response.json()["novel_id"]

    run_response = client.post(
        "/runs",
        json={"novel_id": novel_id, "target_length": 100, "generate_scripts": True},
    )
    assert run_response.status_code == 200
    run_payload = run_response.json()
    assert run_payload["run"]["status"] == "completed"
    assert run_payload["run"]["target_length"] == 100
    assert run_payload["run"]["run_quality_level"] == "preview_run"
    assert run_payload["run"]["actual_model_called"] is False
    assert run_payload["run"]["full_text_processing_status"] == "complete"
    assert run_payload["run"]["quality_gate_passed"] is True
    assert any(item["artifact_name"] == "qa_growth.json" for item in run_payload["outputs"])
    assert any(item["artifact_name"] == "resolved_business_rules.json" for item in run_payload["outputs"])
    assert any(item["artifact_name"] == "project_evaluator.json" for item in run_payload["outputs"])
    assert any(item["artifact_name"] == "initial_global_story_control.json" for item in run_payload["outputs"])
    assert any(item["artifact_name"] == "chapter_chunk_index.json" for item in run_payload["outputs"])
    assert any(item["artifact_name"] == "chunk_extractions.json" for item in run_payload["outputs"])
    assert any(item["artifact_name"] == "global_story_control.json" for item in run_payload["outputs"])
    assert any(item["artifact_name"] == "character_bible.json" for item in run_payload["outputs"])
    assert any(item["artifact_name"] == "plot_timeline.json" for item in run_payload["outputs"])
    assert any(item["artifact_name"] == "full_text_readiness_report.json" for item in run_payload["outputs"])
    assert any(item["artifact_name"] == "sanitized_story_control.json" for item in run_payload["outputs"])
    assert any(item["artifact_name"] == "sanitized_character_bible.json" for item in run_payload["outputs"])
    assert any(item["artifact_name"] == "sanitized_plot_timeline.json" for item in run_payload["outputs"])
    assert any(item["artifact_name"] == "reveal_plan.json" for item in run_payload["outputs"])
    assert any(item["artifact_name"] == "script_batch_context_01_10.json" for item in run_payload["outputs"])

    run_id = run_payload["run"]["run_id"]
    outputs_response = client.get(f"/runs/{run_id}/outputs")
    assert outputs_response.status_code == 200
    assert any(item["artifact_name"] == "episode_planner.json" for item in outputs_response.json()["outputs"])
    assert any(item["artifact_name"] == "resolved_business_rules.json" for item in outputs_response.json()["outputs"])
    assert any(item["artifact_name"] == "project_evaluator.json" for item in outputs_response.json()["outputs"])
    assert any(item["artifact_name"] == "global_story_control.json" for item in outputs_response.json()["outputs"])
    assert any(item["artifact_name"] == "character_bible.json" for item in outputs_response.json()["outputs"])
    assert any(item["artifact_name"] == "plot_timeline.json" for item in outputs_response.json()["outputs"])
    assert any(item["artifact_name"] == "full_text_readiness_report.json" for item in outputs_response.json()["outputs"])
    assert any(item["artifact_name"] == "sanitized_story_control.json" for item in outputs_response.json()["outputs"])
    assert any(item["artifact_name"] == "sanitized_character_bible.json" for item in outputs_response.json()["outputs"])
    assert any(item["artifact_name"] == "sanitized_plot_timeline.json" for item in outputs_response.json()["outputs"])
    assert any(item["artifact_name"] == "reveal_plan.json" for item in outputs_response.json()["outputs"])

    artifact_response = client.get(f"/runs/{run_id}/outputs/qa_growth.json")
    assert artifact_response.status_code == 200
    qa_payload = artifact_response.json()["content"]
    assert "quality_report" in qa_payload

    readable_evaluator_response = client.get(f"/runs/{run_id}/outputs/project_evaluator.json/readable")
    assert readable_evaluator_response.status_code == 200
    readable_evaluator_payload = readable_evaluator_response.json()
    assert readable_evaluator_payload["display_title"] == "立项评估结果"
    assert readable_evaluator_payload["summary_fields"]
    assert "简明结论" in readable_evaluator_payload["readable_html"]

    readable_script_response = client.get(f"/runs/{run_id}/outputs/script_writer.json/readable")
    assert readable_script_response.status_code == 200
    readable_script_payload = readable_script_response.json()
    assert readable_script_payload["display_title"] == "前 10 集剧本"
    assert readable_script_payload["summary_fields"]
    assert "场景/地点" in readable_script_payload["readable_html"]
    assert "时间" in readable_script_payload["readable_html"]
    assert "天气" in readable_script_payload["readable_html"]
    assert any(item["format"] == "docx" for item in readable_script_payload["available_downloads"])

    script_docx_response = client.get(f"/runs/{run_id}/outputs/script_writer.json/download?format=docx")
    assert script_docx_response.status_code == 200
    assert script_docx_response.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )
    assert script_docx_response.content[:2] == b"PK"

    script_md_response = client.get(f"/runs/{run_id}/outputs/script_writer.json/download?format=md")
    assert script_md_response.status_code == 200
    assert script_md_response.headers["content-type"].startswith("text/markdown")
    assert "前 10 集剧本" in script_md_response.text

    planner_export_response = client.get(f"/runs/{run_id}/outputs/episode_planner.json/download?format=md")
    assert planner_export_response.status_code == 200
    assert planner_export_response.headers["content-type"].startswith("text/markdown")
    assert "分集大纲" in planner_export_response.text

    commercial_adapter_response = client.get(f"/runs/{run_id}/outputs/commercial_adapter.json")
    commercial_adapter_payload = commercial_adapter_response.json()["content"]
    project_evaluator_payload = client.get(f"/runs/{run_id}/outputs/project_evaluator.json").json()["content"]
    global_story_control_payload = client.get(f"/runs/{run_id}/outputs/global_story_control.json").json()["content"]
    sanitized_story_control_payload = client.get(f"/runs/{run_id}/outputs/sanitized_story_control.json").json()["content"]
    sanitized_character_bible_payload = client.get(f"/runs/{run_id}/outputs/sanitized_character_bible.json").json()["content"]
    sanitized_plot_timeline_payload = client.get(f"/runs/{run_id}/outputs/sanitized_plot_timeline.json").json()["content"]
    reveal_plan_payload = client.get(f"/runs/{run_id}/outputs/reveal_plan.json").json()["content"]
    full_text_readiness_payload = client.get(f"/runs/{run_id}/outputs/full_text_readiness_report.json").json()["content"]
    resolved_rules_payload = client.get(f"/runs/{run_id}/outputs/resolved_business_rules.json").json()["content"]
    episode_planner_payload = client.get(f"/runs/{run_id}/outputs/episode_planner.json").json()["content"]
    script_writer_payload = client.get(f"/runs/{run_id}/outputs/script_writer.json").json()["content"]

    assert project_evaluator_payload["recommended_subgenre"]
    assert project_evaluator_payload["recommended_episode_count"] in {40, 60, 80, 100}
    assert 0 <= project_evaluator_payload["adaptation_fit_score"] <= 100
    assert 0 <= project_evaluator_payload["hit_potential_score"] <= 100
    assert project_evaluator_payload["go_no_go"] in {"go", "conditional_go", "no_go"}
    assert project_evaluator_payload["episode_count_reasoning"]
    assert global_story_control_payload["global_story_map"]
    assert global_story_control_payload["character_bible"]
    assert global_story_control_payload["secret_reveal_table"]
    assert sanitized_story_control_payload["control_stage"] == "sanitized"
    assert sanitized_story_control_payload["must_keep_candidates"]
    assert sanitized_character_bible_payload["characters"]
    assert sanitized_plot_timeline_payload["timeline"]
    assert reveal_plan_payload["reveals"]
    assert full_text_readiness_payload["gate_passed"] is True
    assert full_text_readiness_payload["full_text_coverage_complete"] is True
    assert full_text_readiness_payload["global_merge_stable"] is True
    assert resolved_rules_payload["chosen_subgenre"]
    assert commercial_adapter_payload["adaptation_strategy"]["short_drama_subgenre"] == resolved_rules_payload["chosen_subgenre"]
    assert commercial_adapter_payload["adaptation_strategy"]["short_drama_subgenre"] == project_evaluator_payload["recommended_subgenre"]
    assert commercial_adapter_payload["adaptation_strategy"]["frontloaded_payoffs"]
    assert commercial_adapter_payload["adaptation_strategy"]["monetization_beats"]
    assert commercial_adapter_payload["episode_count_plan"]["recommended_episode_count"] == project_evaluator_payload["recommended_episode_count"]
    assert commercial_adapter_payload["project_evaluation_summary"]["go_no_go"] == project_evaluator_payload["go_no_go"]
    assert commercial_adapter_payload["rule_trace"]

    assert len(episode_planner_payload["episode_cards"]) == 100
    assert any("early_payoff" in card["planning_flags"] for card in episode_planner_payload["episode_cards"][:5])
    assert any(
        ("major_reversal" in card["planning_flags"] or "strong_reveal" in card["planning_flags"])
        for card in episode_planner_payload["episode_cards"][:10]
    )
    assert any(card["paywall_candidate"] for card in episode_planner_payload["episode_cards"][:30])

    assert script_writer_payload["rule_trace"]
    assert len(script_writer_payload["episode_scripts"]) == 10
    assert all(script["scenes"] for script in script_writer_payload["episode_scripts"])
    assert all(scene["time_of_day"] for script in script_writer_payload["episode_scripts"] for scene in script["scenes"])
    assert all(scene["weather"] for script in script_writer_payload["episode_scripts"] for scene in script["scenes"])
    dialogue_lengths = [
        len(dialogue["text"])
        for script in script_writer_payload["episode_scripts"]
        for scene in script["scenes"]
        for dialogue in scene["dialogue"]
    ]
    assert sum(dialogue_lengths) / len(dialogue_lengths) <= 18
    scenes = [scene for script in script_writer_payload["episode_scripts"] for scene in script["scenes"]]
    exit_hook_rate = sum(1 for scene in scenes if scene["exit_hook"]) / len(scenes)
    assert exit_hook_rate >= 0.7
    assert any("payoff_landed" in script["writing_flags"] for script in script_writer_payload["episode_scripts"][:5])
    assert qa_payload["quality_report"]["overall_score"] > 0
    assert qa_payload["quality_report"]["pacing_score"] > 0
    assert qa_payload["quality_report"]["hook_density_score"] > 0
    assert qa_payload["quality_report"]["monetization_readiness_score"] > 0
    assert qa_payload["quality_report"]["issues"]
    assert qa_payload["quality_report"]["fixes"]
    assert len(qa_payload["growth_package"]["cover_titles"]) >= 30
    assert qa_payload["growth_package"]["recommended_episodes"]
    assert qa_payload["rule_trace"]
    assert all(trace["selected_model_name"] for trace in run_payload["traces"])
    assert all(trace["actual_model_called"] is False for trace in run_payload["traces"])
    assert all(trace["generation_mode"] == "heuristic" for trace in run_payload["traces"])
    assert all(trace["token_usage"]["total_tokens"] == 0 for trace in run_payload["traces"])


def test_api_auto_mode_returns_recommended_episode_count(client, sample_file_path):
    with sample_file_path.open("rb") as handle:
        upload_response = client.post(
            "/novels/upload",
            files={"file": ("sample_novel.txt", handle, "text/plain")},
        )
    novel_id = upload_response.json()["novel_id"]

    run_response = client.post(
        "/runs",
        json={"novel_id": novel_id, "target_length": "auto", "generate_scripts": True},
    )
    run_payload = run_response.json()
    run_id = run_payload["run"]["run_id"]
    assert run_payload["run"]["planning_mode"] == "auto"
    assert run_payload["run"]["requested_target_length"] == "auto"
    assert run_payload["run"]["recommended_episode_count"] in {40, 60, 80, 100}
    assert run_payload["run"]["target_length"] == run_payload["run"]["recommended_episode_count"]

    project_evaluator_payload = client.get(f"/runs/{run_id}/outputs/project_evaluator.json").json()["content"]
    commercial_adapter_payload = client.get(f"/runs/{run_id}/outputs/commercial_adapter.json").json()["content"]
    episode_planner_payload = client.get(f"/runs/{run_id}/outputs/episode_planner.json").json()["content"]
    qa_growth_payload = client.get(f"/runs/{run_id}/outputs/qa_growth.json").json()["content"]

    recommended_count = commercial_adapter_payload["episode_count_plan"]["recommended_episode_count"]
    assert recommended_count == project_evaluator_payload["recommended_episode_count"]
    assert recommended_count == run_payload["run"]["target_length"]
    assert recommended_count in {40, 60, 80, 100}
    assert len(episode_planner_payload["episode_cards"]) == recommended_count
    assert f"actual_episode_count={recommended_count}" in qa_growth_payload["rule_trace"]


def test_preview_run_is_clearly_marked_as_preview(client, sample_file_path):
    with sample_file_path.open("rb") as handle:
        upload_response = client.post(
            "/novels/upload",
            files={"file": ("sample_novel.txt", handle, "text/plain")},
        )
    novel_id = upload_response.json()["novel_id"]

    run_response = client.post(
        "/runs",
        json={"novel_id": novel_id, "target_length": "auto", "generate_scripts": True, "run_mode": "preview_run"},
    )
    assert run_response.status_code == 200
    run_payload = run_response.json()

    assert run_payload["run"]["run_mode"] == "preview_run"
    assert run_payload["run"]["run_quality_level"] == "preview_run"
    assert run_payload["run"]["actual_model_called"] is False
    assert run_payload["run"]["full_text_processing_status"] == "complete"
    assert "快速预览" in (run_payload["run"]["quality_gate_message"] or "")


def test_production_run_that_does_not_meet_gate_is_not_marked_as_production(client, sample_file_path):
    with sample_file_path.open("rb") as handle:
        upload_response = client.post(
            "/novels/upload",
            files={"file": ("sample_novel.txt", handle, "text/plain")},
        )
    novel_id = upload_response.json()["novel_id"]

    run_response = client.post(
        "/runs",
        json={"novel_id": novel_id, "target_length": "auto", "generate_scripts": True, "run_mode": "production_run"},
    )
    assert run_response.status_code == 200
    run_payload = run_response.json()

    assert run_payload["run"]["status"] == "completed"
    assert run_payload["run"]["run_mode"] == "production_run"
    assert run_payload["run"]["run_quality_level"] == "preview_run"
    assert run_payload["run"]["quality_gate_passed"] is False
    assert "不合格正式运行" in (run_payload["run"]["quality_gate_message"] or "")
    assert "未真实调用模型" in (run_payload["run"]["quality_gate_message"] or "")


def test_full_text_gate_failure_blocks_project_evaluator(client, sample_file_path, monkeypatch):
    orchestrator = client.app.state.orchestrator

    def fake_readiness_report(*, run_id, ingest_output, ip_output, chunk_index, chunk_bundle, global_story_control):
        report = FullTextReadinessReport(
            novel_id=ingest_output.manifest.novel_id,
            title=ingest_output.manifest.title,
            total_chapters=ingest_output.manifest.total_chapters,
            covered_chapter_count=max(0, ingest_output.manifest.total_chapters - 1),
            covered_chapter_range="1-4",
            total_chunks=len(chunk_index.chunks),
            extracted_chunk_count=max(0, len(chunk_bundle.extractions) - 1),
            missing_chunk_ids=[chunk_index.chunks[-1].chunk_id],
            uncovered_chapter_ids=[ingest_output.chapter_list.chapters[-1].chapter_id],
            low_confidence_chunk_ids=[],
            major_character_count=1,
            high_value_event_count=1,
            full_text_coverage_complete=False,
            global_merge_stable=False,
            gate_passed=False,
            gate_issues=["全文章节覆盖未完成", "人物或主线事件归并仍不稳定"],
            recommendation="先补全文理解链，不允许进入 project_evaluator",
        )
        orchestrator._save_json_artifact(
            run_id=run_id,
            node_name="story_control",
            artifact_name="full_text_readiness_report.json",
            payload=report.model_dump(mode="json"),
        )
        return report

    monkeypatch.setattr(orchestrator, "_build_full_text_readiness_report", fake_readiness_report)

    with sample_file_path.open("rb") as handle:
        upload_response = client.post(
            "/novels/upload",
            files={"file": ("sample_novel.txt", handle, "text/plain")},
        )
    novel_id = upload_response.json()["novel_id"]

    run_response = client.post(
        "/runs",
        json={"novel_id": novel_id, "target_length": "auto", "generate_scripts": True},
    )
    assert run_response.status_code == 200
    run_payload = run_response.json()

    assert run_payload["run"]["status"] == "failed"
    assert run_payload["run"]["full_text_processing_status"] == "partial"
    assert "全文理解链未通过" in (run_payload["run"]["quality_gate_message"] or "")
    assert any(item["artifact_name"] == "full_text_readiness_report.json" for item in run_payload["outputs"])
    assert not any(item["artifact_name"] == "project_evaluator.json" for item in run_payload["outputs"])


def test_model_mode_run_records_actual_model_calls(client, sample_file_path, monkeypatch):
    _configure_model_mode_stubs(client, monkeypatch, model_name="deepseek-reasoner")

    with sample_file_path.open("rb") as handle:
        upload_response = client.post(
            "/novels/upload",
            files={"file": ("sample_novel.txt", handle, "text/plain")},
        )
    novel_id = upload_response.json()["novel_id"]

    run_response = client.post(
        "/runs",
        json={"novel_id": novel_id, "target_length": "auto", "generate_scripts": True, "run_mode": "preview_run"},
    )
    assert run_response.status_code == 200
    run_payload = run_response.json()

    critical_nodes = {"commercial_adapter", "episode_planner", "script_writer", "qa_growth"}
    traces = [trace for trace in run_payload["traces"] if trace["node_name"] in critical_nodes]

    assert run_payload["run"]["actual_model_called"] is True
    assert traces
    assert all(trace["actual_model_called"] is True for trace in traces)
    assert all(trace["actual_model_id"] == "deepseek-reasoner" for trace in traces)
    assert all(trace["generation_mode"] == "model" for trace in traces)
    assert all(trace["token_usage"]["total_tokens"] > 0 for trace in traces)


def test_settings_models_api_lists_and_switches_default_model(client):
    list_payload = client.get("/settings/models").json()
    assert list_payload["current_default_model_name"] == "deepseek-reasoner"
    assert any(item["model_name"] == "deepseek-reasoner" for item in list_payload["models"])
    assert any(item["model_name"] == "doubao-seed-2-0-pro-260215" for item in list_payload["models"])
    assert any(item["model_name"] == "claude-sonnet-4-6" for item in list_payload["models"])

    select_payload = client.post(
        "/settings/models/select",
        json={"model_name": "doubao-seed-2-0-pro-260215"},
    ).json()
    assert select_payload["current_default_model_name"] == "doubao-seed-2-0-pro-260215"
    assert select_payload["selected_model"]["provider"] == "volcengine"
    assert select_payload["selected_model"]["api_key_configured"] is True

    list_after_payload = client.get("/settings/models").json()
    assert list_after_payload["current_default_model_name"] == "doubao-seed-2-0-pro-260215"

    claude_select_payload = client.post(
        "/settings/models/select",
        json={"model_name": "claude-sonnet-4-6"},
    ).json()
    assert claude_select_payload["current_default_model_name"] == "claude-sonnet-4-6"
    assert claude_select_payload["selected_model"]["provider"] == "anthropic"
    assert claude_select_payload["selected_model"]["api_key_configured"] is True


def test_settings_models_test_endpoint_and_registry_validation(client):
    test_payload = client.post(
        "/settings/models/test",
        json={"model_name": "deepseek-reasoner"},
    ).json()
    assert test_payload["tested_model_name"] == "deepseek-reasoner"
    assert test_payload["api_key_configured"] is True
    assert test_payload["local_api_checks"]
    assert test_payload["provider_api_check"]["name"] == "模型接口联通"

    invalid_register_response = client.post(
        "/settings/models/register",
        json={
            "model_name": "broken-model",
            "provider": "deepseek",
            "base_url": "https://api.deepseek.com/v1",
            "api_key_env_name": "sk-direct-key-should-not-be-here",
            "supports_structured_output": True,
            "supports_reasoning": True,
            "is_enabled": True,
        },
    )
    assert invalid_register_response.status_code == 422


def test_settings_models_can_save_and_clear_api_key(client):
    save_payload = client.post(
        "/settings/models/credential",
        json={"model_name": "deepseek-reasoner", "api_key": "temporary-key-value"},
    ).json()
    assert save_payload["success"] is True
    assert save_payload["model_name"] == "deepseek-reasoner"
    assert save_payload["api_key_configured"] is True

    clear_payload = client.delete("/settings/models/deepseek-reasoner/credential").json()
    assert clear_payload["success"] is True
    assert clear_payload["model_name"] == "deepseek-reasoner"


def test_settings_models_api_can_register_and_delete_model(client):
    register_payload = client.post(
        "/settings/models/register",
        json={
            "model_name": "claude-haiku-4-5",
            "provider": "anthropic",
            "base_url": "https://api.anthropic.com/v1/",
            "api_key_env_name": "DAF_ANTHROPIC_API_KEY",
            "supports_structured_output": True,
            "supports_reasoning": False,
            "is_enabled": True,
        },
    ).json()
    assert register_payload["success"] is True
    assert register_payload["model"]["model_name"] == "claude-haiku-4-5"
    assert register_payload["model"]["provider"] == "anthropic"

    models_payload = client.get("/settings/models").json()
    assert any(item["model_name"] == "claude-haiku-4-5" for item in models_payload["models"])

    delete_response = client.delete("/settings/models/claude-haiku-4-5")
    assert delete_response.status_code == 200
    delete_payload = delete_response.json()
    assert delete_payload["success"] is True
    assert delete_payload["deleted_model_name"] == "claude-haiku-4-5"

    models_after_delete = client.get("/settings/models").json()
    assert not any(item["model_name"] == "claude-haiku-4-5" for item in models_after_delete["models"])


def test_runs_history_and_evaluate_only_mode(client, sample_file_path):
    with sample_file_path.open("rb") as handle:
        upload_payload = client.post(
            "/novels/upload",
            files={"file": ("sample_novel.txt", handle, "text/plain")},
        ).json()

    run_response = client.post(
        "/runs",
        json={
          "novel_id": upload_payload["novel_id"],
          "target_length": "auto",
          "run_mode": "evaluate_only",
          "operator_notes": "只先看立项评估",
        },
    )
    assert run_response.status_code == 200
    run_payload = run_response.json()
    run_id = run_payload["run"]["run_id"]
    assert run_payload["run"]["run_mode"] == "evaluate_only"
    assert run_payload["run"]["generate_scripts"] is False
    assert run_payload["run"]["operator_notes"] == "只先看立项评估"
    assert any(item["artifact_name"] == "project_evaluator.json" for item in run_payload["outputs"])
    assert not any(item["artifact_name"] == "script_writer.json" for item in run_payload["outputs"])
    assert not any(item["artifact_name"] == "qa_growth.json" for item in run_payload["outputs"])

    history_payload = client.get("/runs/history").json()
    assert history_payload["runs"]
    history_item = next(item for item in history_payload["runs"] if item["run_id"] == run_id)
    assert history_item["run_mode"] == "evaluate_only"
    assert history_item["display_title"]
    assert history_item["selected_model_name"] == "deepseek-reasoner"
    assert history_item["run_quality_level"] == "preview_run"
    assert history_item["actual_model_called"] is False
    assert history_item["full_text_processing_status"] == "complete"
    assert history_item["adaptation_fit_score"] is not None
    assert history_item["hit_potential_score"] is not None


def test_delete_single_run_from_history(client, sample_file_path):
    with sample_file_path.open("rb") as handle:
        upload_payload = client.post(
            "/novels/upload",
            files={"file": ("sample_novel.txt", handle, "text/plain")},
        ).json()

    run_response = client.post(
        "/runs",
        json={
            "novel_id": upload_payload["novel_id"],
            "target_length": "auto",
            "run_mode": "evaluate_only",
        },
    )
    assert run_response.status_code == 200
    run_id = run_response.json()["run"]["run_id"]

    history_before = client.get("/runs/history").json()["runs"]
    assert any(item["run_id"] == run_id for item in history_before)

    delete_response = client.delete(f"/runs/{run_id}")
    assert delete_response.status_code == 200
    delete_payload = delete_response.json()
    assert delete_payload["success"] is True
    assert delete_payload["deleted_run_id"] == run_id

    history_after = client.get("/runs/history").json()["runs"]
    assert not any(item["run_id"] == run_id for item in history_after)

    missing_run_response = client.get(f"/runs/{run_id}")
    assert missing_run_response.status_code == 404


def test_prompts_api_reads_and_saves_prompt(temp_env, tmp_path: Path, monkeypatch):
    prompt_dir = tmp_path / "prompts"
    shutil.copytree(PROJECT_ROOT / "prompts", prompt_dir)
    monkeypatch.setenv("DAF_PROMPT_DIR", str(prompt_dir))
    get_settings.cache_clear()
    app = create_app()
    try:
        with TestClient(app) as prompt_client:
            list_payload = prompt_client.get("/settings/prompts").json()
            assert any(item["prompt_name"] == "commercial_adapter" for item in list_payload["prompts"])
            assert any(item["prompt_name"] == "_shared_constraints" for item in list_payload["prompts"])

            detail_payload = prompt_client.get("/settings/prompts/commercial_adapter").json()
            assert detail_payload["filename"] == "commercial_adapter.md"
            assert detail_payload["content"]

            shared_payload = prompt_client.get("/settings/prompts/_shared_constraints").json()
            assert shared_payload["filename"] == "_shared_constraints.md"
            assert "共享硬规则" in shared_payload["content"]

            new_content = detail_payload["content"] + "\n\n<!-- test save -->\n"
            save_payload = prompt_client.put(
                "/settings/prompts/commercial_adapter",
                json={"content": new_content},
            ).json()
            assert save_payload["success"] is True
            assert "<!-- test save -->" in save_payload["prompt"]["content"]
            assert "<!-- test save -->" in (prompt_dir / "commercial_adapter.md").read_text(encoding="utf-8")
    finally:
        get_settings.cache_clear()


def test_web_console_contains_chinese_console_sections(client):
    response = client.get("/web")
    assert response.status_code == 200
    assert "短剧改编中文中控台" in response.text
    assert "模型切换区" in response.text
    assert "执行操作区" in response.text
    assert "提示词管理区" in response.text
    assert "模型注册表管理" in response.text
    assert "技术详情：查看原始结构化结果" in response.text
    assert "这里会直接显示整理后的中文结果、方案稿、大纲或剧本文档。" in response.text
    assert "/settings/models/select" in response.text
    assert "/settings/models/register" in response.text
    assert "/settings/prompts" in response.text
    assert "真实调模" in response.text
    assert "运行真实性" in response.text
    assert "正式生产" in response.text
