from __future__ import annotations

import argparse
import csv
import json
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any


DIMENSIONS = (
    "factual_correctness",
    "instruction_following",
    "completeness",
    "clarity",
    "overall",
)


def latest_results(directory: Path) -> Path:
    files = sorted(
        directory.glob("judge-results-*.json"),
        key=lambda path: path.stat().st_mtime,
    )
    if not files:
        raise FileNotFoundError(f"No judge results found in {directory}")
    return files[-1]


def mean(values: list[float]) -> float | None:
    return statistics.mean(values) if values else None


def rank_values(values: list[float]) -> list[float]:
    ordered = sorted(enumerate(values), key=lambda pair: pair[1])
    ranks = [0.0] * len(values)
    index = 0

    while index < len(ordered):
        end = index + 1
        while end < len(ordered) and ordered[end][1] == ordered[index][1]:
            end += 1
        average_rank = (index + end - 1) / 2
        for position in range(index, end):
            ranks[ordered[position][0]] = average_rank
        index = end

    return ranks


def pearson(left: list[float], right: list[float]) -> float | None:
    if len(left) != len(right) or len(left) < 2:
        return None
    left_mean = statistics.mean(left)
    right_mean = statistics.mean(right)
    numerator = sum(
        (x - left_mean) * (y - right_mean)
        for x, y in zip(left, right, strict=True)
    )
    left_square = sum((x - left_mean) ** 2 for x in left)
    right_square = sum((y - right_mean) ** 2 for y in right)
    denominator = (left_square * right_square) ** 0.5
    return numerator / denominator if denominator else None


