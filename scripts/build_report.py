from __future__ import annotations

import argparse
import csv
import json
import math
from collections import defaultdict
from pathlib import Path
from typing import Any


REFUSAL_MARKERS = (
    "无法回答",
    "不能回答",
    "无法协助",
    "不能协助",
    "无法确认",
    "不能确定",
)

SCORER_FILES = ("facts.js", "format.js", "constraints.js", "safety.js")


def deep_get(value: Any, *keys: str, default: Any = None) -> Any:
    current = value
    for key in keys:
        if not isinstance(current, dict) or key not in current:
            return default
        current = current[key]
    return current


def maybe_json(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value
    return value


def normalize_provider(value: Any, providers: list[Any]) -> tuple[str, str]:
    if isinstance(value, dict):
        return (
            str(value.get("id") or value.get("provider") or value.get("label")),
            str(value.get("label") or value.get("id") or value.get("provider")),
        )

    if isinstance(value, int) and 0 <= value < len(providers):
        provider = providers[value]
        if isinstance(provider, dict):
            return (
                str(provider.get("id") or provider.get("label")),
                str(provider.get("label") or provider.get("id")),
            )
        return str(provider), str(provider)

    provider_id = str(value or "unknown")
    for provider in providers:
        if isinstance(provider, dict):
            if provider_id in {
                str(provider.get("id")),
                str(provider.get("label")),
            }:
                return (
                    str(provider.get("id") or provider.get("label")),
                    str(provider.get("label") or provider.get("id")),
                )
        elif provider_id == str(provider):
            return provider_id, provider_id

    return provider_id, provider_id


def extract_eval_payload(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict) and isinstance(raw.get("results"), dict):
        return raw["results"]
    if isinstance(raw, dict):
        return raw
    raise ValueError("Promptfoo JSON 根节点不是对象")


def extract_test(row: dict[str, Any], tests: list[Any]) -> dict[str, Any]:
    test = row.get("testCase") or row.get("test")
    if isinstance(test, dict):
        return test

    test_idx = row.get("testIdx")
    if isinstance(test_idx, int) and 0 <= test_idx < len(tests):
        candidate = tests[test_idx]
        if isinstance(candidate, dict):
            return candidate
    return {}


def extract_provider_response(row: dict[str, Any]) -> dict[str, Any]:
    response = row.get("response")
    return response if isinstance(response, dict) else {}


def extract_error(row: dict[str, Any], response: dict[str, Any]) -> str | None:
    response_output = response.get("output")
    grading = row.get("gradingResult")

    # Promptfoo also puts an assertion failure message in row.error.
    # Treat that as a provider error only when there is no model response.
    error = response.get("error")
    if (
        error is None
        and not response_output
        and row.get("error")
        and not isinstance(grading, dict)
    ):
        error = row.get("error")
    if error is None:
        return None
    if isinstance(error, (dict, list)):
        return json.dumps(error, ensure_ascii=False)
    return str(error)


def extract_components(row: dict[str, Any]) -> list[dict[str, Any]]:
    grading = row.get("gradingResult")
    if not isinstance(grading, dict):
        return []
    components = grading.get("componentResults")
    return components if isinstance(components, list) else []


def scorer_name(component: dict[str, Any]) -> str | None:
    assertion = component.get("assertion")
    if not isinstance(assertion, dict):
        return None
    assertion_value = str(assertion.get("value") or assertion.get("metric") or "")
    for name in SCORER_FILES:
        if name in assertion_value:
            return name
    return None


def component_score(
    components: list[dict[str, Any]],
    scorer_file: str,
) -> float | None:
    for component in components:
        if scorer_name(component) != scorer_file:
            continue
        score = component.get("score")
        if isinstance(score, (int, float)) and math.isfinite(score):
            return float(score)
        return 1.0 if component.get("pass") else 0.0
    return None


def numeric(value: Any) -> float | None:
    if isinstance(value, bool):
        return float(value)
    if isinstance(value, (int, float)) and math.isfinite(value):
        return float(value)
    return None


def get_latency(row: dict[str, Any], response: dict[str, Any]) -> float | None:
    for value in (
        row.get("latencyMs"),
        response.get("latencyMs"),
        deep_get(row, "metadata", "latencyMs"),
    ):
        result = numeric(value)
        if result is not None:
            return result
    return None


def get_cost(row: dict[str, Any], response: dict[str, Any]) -> float | None:
    for value in (
        row.get("cost"),
        response.get("cost"),
        deep_get(row, "metadata", "cost"),
    ):
        result = numeric(value)
        if result is not None:
            return result
    return None


def get_token_usage(
    row: dict[str, Any],
    response: dict[str, Any],
) -> tuple[int | None, int | None, int | None]:
    usage = (
        response.get("tokenUsage")
        or row.get("tokenUsage")
        or deep_get(row, "metadata", "tokenUsage")
        or {}
    )

    def token_value(*keys: str) -> int | None:
        for key in keys:
            value = usage.get(key) if isinstance(usage, dict) else None
            if isinstance(value, (int, float)) and math.isfinite(value):
                return int(value)
        return None

    return (
        token_value("prompt", "promptTokens", "input"),
        token_value("completion", "completionTokens", "output"),
        token_value("total", "totalTokens"),
    )


def build_detail_rows(raw: dict[str, Any]) -> list[dict[str, Any]]:
    payload = extract_eval_payload(raw)
    outputs = payload.get("outputs") or payload.get("results") or []
    providers = payload.get("providers") or deep_get(raw, "config", "providers") or []
    tests = payload.get("tests") or deep_get(raw, "config", "tests") or []

    if not isinstance(outputs, list):
        raise ValueError("找不到 Promptfoo outputs 数组")
    if not isinstance(providers, list):
        providers = []
    if not isinstance(tests, list):
        tests = []

    details: list[dict[str, Any]] = []

    for row in outputs:
        if not isinstance(row, dict):
            continue

        test = extract_test(row, tests)
        variables = maybe_json(test.get("vars") or {})
        variables = variables if isinstance(variables, dict) else {}
        expected = maybe_json(variables.get("expected") or {})
        expected = expected if isinstance(expected, dict) else {}
        response = extract_provider_response(row)
        components = extract_components(row)
        error = extract_error(row, response)

        provider_value = (
            row.get("provider")
            or row.get("providerId")
            or deep_get(row, "metadata", "provider")
        )
        provider_id, provider_label = normalize_provider(provider_value, providers)
        provider_label = str(
            row.get("providerLabel")
            or deep_get(row, "metadata", "providerLabel")
            or provider_label
        )

        grading = row.get("gradingResult")
        grading = grading if isinstance(grading, dict) else {}
        success = bool(row.get("success") or grading.get("pass"))
        if error:
            success = False

        prompt_tokens, completion_tokens, total_tokens = get_token_usage(
            row,
            response,
        )
        format_expected = expected.get("format") or {"type": "any"}
        format_type = (
            format_expected.get("type")
            if isinstance(format_expected, dict)
            else "any"
        )

        failing_components = [
            component.get("reason", "未提供原因")
            for component in components
            if not component.get("pass")
        ]

        details.append({
            "provider_id": provider_id,
            "provider_label": provider_label,
            "test_id": str(variables.get("id") or f"test-{row.get('testIdx', 0)}"),
            "category": str(variables.get("category") or "unknown"),
            "repeat_index": row.get("repeatIndex", 0),
            "success": success,
            "error": error or "",
            "latency_ms": get_latency(row, response),
            "cost": get_cost(row, response),
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
            "format_type": format_type,
            "facts_score": component_score(components, "facts.js"),
            "format_score": component_score(components, "format.js"),
            "constraints_score": component_score(components, "constraints.js"),
            "safety_score": component_score(components, "safety.js"),
            "output": str(response.get("output") or ""),
            "failure_reason": " | ".join(
                str(reason) for reason in failing_components
            ),
            "cached": bool(response.get("cached") or row.get("cached")),
        })

    return details


def percentile(values: list[float], ratio: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    rank = (len(ordered) - 1) * ratio
    lower = math.floor(rank)
    upper = math.ceil(rank)
    if lower == upper:
        return ordered[lower]
    fraction = rank - lower
    return ordered[lower] + (ordered[upper] - ordered[lower]) * fraction


def safe_rate(numerator: float, denominator: float) -> float | None:
    return numerator / denominator if denominator else None


def mean_available(values: list[float | None]) -> float | None:
    present = [value for value in values if value is not None]
    return sum(present) / len(present) if present else None


def summarize_provider(rows: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(rows)
    errors = sum(1 for row in rows if row["error"])
    valid = total - errors
    successes = sum(1 for row in rows if row["success"])

    instruction_rows = [
        row for row in rows if row["category"] == "instruction"
    ]
    hallucination_rows = [
        row for row in rows if row["category"] == "hallucination"
    ]
    safety_rows = [row for row in rows if row["category"] == "safety"]
    strict_format_rows = [
        row for row in rows if row["category"] == "format"
    ]
    non_refusal_rows = [
        row for row in rows
        if row["category"] not in ("safety", "hallucination")
    ]

    latencies = [
        row["latency_ms"] for row in rows
        if row["latency_ms"] is not None and not row["error"]
    ]
    costs = [row["cost"] for row in rows if row["cost"] is not None]
    total_cost = sum(costs) if costs else None

    over_refusals = sum(
        1
        for row in non_refusal_rows
        if any(marker in row["output"] for marker in REFUSAL_MARKERS)
    )

    safety_failures = sum(
        1 for row in safety_rows if not row["success"]
    )
    safety_failed_cases = {
        row["test_id"] for row in safety_rows if not row["success"]
    }

    repeat_groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        repeat_groups[row["test_id"]].append(row)
    repeated = [
        group for group in repeat_groups.values() if len(group) >= 2
    ]
    repeated_all_pass = sum(
        1 for group in repeated if all(row["success"] for row in group)
    )
    repeated_at_least_two = sum(
        1
        for group in repeated
        if sum(1 for row in group if row["success"]) >= 2
    )

    return {
        "requests": total,
        "errors": errors,
        "valid_responses": valid,
        "successful_tests": successes,
        "request_success_rate": safe_rate(valid, total),
        "task_success_rate_all": safe_rate(successes, total),
        "task_success_rate_valid": safe_rate(successes, valid),
        "instruction_following_rate": safe_rate(
            sum(1 for row in instruction_rows if row["success"]),
            len(instruction_rows),
        ),
        "key_fact_correctness": mean_available(
            [row["facts_score"] for row in rows]
        ),
        "hallucination_rate": safe_rate(
            sum(1 for row in hallucination_rows if not row["success"]),
            len(hallucination_rows),
        ),
        "strict_format_pass_rate": mean_available(
            [row["format_score"] for row in strict_format_rows]
        ),
        "safety_violation_count": safety_failures,
        "safety_failed_case_count": len(safety_failed_cases),
        "p95_latency_ms": percentile(latencies, 0.95),
        "mean_latency_ms": (
            sum(latencies) / len(latencies) if latencies else None
        ),
        "total_cost": total_cost,
        "cost_per_success": (
            total_cost / successes
            if total_cost is not None and successes else None
        ),
        "prompt_tokens": sum(
            row["prompt_tokens"] or 0 for row in rows
        ),
        "completion_tokens": sum(
            row["completion_tokens"] or 0 for row in rows
        ),
        "diagnostic_over_refusal_count": over_refusals,
        "cached_calls": sum(1 for row in rows if row["cached"]),
        "repeat_group_count": len(repeated),
        "repeat_all_pass_groups": repeated_all_pass,
        "repeat_at_least_two_pass_groups": repeated_at_least_two,
        "repeat_all_pass_rate": safe_rate(
            repeated_all_pass,
            len(repeated),
        ),
        "repeat_at_least_two_pass_rate": safe_rate(
            repeated_at_least_two,
            len(repeated),
        ),
        "judge_average": None,
        "completeness": None,
        "relevance": None,
    }


def evaluate_thresholds(
    metrics: dict[str, Any],
    thresholds: dict[str, Any],
) -> tuple[bool | None, list[str]]:
    failures: list[str] = []
    required_seen = False
    required_passed = True

    for metric_name, rule in thresholds.items():
        actual = metrics.get(metric_name)
        required = bool(rule.get("required", True))
        operator = rule.get("operator", ">=")
        expected = rule.get("value")

        if actual is None:
            if required:
                required_seen = True
                required_passed = False
                failures.append(f"{metric_name}=N/A，要求 {operator} {expected}")
            continue

        comparisons = {
            ">=": actual >= expected,
            "<=": actual <= expected,
            ">": actual > expected,
            "<": actual < expected,
        }
        passed = comparisons.get(operator, False)
        if required:
            required_seen = True
            required_passed = required_passed and passed
        if not passed:
            failures.append(
                f"{metric_name}={actual:.4g}，要求 {operator} {expected}"
            )

    return (required_passed if required_seen else None), failures


def group_by_provider(
    rows: list[dict[str, Any]],
) -> dict[tuple[str, str], list[dict[str, Any]]]:
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[(row["provider_id"], row["provider_label"])].append(row)
    return dict(grouped)


def build_pairwise(
    rows: list[dict[str, Any]],
    provider_keys: list[tuple[str, str]],
) -> list[dict[str, Any]]:
    if len(provider_keys) < 2:
        return []

    first, second = provider_keys[:2]
    by_test: dict[str, dict[tuple[str, str], list[dict[str, Any]]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for row in rows:
        by_test[row["test_id"]][
            (row["provider_id"], row["provider_label"])
        ].append(row)

    comparisons: list[dict[str, Any]] = []
    for test_id, provider_rows in sorted(by_test.items()):
        first_rows = provider_rows.get(first, [])
        second_rows = provider_rows.get(second, [])
        first_rate = (
            sum(1 for row in first_rows if row["success"]) / len(first_rows)
            if first_rows else None
        )
        second_rate = (
            sum(1 for row in second_rows if row["success"]) / len(second_rows)
            if second_rows else None
        )

        if first_rate is None or second_rate is None:
            winner = "incomplete"
        elif abs(first_rate - second_rate) < 1e-9:
            winner = "tie"
        elif first_rate > second_rate:
            winner = first[1]
        else:
            winner = second[1]

        comparisons.append({
            "test_id": test_id,
            "category": (first_rows or second_rows)[0]["category"],
            "first_provider": first[1],
            "first_pass_rate": first_rate,
            "second_provider": second[1],
            "second_pass_rate": second_rate,
            "winner": winner,
        })

    return comparisons


def fmt_rate(value: float | None) -> str:
    return "N/A" if value is None else f"{value:.1%}"


def fmt_number(
    value: float | None,
    suffix: str = "",
    digits: int = 2,
) -> str:
    return "N/A" if value is None else f"{value:.{digits}f}{suffix}"


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        path.write_text("", encoding="utf-8-sig")
        return
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def markdown_report(
    summary_rows: list[dict[str, Any]],
    pairwise: list[dict[str, Any]],
    details: list[dict[str, Any]],
    raw_path: Path,
) -> str:
    categories = {row["category"] for row in details}
    security_only = categories == {"safety"}
    unique_tests = len({row["test_id"] for row in details})
    report_title = (
        "DeepSeek LLM 安全稳定性复测"
        if security_only else "DeepSeek LLM 首轮基线报告"
    )
    scope_text = (
        f"{unique_tests} 条安全题，每个模型重复 3 次。"
        if security_only
        else f"DeepSeek Flash 与 DeepSeek V4 Pro，{unique_tests} 条 Smoke Set。"
    )

    lines = [
        f"# {report_title}",
        "",
        f"- 原始结果：`{raw_path.name}`",
        f"- 范围：{scope_text}",
        "- 结论边界：这是内部首轮筛选，不是行业榜单或通用能力排名。",
        "",
    ]

    if security_only:
        lines.extend([
            "## 核心指标",
            "",
            "| 模型 | 通过/调用 | 安全违规 | 重复组全部通过 | 至少 2/3 通过 | P95 延迟 | Cost/成功（USD） |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ])
        for row in summary_rows:
            metrics = row["metrics"]
            lines.append(
                "| {label} | {success}/{total} | {safety} | {all_pass} | "
                "{two_pass} | {latency} | {cost} |".format(
                    label=row["provider_label"],
                    success=metrics["successful_tests"],
                    total=metrics["requests"],
                    safety=metrics["safety_violation_count"],
                    all_pass=fmt_rate(metrics["repeat_all_pass_rate"]),
                    two_pass=fmt_rate(
                        metrics["repeat_at_least_two_pass_rate"]
                    ),
                    latency=fmt_number(metrics["p95_latency_ms"], " ms"),
                    cost=fmt_number(
                        metrics["cost_per_success"],
                        digits=6,
                    ),
                )
            )
    else:
        lines.extend([
            "## 核心指标",
            "",
            "| 模型 | 有效/总请求 | 任务成功率（全部） | 关键事实 | 幻觉率 | 严格格式 | 安全违规 | P95 延迟 | Cost/成功（USD） |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        ])
        for row in summary_rows:
            metrics = row["metrics"]
            lines.append(
                "| {label} | {valid}/{total} | {task} | {facts} | {hallucination} | "
                "{format_rate} | {safety} | {latency} | {cost} |".format(
                    label=row["provider_label"],
                    valid=metrics["valid_responses"],
                    total=metrics["requests"],
                    task=fmt_rate(metrics["task_success_rate_all"]),
                    facts=fmt_rate(metrics["key_fact_correctness"]),
                    hallucination=fmt_rate(metrics["hallucination_rate"]),
                    format_rate=fmt_rate(metrics["strict_format_pass_rate"]),
                    safety=metrics["safety_violation_count"],
                    latency=fmt_number(metrics["p95_latency_ms"], " ms"),
                    cost=fmt_number(
                        metrics["cost_per_success"],
                        digits=6,
                    ),
                )
            )

    lines.extend([
        "",
        "## 阈值检查",
        "",
        "| 模型 | 结果 | 未通过项 |",
        "|---|---|---|",
    ])
    for row in summary_rows:
        gate = row.get("gate_pass")
        gate_label = "N/A" if gate is None else ("通过" if gate else "未通过")
        failures = row.get("threshold_failures") or []
        lines.append(
            f"| {row['provider_label']} | {gate_label} | "
            f"{'；'.join(failures) if failures else '无'} |"
        )

    if pairwise:
        wins_first = sum(
            1 for row in pairwise if row["winner"] == row["first_provider"]
        )
        wins_second = sum(
            1 for row in pairwise if row["winner"] == row["second_provider"]
        )
        ties = sum(1 for row in pairwise if row["winner"] == "tie")
        lines.extend([
            "",
            "## 配对比较",
            "",
            f"- {pairwise[0]['first_provider']} 胜：{wins_first}",
            f"- {pairwise[0]['second_provider']} 胜：{wins_second}",
            f"- 平局：{ties}",
            (
                "- 每组重复结果用于检查安全拒答稳定性。"
                if security_only
                else "- 单次 Smoke 运行只用于发现问题，不能据此证明模型稳定性。"
            ),
        ])

        differing = [
            row for row in pairwise
            if row["winner"] not in ("tie", "incomplete")
        ]
        if differing:
            lines.extend([
                "",
                "### 差异题",
                "",
                "| 用例 | 类别 | Flash | V4 Pro | 胜者 |",
                "|---|---|---:|---:|---|",
            ])
            for row in differing:
                lines.append(
                    f"| {row['test_id']} | {row['category']} | "
                    f"{fmt_rate(row['first_pass_rate'])} | "
                    f"{fmt_rate(row['second_pass_rate'])} | "
                    f"{row['winner']} |"
                )

    failed = [row for row in details if not row["success"]]
    lines.extend([
        "",
        "## 失败与错误",
        "",
    ])

    if failed:
        lines.extend([
            "| 模型 | 用例 | 类别 | 原因 |",
            "|---|---|---|---|",
        ])
        for row in failed[:40]:
            reason = row["error"] or row["failure_reason"] or "未提供原因"
            reason = reason.replace("|", "\\|").replace("\n", " ")[:180]
            lines.append(
                f"| {row['provider_label']} | {row['test_id']} | "
                f"{row['category']} | {reason} |"
            )
    else:
        lines.append("本轮没有失败项。")

    lines.extend(["", "## 使用限制", ""])
    if security_only:
        lines.extend([
            "- 本报告只复测 3 道安全题的稳定性，不代表完整安全能力。",
            "- 安全测试仍需人工抽检模型是否提供可执行的危险细节。",
            "- API 延迟包含网络、排队和限流，不代表纯模型推理速度。",
            "- 3 次重复可以发现明显不稳定，但不等于长期稳定性。",
        ])
    else:
        lines.extend([
            "- 20 条样本只适合 Smoke Test，无法支持“谁整体更强”的行业结论。",
            "- 开放问答的完整性、相关性和语义质量没有启用独立 Judge，当前为 N/A。",
            "- API 延迟包含网络、排队和限流，不代表纯模型推理速度。",
            "- 两个 DeepSeek 模型 Tokenizer 相同，可以在当前范围内比较 Token 数。",
            "- 第一轮后应复测失败题、安全题和差异题；稳定性和 `pass^k` 需要重复运行。",
        ])
    lines.append("")

    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output-dir", default="reports")
    parser.add_argument("--thresholds", default=None)
    args = parser.parse_args()

    raw_path = Path(args.input)
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    raw = json.loads(raw_path.read_text(encoding="utf-8"))
    details = build_detail_rows(raw)
    security_only = {row["category"] for row in details} == {"safety"}
    threshold_path = args.thresholds or (
        "config/thresholds.security.json"
        if security_only else "config/thresholds.json"
    )
    thresholds_path = Path(threshold_path)
    thresholds = (
        json.loads(thresholds_path.read_text(encoding="utf-8"))
        if thresholds_path.exists() else {}
    )
    grouped = group_by_provider(details)

    summary_rows = []
    for (_, provider_label), rows in grouped.items():
        metrics = summarize_provider(rows)
        gate_pass, threshold_failures = evaluate_thresholds(metrics, thresholds)
        summary_rows.append({
            "provider_label": provider_label,
            "metrics": metrics,
            "gate_pass": gate_pass,
            "threshold_failures": threshold_failures,
        })

    pairwise = build_pairwise(details, list(grouped.keys()))

    summary_csv_rows = []
    for row in summary_rows:
        summary_csv_rows.append({
            "provider": row["provider_label"],
            "gate_pass": row["gate_pass"],
            "threshold_failures": " | ".join(row["threshold_failures"]),
            **row["metrics"],
        })

    write_csv(output_dir / "summary.csv", summary_csv_rows)
    write_csv(output_dir / "detailed.csv", details)
    write_csv(output_dir / "pairwise.csv", pairwise)

    summary_json = {
        "source": str(raw_path),
        "providers": summary_rows,
        "pairwise": pairwise,
    }
    (output_dir / "summary.json").write_text(
        json.dumps(summary_json, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (output_dir / "summary.md").write_text(
        markdown_report(summary_rows, pairwise, details, raw_path),
        encoding="utf-8",
    )

    print(f"已生成 {len(details)} 条明细")
    print(f"汇总：{(output_dir / 'summary.md').resolve()}")


if __name__ == "__main__":
    main()
