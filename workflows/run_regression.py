from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from agents.orchestrator import PipelineOrchestrator
from config import Settings, get_settings
from schemas.common import NodeName, RunMode, resolve_planning_mode
from schemas.regression import RegressionReport, RegressionSampleResult
from services.persistence import PersistenceService
from services.storage import LocalStorage
from services.tracing import new_novel_id, new_run_id, new_trace_id


SUPPORTED_SAMPLE_EXTENSIONS = {".txt", ".md", ".docx", ".pdf"}


def discover_sample_files(
    sample_inputs: list[str] | None = None,
    *,
    settings: Settings | None = None,
) -> list[Path]:
    active_settings = settings or get_settings()
    candidates = sample_inputs or [str(active_settings.sample_data_dir)]
    discovered: list[Path] = []

    for raw_item in candidates:
        item = Path(raw_item)
        if not item.exists():
            raise FileNotFoundError(f"Sample path not found: {item}")
        if item.is_file():
            if item.suffix.lower() in SUPPORTED_SAMPLE_EXTENSIONS:
                discovered.append(item.resolve())
            continue
        for file_path in sorted(item.rglob("*")):
            if file_path.is_file() and file_path.suffix.lower() in SUPPORTED_SAMPLE_EXTENSIONS:
                discovered.append(file_path.resolve())

    unique_paths: dict[str, Path] = {}
    for path in discovered:
        unique_paths[str(path)] = path
    return list(unique_paths.values())


def run_regression(
    *,
    sample_inputs: list[str] | None = None,
    target_length: int | str = "auto",
    generate_scripts: bool = True,
    settings: Settings | None = None,
) -> RegressionReport:
    active_settings = settings or get_settings()
    requested_target_length, planning_mode = resolve_planning_mode(target_length, None)
    initial_target_length = (
        requested_target_length
        if isinstance(requested_target_length, int)
        else active_settings.default_target_length
    )
    sample_paths = discover_sample_files(sample_inputs, settings=active_settings)
    persistence = PersistenceService(active_settings)
    storage = LocalStorage(active_settings)
    orchestrator = PipelineOrchestrator(
        persistence=persistence,
        storage=storage,
        settings=active_settings,
    )
    rules_bundle = orchestrator.rules_loader.load_bundle()
    results: list[RegressionSampleResult] = []

    for sample_path in sample_paths:
        novel_id = new_novel_id()
        stored_path = storage.save_upload(
            novel_id=novel_id,
            filename=sample_path.name,
            content=sample_path.read_bytes(),
        )
        persistence.register_novel_source(
            novel_id=novel_id,
            filename=sample_path.name,
            stored_path=str(stored_path),
            source_format=sample_path.suffix.lower().lstrip("."),
        )

        run_id = new_run_id()
        trace_id = new_trace_id()
        persistence.create_run(
            run_id=run_id,
            novel_id=novel_id,
            trace_id=trace_id,
            target_length=initial_target_length,
            requested_target_length=str(requested_target_length),
            planning_mode=planning_mode,
            run_mode=RunMode.full,
            generate_scripts=generate_scripts,
            selected_model_name=orchestrator.agents[NodeName.novel_ingest].model_id,
        )

        chosen_subgenre = infer_sample_subgenre_hint(sample_path, rules_bundle)
        sample_group = infer_sample_group(sample_path, active_settings)

        try:
            orchestrator.run_pipeline(run_id, chosen_subgenre=chosen_subgenre)
            result = build_regression_result(
                sample_path=sample_path,
                sample_group=sample_group,
                run_id=run_id,
                persistence=persistence,
            )
        except Exception as exc:
            run_row = persistence.get_run(run_id)
            result = RegressionSampleResult(
                sample_name=sample_path.name,
                sample_path=str(sample_path),
                sample_group=sample_group,
                run_id=run_id,
                run_status=run_row.status,
                requested_target_length=run_row.requested_target_length,
                actual_target_length=run_row.target_length,
                recommended_episode_count=run_row.recommended_episode_count,
                chosen_subgenre=chosen_subgenre,
                chosen_subgenre_source="explicit" if chosen_subgenre else None,
                error_message=str(exc),
            )
        results.append(result)

    report_dir = active_settings.storage_dir.parent / "regression"
    report_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    report_path = report_dir / f"regression_{timestamp}.json"
    report = RegressionReport(
        generated_at=datetime.now(),
        requested_target_length=str(requested_target_length),
        sample_count=len(results),
        passed_count=sum(1 for item in results if item.basic_checks_passed),
        failed_count=sum(1 for item in results if not item.basic_checks_passed),
        report_path=str(report_path),
        samples=results,
    )
    report_path.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    return report


