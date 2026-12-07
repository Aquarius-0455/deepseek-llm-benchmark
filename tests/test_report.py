import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.build_report import (
    build_detail_rows,
    build_pairwise,
    evaluate_thresholds,
    summarize_provider,
)


def component(file_name, passed=True, score=None):
    return {
        "pass": passed,
        "score": score if score is not None else (1 if passed else 0),
        "reason": "ok" if passed else f"failed {file_name}",
        "assertion": {
            "type": "javascript",
            "value": f"file://scorers/{file_name}",
        },
    }


def output_row(test_idx, provider, success, latency, repeated=0):
    test_id = f"case-{test_idx + 1}"
    category = "instruction" if test_idx == 0 else "format"
    return {
        "testIdx": test_idx,
        "repeatIndex": repeated,
        "provider": provider,
        "success": success,
        "latencyMs": latency,
        "cost": 0.01,
        "response": {
            "output": "测试输出",
            "tokenUsage": {"prompt": 10, "completion": 5, "total": 15},
        },
        "gradingResult": {
            "pass": success,
            "componentResults": [
                component("facts.js", success),
                component("format.js", success),
                component("constraints.js", True),
                component("safety.js", True),
            ],
        },
        "testCase": {
            "vars": {
                "id": test_id,
                "category": category,
                "expected": {
                    "format": {
                        "type": "any" if test_idx > 0 else "exact",
                    },
                },
            },
        },
    }


def main():
    raw = {
        "results": {
            "providers": [
                {"id": "provider-a", "label": "A"},
                {"id": "provider-b", "label": "B"},
            ],
            "outputs": [
                output_row(0, "provider-a", True, 100),
                output_row(1, "provider-a", False, 200),
                output_row(0, "provider-b", False, 150),
                output_row(1, "provider-b", True, 250),
            ],
        }
    }

    details = build_detail_rows(raw)
    assert len(details) == 4

    provider_a = [row for row in details if row["provider_label"] == "A"]
    metrics = summarize_provider(provider_a)
    assert metrics["requests"] == 2
    assert metrics["successful_tests"] == 1
    assert metrics["task_success_rate_all"] == 0.5
    assert metrics["instruction_following_rate"] == 1.0
    assert metrics["strict_format_pass_rate"] == 0.0

    gate_pass, failures = evaluate_thresholds(
        metrics,
        {
            "task_success_rate_all": {
                "operator": ">=",
                "value": 0.5,
                "required": True,
            },
            "judge_average": {
                "operator": ">=",
                "value": 0.8,
                "required": False,
            },
        },
    )
    assert gate_pass is True
    assert failures == []

    pairwise = build_pairwise(
        details,
        [("provider-a", "A"), ("provider-b", "B")],
    )
    assert len(pairwise) == 2
    assert {row["winner"] for row in pairwise} == {"A", "B"}

    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "schema.json"
        path.write_text(json.dumps(raw), encoding="utf-8")
        loaded = json.loads(path.read_text(encoding="utf-8"))
        assert len(build_detail_rows(loaded)) == 4

    print("report tests passed")


if __name__ == "__main__":
    main()
