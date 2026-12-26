"""Turn evaluation results into a Markdown report and two charts."""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from .evaluate import SILENT, flag_top

BLUE, ORANGE = "#257de0", "#f47230"
INK, MUTED, GRID = "#191919", "#666666", "#e4e4e4"

METRICS = [
    ("rules_precision", "Rules: flagged lines that are real problems"),
    ("rules_recall", "Rules: real problems that are flagged"),
    ("cause_accuracy", "Rules: caught problems given the right cause"),
    ("forest_precision", "Isolation forest, same number of flags: precision"),
    ("forest_recall", "Isolation forest, same number of flags: recall"),
    ("passed_forest_precision", "Passed lines, forest picks: real problems"),
    ("passed_history_precision", "Passed lines, history check picks: real problems"),
    ("passed_random_precision", "Passed lines, random picks: real problems (expected)"),
    ("passed_forest_recall", "Passed lines, forest picks: share of missed problems found"),
    ("passed_history_recall", "Passed lines, history check picks: share of missed problems found"),
]


def _table(headers: list[str], rows: list[list]) -> str:
    lines = [headers, ["---"] + ["---:"] * (len(headers) - 1), *rows]
    return "\n".join("| " + " | ".join(str(c) for c in line) + " |" for line in lines)


def by_cause(tests: pd.DataFrame) -> pd.DataFrame:
    """Share of each true cause that the rules flagged, and labelled correctly."""
    real = tests[tests.true_cause != ""]
    out = real.assign(
        flagged=real.rule_cause != "", right=real.rule_cause == real.true_cause
    ).groupby("true_cause").agg(lines=("flagged", "size"), flagged=("flagged", "mean"),
                                right=("right", "mean"))
    return out.sort_values(["flagged", "right"], ascending=False)


def silent_found(tests: pd.DataFrame, reviewed: dict[int, int]) -> pd.DataFrame:
    """Of the silent problems, the share each ranking puts in the reviewed set."""
    parts = []
    for seed, group in tests[tests.rule_cause == ""].groupby("seed"):
        picks = {n: flag_top(group[n].to_numpy(), reviewed[seed]) for n in ("forest", "history")}
        parts.append(group.assign(**picks))
    passed = pd.concat(parts)
    return passed[passed.true_cause.isin(SILENT)].groupby("true_cause").agg(
        lines=("forest", "size"), forest=("forest", "mean"), history=("history", "mean")
    )


def write_markdown(summary: pd.DataFrame, tests: pd.DataFrame, path: Path) -> None:
    metric_rows = []
    for key, text in METRICS:
        values = summary[key]
        spread = f"{values.min():.1%} to {values.max():.1%}"
        metric_rows.append([text, f"{values.mean():.1%}", spread])
    causes = [[name, int(r.lines), f"{r.flagged:.0%}", f"{r.right:.0%}"]
              for name, r in by_cause(tests).iterrows()]
    silent = silent_found(tests, dict(zip(summary.seed, summary.reviewed, strict=True)))
    silent_rows = [[name, int(r.lines), f"{r.forest:.0%}", f"{r.history:.0%}"]
                   for name, r in silent.iterrows()]
    totals = summary[["lines", "problem_lines", "flagged_by_rules", "missed_by_rules",
                      "reviewed"]].sum()
    path.write_text(
        f"""# Results

Written by `edi-match evaluate`. Seeds: {", ".join(map(str, summary.seed))}.
Held-out invoice lines: {totals.lines:,}, of which {totals.problem_lines:,} have a planted problem.
The rules flagged {totals.flagged_by_rules:,} lines and missed {totals.missed_by_rules:,} problems.
"Passed lines" are those the rules accepted; the top 2% ({totals.reviewed:,}) were reviewed.

{_table(["Measure", "Mean", "Range across seeds"], metric_rows)}

## Rules, by true cause

{_table(["True cause", "Lines", "Flagged", "Flagged with the right cause"], causes)}

## Silent problems found in the reviewed 2%

{_table(["True cause", "Missed by rules", "Isolation forest", "History check"], silent_rows)}
"""
    )


def _style(ax) -> None:
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.tick_params(colors=MUTED, length=0)
    ax.set_axisbelow(True)


def plot_causes(tests: pd.DataFrame, path: Path) -> None:
    data = by_cause(tests).iloc[::-1]
    fig, ax = plt.subplots(figsize=(8, 5.2), dpi=150)
    ax.barh(data.index, data.flagged * 100, height=0.55, color=BLUE)
    for y, value in enumerate(data.flagged):
        ax.text(value * 100 + 1, y, f"{value:.0%}", va="center", color=INK, fontsize=9)
    ax.set_xlim(0, 108)
    ax.set_xticks([])
    ax.set_title("Share of each problem type the matching rules flag", loc="left", color=INK,
                 fontsize=12, pad=12)
    _style(ax)
    ax.spines["bottom"].set_visible(False)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def plot_review(tests: pd.DataFrame, path: Path) -> None:
    """Share of missed problems found against share of passed lines reviewed."""
    shares = np.linspace(0, 0.2, 81)
    fig, ax = plt.subplots(figsize=(8, 4.6), dpi=150)
    for name, text, colour in [("forest", "Isolation forest", BLUE),
                               ("history", "History check", ORANGE)]:
        curves = []
        for _, group in tests[tests.rule_cause == ""].groupby("seed"):
            real = (group.true_cause != "").to_numpy()
            order = np.argsort(-group[name].to_numpy(), kind="stable")
            found = np.concatenate([[0], np.cumsum(real[order])]) / real.sum()
            curves.append(found[np.round(shares * len(group)).astype(int)])
        mean = np.mean(curves, axis=0) * 100
        ax.plot(shares * 100, mean, color=colour, linewidth=2, label=text)
        ax.annotate(f"{mean[-1]:.0f}%", (20, mean[-1]), xytext=(6, 0),
                    textcoords="offset points", va="center", color=INK, fontsize=9)
    ax.plot(shares * 100, shares * 100, color=MUTED, linewidth=1.5, dashes=(4, 3),
            label="Picking at random")
    ax.set_xlim(0, 21.5)
    ax.set_ylim(0, 100)
    ax.set_xticks([0, 5, 10, 15, 20], ["0%", "5%", "10%", "15%", "20%"])
    ax.set_yticks([0, 25, 50, 75, 100], ["0%", "25%", "50%", "75%", "100%"])
    ax.grid(axis="y", color=GRID, linewidth=1)
    ax.set_xlabel("Lines reviewed, as a share of lines the rules passed", color=MUTED)
    ax.set_title("Share of problems missed by the rules that a review would find", loc="left",
                 color=INK, fontsize=12, pad=12)
    ax.legend(frameon=False, loc="upper left", labelcolor=INK)
    _style(ax)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def write_report(summary: pd.DataFrame, tests: pd.DataFrame, folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    write_markdown(summary, tests, folder / "results.md")
    plot_causes(tests, folder / "rules_by_cause.png")
    plot_review(tests, folder / "review_curve.png")