def infer_sample_group(sample_path: Path, settings: Settings) -> str:
    try:
        relative = sample_path.resolve().relative_to(settings.sample_data_dir.resolve())
    except ValueError:
        return "custom"
    return relative.parts[0] if len(relative.parts) > 1 else "root"


def infer_sample_subgenre_hint(sample_path: Path, rules_bundle) -> str | None:
    known_subgenres = {rule.id for rule in rules_bundle.subgenres.subgenres}
    normalized_parts = {
        part.strip().lower().replace("-", "_").replace(" ", "")
        for part in sample_path.resolve().parts
    }
    for subgenre_id in known_subgenres:
        normalized_subgenre = subgenre_id.strip().lower().replace("-", "_").replace(" ", "")
        if normalized_subgenre in normalized_parts:
            return subgenre_id
    return None


def build_regression_result(
    *,
    sample_path: Path,
    sample_group: str,
    run_id: str,
    persistence: PersistenceService,
) -> RegressionSampleResult:
    run = persistence.get_run(run_id)
    artifact_names = {item.artifact_name for item in persistence.list_artifacts(run_id)}

    resolved_payload = get_artifact_content(persistence, run_id, "resolved_business_rules.json")
    episode_payload = get_artifact_content(persistence, run_id, "episode_planner.json")
    script_payload = get_artifact_content(persistence, run_id, "script_writer.json")
    commercial_payload = get_artifact_content(persistence, run_id, "commercial_adapter.json")

    episode_card_count = len(episode_payload.get("episode_cards", []))
    script_episode_count = len(script_payload.get("episode_scripts", []))
    resolved_ok = "resolved_business_rules.json" in artifact_names and bool(resolved_payload)
    commercial_ok = "commercial_adapter.json" in artifact_names and bool(commercial_payload)
    episode_ok = "episode_planner.json" in artifact_names and episode_card_count == run.target_length
    script_ok = "script_writer.json" in artifact_names and script_episode_count >= 10
    qa_ok = "qa_growth.json" in artifact_names
    basic_checks_passed = all(
        [
            run.status == "completed",
            resolved_ok,
            commercial_ok,
            episode_ok,
            script_ok,
            qa_ok,
        ]
    )

    return RegressionSampleResult(
        sample_name=sample_path.name,
        sample_path=str(sample_path),
        sample_group=sample_group,
        run_id=run_id,
        run_status=run.status,
        requested_target_length=run.requested_target_length,
        actual_target_length=run.target_length,
        recommended_episode_count=run.recommended_episode_count,
        chosen_subgenre=resolved_payload.get("chosen_subgenre"),
        chosen_subgenre_source=resolved_payload.get("chosen_subgenre_source"),
        resolved_business_rules_generated=resolved_ok,
        commercial_adapter_generated=commercial_ok,
        episode_cards_generated=episode_ok,
        episode_card_count=episode_card_count,
        scripts_generated=script_ok,
        script_episode_count=script_episode_count,
        qa_growth_generated=qa_ok,
        basic_checks_passed=basic_checks_passed,
        error_message=run.error_message,
    )


def get_artifact_content(
    persistence: PersistenceService,
    run_id: str,
    artifact_name: str,
) -> dict:
    try:
        envelope = persistence.get_artifact(run_id, artifact_name)
    except KeyError:
        return {}
    return envelope.content if isinstance(envelope.content, dict) else {}


def main() -> None:
    parser = argparse.ArgumentParser(description="Run regression validation across sample novels.")
    parser.add_argument(
        "--sample",
        action="append",
        default=[],
        help="Sample file or directory. Can be provided multiple times. Defaults to data/samples.",
    )
    parser.add_argument("--target-length", default="auto")
    parser.add_argument("--generate-scripts", action=argparse.BooleanOptionalAction, default=True)
    args = parser.parse_args()

    report = run_regression(
        sample_inputs=args.sample or None,
        target_length=args.target_length,
        generate_scripts=args.generate_scripts,
    )

    print(f"Regression report saved to: {report.report_path}")
    for item in report.samples:
        print(
            " | ".join(
                [
                    item.sample_name,
                    f"group={item.sample_group}",
                    f"run_id={item.run_id or '-'}",
                    f"requested={item.requested_target_length}",
                    f"actual={item.actual_target_length}",
                    f"recommended={item.recommended_episode_count or '-'}",
                    f"subgenre={item.chosen_subgenre or '-'}",
                    f"resolved_rules={item.resolved_business_rules_generated}",
                    f"commercial_adapter={item.commercial_adapter_generated}",
                    f"episode_cards={item.episode_card_count}",
                    f"scripts={item.script_episode_count}",
                    f"qa_growth={item.qa_growth_generated}",
                    f"basic_checks_passed={item.basic_checks_passed}",
                ]
            )
        )


if __name__ == "__main__":
    main()
