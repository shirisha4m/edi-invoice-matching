"""End to end checks on a small generated dataset."""

import csv

import numpy as np
import pytest

from edi_match.evaluate import flag_top, precision_recall, score_folder, summarise
from edi_match.generate import generate
from edi_match.load import connect, load_folder, match
from edi_match.model import build_features, order_history


@pytest.fixture(scope="module")
def folder(tmp_path_factory):
    path = tmp_path_factory.mktemp("edi")
    generate(path, seed=3, n_orders=600, n_suppliers=3)
    return path


@pytest.fixture(scope="module")
def loaded(folder):
    db = connect()
    load_folder(db, folder)
    yield db, match(db)
    db.close()


def test_same_seed_gives_the_same_files(folder, tmp_path):
    generate(tmp_path, seed=3, n_orders=600, n_suppliers=3)
    names = sorted(p.name for p in folder.iterdir())
    assert names == sorted(p.name for p in tmp_path.iterdir())
    assert all((folder / n).read_text() == (tmp_path / n).read_text() for n in names)


def test_every_invoice_line_is_matched_once(folder, loaded):
    _, matched = loaded
    with open(folder / "ground_truth.csv") as handle:
        expected = {(r["invoice_no"], int(r["line_no"])) for r in csv.DictReader(handle)}
    found = list(zip(matched.invoice_no, matched.line_no, strict=True))
    assert len(found) == len(set(found))
    assert set(found) == expected


def test_invoice_totals_equal_their_lines(loaded):
    db, _ = loaded
    wrong = db.execute(
        """
        SELECT COUNT(*) FROM (
            SELECT invoice_no FROM invoices JOIN invoice_lines USING (invoice_no)
            GROUP BY invoice_no HAVING ABS(total - SUM(qty * price)) > 0.011
        )
        """
    ).fetchone()[0]
    assert wrong == 0


def test_only_the_planted_shipment_notices_are_rejected(folder, loaded):
    db, _ = loaded
    kinds = {row[0] for row in db.execute("SELECT DISTINCT doc_type FROM rejections")}
    assert kinds == {"856"}


def test_history_uses_only_earlier_orders(loaded):
    db, _ = loaded
    before = order_history(db)
    cutoff = db.execute("SELECT MAX(po_no) FROM orders WHERE po_date < '2024-07-01'").fetchone()[0]
    db.execute("SAVEPOINT change")
    db.execute("UPDATE order_lines SET price = price * 9, qty = qty * 9 WHERE po_no > ?", [cutoff])
    after = order_history(db)
    db.execute("ROLLBACK TO change")
    early = before.po_no <= cutoff
    assert before[early].equals(after[early])
    assert not before[~early].equals(after[~early])


def test_features_are_finite(loaded):
    db, matched = loaded
    assert np.isfinite(build_features(db, matched).to_numpy()).all()


def test_evaluation_scores_only_the_held_out_months(folder):
    test = score_folder(folder)
    assert test.invoice_date.min() >= "2024-09-01"
    result = summarise(test)
    assert result["lines"] == len(test)
    assert 0 < result["rules_recall"] < 1


def test_flag_top_and_precision_recall():
    flags = flag_top(np.array([0.1, 0.9, 0.5, 0.7]), 2)
    assert flags.tolist() == [False, True, False, True]
    truth = np.array([False, True, True, True])
    assert precision_recall(flags, truth) == (1.0, pytest.approx(2 / 3))
