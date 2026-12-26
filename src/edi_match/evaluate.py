"""Measure the rules and the models against the planted causes.

Data is split by invoice date: the model learns from the first eight months and
everything is scored on the rest. Ground truth is used for scoring only.
"""

import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

from .generate import generate
from .load import connect, load_folder, match
from .model import build_features, forest_score, history_score
from .rules import label

SPLIT = "2024-09-01"
REVIEW_SHARE = 0.02  # share of rule-passed lines a person has time to check
# Causes that leave the documents in agreement, within tolerance.
SILENT = ["PO_QTY_ENTRY", "PO_PRICE_ENTRY", "SMALL_OVERCHARGE"]


def flag_top(score: np.ndarray, n: int) -> np.ndarray:
    flags = np.zeros(len(score), dtype=bool)
    flags[np.argsort(-score, kind="stable")[:n]] = True
    return flags


def precision_recall(flags: np.ndarray, truth: np.ndarray) -> tuple[float, float]:
    hits = (flags & truth).sum()
    return hits / max(flags.sum(), 1), hits / max(truth.sum(), 1)


def score_folder(folder: Path) -> pd.DataFrame:
    """Return the held-out invoice lines with truth, rule label and both scores."""
    db = connect()
    load_folder(db, folder)
    matched = match(db)
    features = build_features(db, matched)
    db.close()
    truth = pd.read_csv(folder / "ground_truth.csv", keep_default_na=False)
    lines = matched.merge(truth, on=["invoice_no", "line_no"], how="left", validate="1:1")
    if lines.true_cause.isna().any():
        raise ValueError("some invoice lines have no ground truth")
    lines["rule_cause"] = label(matched)

    early = lines.invoice_date < SPLIT
    # The forest learns "normal" from lines the rules accept, which needs no labels.
    train = features[early & (lines.rule_cause == "")]
    test = lines[~early].copy()
    test["forest"] = forest_score(train, features[~early])
    test["history"] = history_score(train, features[~early])
    return test.reset_index(drop=True)


def summarise(test: pd.DataFrame) -> dict[str, float]:
    """Headline numbers for one held-out set."""
    problem = (test.true_cause != "").to_numpy()
    flagged = (test.rule_cause != "").to_numpy()
    out = {"lines": len(test), "problem_lines": problem.sum(), "flagged_by_rules": flagged.sum()}
    out["rules_precision"], out["rules_recall"] = precision_recall(flagged, problem)
    same_budget = flag_top(test.forest.to_numpy(), flagged.sum())
    out["forest_precision"], out["forest_recall"] = precision_recall(same_budget, problem)
    caught = test[flagged & problem]
    out["cause_accuracy"] = (caught.rule_cause == caught.true_cause).mean()

    passed = test[~flagged]
    missed = (passed.true_cause != "").to_numpy()
    n_review = round(REVIEW_SHARE * len(passed))
    out.update(passed_lines=len(passed), missed_by_rules=missed.sum(), reviewed=n_review)
    for name in ("forest", "history"):
        flags = flag_top(passed[name].to_numpy(), n_review)
        precision, recall = precision_recall(flags, missed)
        out[f"passed_{name}_precision"], out[f"passed_{name}_recall"] = precision, recall
    out["passed_random_precision"] = missed.mean()
    return out


def run(seeds: list[int], n_orders: int = 2500) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Generate, match and score one dataset per seed."""
    summaries, tests = [], []
    for seed in seeds:
        with tempfile.TemporaryDirectory() as folder:
            generate(Path(folder), seed=seed, n_orders=n_orders)
            test = score_folder(Path(folder))
        summaries.append({"seed": seed, **summarise(test)})
        tests.append(test.assign(seed=seed))
    return pd.DataFrame(summaries), pd.concat(tests, ignore_index=True)
