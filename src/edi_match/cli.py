"""Command line: generate data, match a folder of .edi files, or evaluate."""

import argparse
from pathlib import Path

from .evaluate import run
from .generate import generate
from .load import connect, load_folder, match
from .report import write_report
from .rules import label


def _match(folder: Path, database: Path, out: Path) -> None:
    database.unlink(missing_ok=True)
    db = connect(database)
    n_files = load_folder(db, folder)
    lines = match(db)
    lines["root_cause"] = label(lines)
    lines[["invoice_no", "line_no", "root_cause"]].to_sql(
        "root_causes", db, index=False, if_exists="replace"
    )
    db.commit()
    rejected = db.execute("SELECT COUNT(*) FROM rejections").fetchone()[0]
    db.close()

    mismatches = lines[lines.root_cause != ""]
    out.parent.mkdir(parents=True, exist_ok=True)
    mismatches.to_csv(out, index=False)
    print(f"{n_files} files, {rejected} documents rejected")
    print(f"{len(lines)} invoice lines, {len(mismatches)} mismatched")
    if len(mismatches):
        print(mismatches.root_cause.value_counts().to_string())
    print(f"Mismatches written to {out}, database to {database}")


def main() -> None:
    parser = argparse.ArgumentParser(prog="edi-match", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    gen = commands.add_parser("generate", help="write synthetic .edi files")
    gen.add_argument("folder", type=Path)
    gen.add_argument("--orders", type=int, default=2500)
    gen.add_argument("--suppliers", type=int, default=12)
    gen.add_argument("--seed", type=int, default=1)

    mat = commands.add_parser("match", help="load a folder of .edi files and find mismatches")
    mat.add_argument("folder", type=Path)
    mat.add_argument("--db", type=Path, default=Path("edi.db"))
    mat.add_argument("--out", type=Path, default=Path("mismatches.csv"))

    ev = commands.add_parser("evaluate", help="score rules and models on fresh datasets")
    ev.add_argument("--seeds", type=int, nargs="+", default=[101, 102, 103, 104, 105])
    ev.add_argument("--orders", type=int, default=2500)
    ev.add_argument("--out", type=Path, default=Path("reports"))

    args = parser.parse_args()
    if args.command == "generate":
        generate(args.folder, args.seed, args.orders, args.suppliers)
        print(f"Wrote {len(list(args.folder.glob('*.edi')))} files to {args.folder}")
    elif args.command == "match":
        _match(args.folder, args.db, args.out)
    else:
        summary, tests = run(args.seeds, args.orders)
        write_report(summary, tests, args.out)
        print(f"Wrote results to {args.out}")


if __name__ == "__main__":
    main()
