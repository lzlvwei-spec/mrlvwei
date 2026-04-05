from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from agents.orchestrator import PipelineOrchestrator
from schemas.common import NodeName


def main() -> None:
    parser = argparse.ArgumentParser(description="Rerun a single node and downstream steps.")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--node-name", required=True, choices=[node.value for node in NodeName])
    parser.add_argument("--target-length", default=None)
    parser.add_argument("--planning-mode", default=None)
    args = parser.parse_args()

    params: dict[str, str] = {}
    if args.target_length is not None:
        params["target_length"] = args.target_length
    if args.planning_mode is not None:
        params["planning_mode"] = args.planning_mode

    orchestrator = PipelineOrchestrator()
    result = orchestrator.rerun_node(
        run_id=args.run_id,
        node_name=NodeName(args.node_name),
        params=params,
    )
    print(result["run"].model_dump_json(indent=2))


if __name__ == "__main__":
    main()