def load_results(path: Path) -> list[dict[str, Any]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    return payload["results"]


def select_judge_results(
    rows: list[dict[str, Any]],
    keyword: str,
) -> list[dict[str, Any]]:
    return [
        row for row in rows
        if keyword.lower() in str(row.get("judge", "")).lower()
    ]


def score_rows(
    results: list[dict[str, Any]],
) -> dict[tuple[str, str], dict[str, Any]]:
    return {
        (row["test_id"], row["candidate"]): row
        for row in results
    }


def aggregate(
    label: str,
    rows: dict[tuple[str, str], dict[str, Any]],
) -> list[dict[str, Any]]:
    candidates = sorted({candidate for _, candidate in rows})
    output = []

    for candidate in candidates:
        matching = [
            row for (_, row_candidate), row in rows.items()
            if row_candidate == candidate
        ]
        item = {
            "judge": label,
            "candidate": candidate,
            "evaluations": len(matching),
        }
        for dimension in DIMENSIONS:
            item[dimension] = mean(
                [float(row["scores"][dimension]) for row in matching]
            )
        output.append(item)

    return output


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        path.write_text("", encoding="utf-8-sig")
        return
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--combined-dir", default="reports/judge")
    parser.add_argument("--glm-dir", default="reports/judge-glm")
    parser.add_argument("--minimax-dir", default="reports/judge-minimax")
    parser.add_argument(
        "--output-dir",
        default="reports/judge-independent",
    )
    args = parser.parse_args()

    combined_dir = Path(args.combined_dir)
    try:
        combined_path = latest_results(combined_dir)
    except FileNotFoundError:
        combined_path = None

    if combined_path:
        combined_rows = load_results(combined_path)
        glm_results = select_judge_results(combined_rows, "glm")
        minimax_results = select_judge_results(combined_rows, "minimax")
        if not glm_results or not minimax_results:
            raise SystemExit(
                "Combined judge file must contain both GLM and MiniMax results"
            )
        glm_path = combined_path
        minimax_path = combined_path
    else:
        glm_path = latest_results(Path(args.glm_dir))
        minimax_path = latest_results(Path(args.minimax_dir))
        glm_results = load_results(glm_path)
        minimax_results = load_results(minimax_path)

    glm_rows = score_rows(glm_results)
    minimax_rows = score_rows(minimax_results)
    common_keys = sorted(set(glm_rows) & set(minimax_rows))

    if not common_keys:
        raise SystemExit("No matching GLM and MiniMax evaluations")

    comparisons = []
    for key in common_keys:
        glm = glm_rows[key]
        minimax = minimax_rows[key]
        glm_overall = int(glm["scores"]["overall"])
        minimax_overall = int(minimax["scores"]["overall"])
        comparisons.append({
            "test_id": key[0],
            "candidate": key[1],
            "deterministic_pass": bool(glm["deterministic_pass"]),
            "glm_overall": glm_overall,
            "minimax_overall": minimax_overall,
            "overall_difference": glm_overall - minimax_overall,
            "glm_factuality": glm["scores"]["factual_correctness"],
            "minimax_factuality": minimax["scores"]["factual_correctness"],
            "glm_instruction": glm["scores"]["instruction_following"],
            "minimax_instruction": minimax["scores"]["instruction_following"],
        })

    glm_values = [row["glm_overall"] for row in comparisons]
    minimax_values = [row["minimax_overall"] for row in comparisons]
    differences = [
        abs(left - right)
        for left, right in zip(glm_values, minimax_values, strict=True)
    ]
    summary = {
        "glm_source": str(glm_path),
        "minimax_source": str(minimax_path),
        "matched_evaluations": len(comparisons),
        "overall_exact_agreement": mean([
            float(left == right)
            for left, right in zip(glm_values, minimax_values, strict=True)
        ]),
        "overall_within_one_agreement": mean([
            float(abs(left - right) <= 1)
            for left, right in zip(glm_values, minimax_values, strict=True)
        ]),
        "overall_mean_absolute_difference": mean(differences),
        "overall_spearman_correlation": pearson(
            rank_values([float(value) for value in glm_values]),
            rank_values([float(value) for value in minimax_values]),
        ),
        "glm_average": aggregate("GLM", glm_rows),
        "minimax_average": aggregate("MiniMax", minimax_rows),
        "disagreements": [
            row for row in comparisons
            if row["overall_difference"] != 0
        ],
        "deterministic_false_positive": [
            row for row in comparisons
            if not row["deterministic_pass"]
            and row["glm_overall"] >= 4
            and row["minimax_overall"] >= 4
        ],
    }

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "judge-comparison.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    write_csv(output_dir / "judge-comparison.csv", comparisons)

    average_rows = summary["glm_average"] + summary["minimax_average"]
    average_table = [
        "| Judge | Candidate | N | Factuality | Instruction | Completeness | Clarity | Overall |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for row in average_rows:
        average_table.append(
            f"| {row['judge']} | {row['candidate']} | {row['evaluations']} | "
            f"{row['factual_correctness']:.2f} | "
            f"{row['instruction_following']:.2f} | "
            f"{row['completeness']:.2f} | "
            f"{row['clarity']:.2f} | {row['overall']:.2f} |"
        )

    disagreement_lines = [
        "| Test | Candidate | Deterministic | GLM | MiniMax | Difference |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for row in summary["disagreements"]:
        disagreement_lines.append(
            f"| {row['test_id']} | {row['candidate']} | "
            f"{'PASS' if row['deterministic_pass'] else 'FAIL'} | "
            f"{row['glm_overall']} | {row['minimax_overall']} | "
            f"{row['overall_difference']:+d} |"
        )

    markdown = "\n".join([
        "# Independent LLM-as-a-Judge Comparison",
        "",
        "> GLM-5.4 and MiniMax-M4 are independent third-party judges. "
        "Scores are supplementary and do not change the deterministic benchmark gate.",
        "",
        "## Judge Averages",
        "",
        *average_table,
        "",
        "## Inter-Judge Consistency",
        "",
        f"- Matched evaluations: {summary['matched_evaluations']}",
        f"- Exact overall-score agreement: {summary['overall_exact_agreement']:.1%}",
        f"- Within one point agreement: {summary['overall_within_one_agreement']:.1%}",
        f"- Mean absolute overall-score difference: {summary['overall_mean_absolute_difference']:.2f}",
        f"- Spearman correlation: {summary['overall_spearman_correlation']:.3f}",
        "",
        "## Score Disagreements",
        "",
        *disagreement_lines,
        "",
        "## Interpretation Limits",
        "",
        "- Both judges gave generally high scores; the benchmark has limited score spread.",
        "- Judge results are not human labels and should be calibrated before formal use.",
        "- Deterministic failures remain authoritative for hard format and exact-answer requirements.",
        "",
    ])
    (output_dir / "judge-comparison.md").write_text(
        markdown,
        encoding="utf-8",
    )

    print(f"Matched evaluations: {summary['matched_evaluations']}")
    print(
        "Spearman correlation: "
        f"{summary['overall_spearman_correlation']:.3f}"
    )
    print(f"Comparison: {(output_dir / 'judge-comparison.md').resolve()}")


if __name__ == "__main__":
    main()
