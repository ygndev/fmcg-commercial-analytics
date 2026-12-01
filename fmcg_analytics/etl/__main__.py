"""Load the source extract into the warehouse as one batch.

    python -m fmcg_analytics.etl --source data/source [--replace]

The connection comes from FMCG_DATABASE_URL (a libpq connection string or
URL) or, when it is unset, from the standard PG* environment variables.
"""

import argparse
import logging
import os
import sys
from pathlib import Path

from .pipeline import LoadRefused, run


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m fmcg_analytics.etl",
                                     description="Load the source extract as one batch.")
    parser.add_argument("--source", type=Path, default=Path("data/source"))
    parser.add_argument("--replace", action="store_true",
                        help="replace the snapshot currently in the warehouse")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")

    try:
        outcome = run(args.source, os.environ.get("FMCG_DATABASE_URL", ""), args.replace)
    except LoadRefused as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    if outcome.status == "already_loaded":
        print(f"this input is already loaded as batch {outcome.batch_id}; nothing to do")
        return 0

    print(f"batch {outcome.batch_id} succeeded in {outcome.seconds:.1f} s")
    print(f"{'file':<28}{'received':>10}{'accepted':>10}{'rejected':>10}{'duplicate':>10}{'unknown ref':>12}")
    for name, c in outcome.files.items():
        print(f"{name:<28}{c['rows_received']:>10}{c['rows_accepted']:>10}{c['rows_rejected']:>10}"
              f"{c['rows_duplicate']:>10}{c['rows_unknown_reference']:>12}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
