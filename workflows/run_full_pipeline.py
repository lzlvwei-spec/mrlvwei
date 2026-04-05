from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from agents.orchestrator import PipelineOrchestrator


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the full drama-agent-factory pipeline.")
    parser.add_argument("--novel-id", required=True, help="Novel identifier already uploaded into storage.")
    parser.add_argument("--target-length", default="auto")
    parser.add_argument("--planning-mode", default=None)
    parser.add_argument("--generate-scripts", action=argparse.BooleanOptionalAction, default=True)
    args = parser.parse_args()

    orchestrator = PipelineOrchestrator()
    result = orchestrator.start_run(
        novel_id=args.novel_id,
        target_length=args.target_length,
        planning_mode=args.planning_mode,
        generate_scripts=args.generate_scripts,
    )
    print(result["run"].model_dump_json(indent=2))


if __name__ == "__main__":
    main()
