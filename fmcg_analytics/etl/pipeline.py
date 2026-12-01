"""One batch = one full snapshot of the source extract.

The batch row is committed first, so a failure can be recorded. Staging,
validation results, warehouse rows and audit rows are written in one
transaction: either the whole snapshot becomes visible together with the
batch status 'succeeded', or nothing changes and the batch is marked failed.
"""

import csv
import hashlib
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd
import psycopg

from . import load
from .validation import (
    extract_period, validate_control_totals, validate_inventory, validate_masters,
    validate_sales, validate_targets,
)

log = logging.getLogger(__name__)

# Arbitrary number naming the advisory lock that allows one load at a time.
LOCK_ID = 7_340_212


class LoadRefused(Exception):
    """The load did not start; nothing was written."""


@dataclass
class Outcome:
    batch_id: int
    status: str  # 'succeeded' or 'already_loaded'
    seconds: float
    files: dict[str, dict[str, int]] = field(default_factory=dict)


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def input_fingerprint(source_dir: Path, names) -> tuple[dict[str, str], str]:
    """Hash every expected file; a missing file hashes as 'missing'."""
    hashes = {}
    for name in sorted(names):
        path = source_dir / name
        hashes[name] = file_sha256(path) if path.is_file() else "missing"
    combined = "".join(f"{name}:{sha}\n" for name, sha in hashes.items())
    return hashes, hashlib.sha256(combined.encode()).hexdigest()


def read_source(source_dir: Path, expected: dict[str, list[str]]) -> dict[str, pd.DataFrame]:
    """Read every expected file as text after checking its header.

    Empty fields stay empty strings. A structurally broken file (missing,
    wrong header, rows with too few or too many fields) fails the batch.
    """
    missing = [name for name in expected if not (source_dir / name).is_file()]
    if missing:
        raise FileNotFoundError(f"missing source files in {source_dir}: {', '.join(missing)}")
    frames = {}
    for name, columns in expected.items():
        path = source_dir / name
        with path.open(newline="", encoding="utf-8") as f:
            rows = csv.reader(f)
            header = next(rows, [])
            if header != columns:
                raise ValueError(f"{name}: header {header} does not match expected columns {columns}")
            # pandas pads short rows silently, so field counts are checked here.
            for number, row in enumerate(rows, start=1):
                if len(row) != len(columns):
                    raise ValueError(f"{name}: data row {number} has {len(row)} fields, "
                                     f"expected {len(columns)}")
        frame = pd.read_csv(path, dtype=str, keep_default_na=False, na_filter=False)
        frame.insert(0, "source_row_number", np.arange(1, len(frame) + 1))
        frames[name] = frame
    return frames


def run(source_dir: Path, conninfo: str = "", replace: bool = False) -> Outcome:
    """Load `source_dir` as a new batch.

    Without `replace`, the warehouse must be empty; loading the input that is
    already loaded returns 'already_loaded' without writing anything.
    """
    started = time.perf_counter()
    with psycopg.connect(conninfo) as conn:
        if not conn.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_ID,)).fetchone()[0]:
            raise LoadRefused("another load is running")
        # A batch left 'running' by a killed process can no longer finish.
        conn.execute(
            "UPDATE warehouse.load_batch SET status = 'failed', finished_at = clock_timestamp(), "
            "error_message = 'abandoned: the load process ended before finishing' "
            "WHERE status = 'running'"
        )
        with conn.cursor() as cur:
            expected = load.staging_columns(cur)
            hashes, fingerprint = input_fingerprint(source_dir, expected)
            cur.execute(
                "SELECT batch_id, input_sha256 FROM warehouse.load_batch "
                "WHERE status = 'succeeded' ORDER BY batch_id DESC LIMIT 1"
            )
            current = cur.fetchone()
            empty = load.warehouse_is_empty(cur)
        conn.commit()

        if not replace:
            if current and current[1] == fingerprint:
                return Outcome(current[0], "already_loaded", time.perf_counter() - started)
            if current or not empty:
                holder = f"batch {current[0]}" if current else "data without a successful batch"
                raise LoadRefused(f"the warehouse already holds {holder}; "
                                  "use --replace to replace it with this input")

        batch_id = conn.execute(
            "INSERT INTO warehouse.load_batch (input_sha256) VALUES (%s) RETURNING batch_id",
            (fingerprint,),
        ).fetchone()[0]
        conn.commit()
        log.info("batch %s started", batch_id)
        try:
            with conn.transaction(), conn.cursor() as cur:
                files = _load_batch(cur, batch_id, source_dir, expected, hashes, replace)
                cur.execute(
                    "UPDATE warehouse.load_batch SET status = 'succeeded', "
                    "finished_at = clock_timestamp() WHERE batch_id = %s",
                    (batch_id,),
                )
        except Exception as exc:
            # Everything written for the batch was rolled back; keep why.
            conn.execute(
                "UPDATE warehouse.load_batch SET status = 'failed', finished_at = clock_timestamp(), "
                "error_message = %s WHERE batch_id = %s",
                (f"{type(exc).__name__}: {exc}", batch_id),
            )
            conn.commit()
            raise
    return Outcome(batch_id, "succeeded", time.perf_counter() - started, files)


def _load_batch(cur, batch_id, source_dir, expected, hashes, replace):
    frames = read_source(source_dir, expected)
    cur.execute("SELECT min(full_date), max(full_date) FROM warehouse.dim_date")
    calendar = tuple(np.datetime64(d, "D") for d in cur.fetchone())

    step = time.perf_counter()
    if replace:
        load.clear_warehouse(cur)
    load.clear_staging(cur, expected)
    for name, frame in frames.items():
        load.stage_file(cur, batch_id, name, frame, expected[name])
    log.info("staged %d rows in %.1f s", sum(map(len, frames.values())), time.perf_counter() - step)

    step = time.perf_counter()
    results, lookups = validate_masters(frames)
    results["sales_control_totals.csv"] = validate_control_totals(frames["sales_control_totals.csv"])
    period = extract_period(results["sales_control_totals.csv"][0], calendar)
    results["sales_lines.csv"] = validate_sales(frames["sales_lines.csv"], lookups, period)
    results["inventory_snapshots.csv"] = validate_inventory(
        frames["inventory_snapshots.csv"], lookups, period)
    results["sales_targets.csv"] = validate_targets(frames["sales_targets.csv"], lookups, calendar)
    del frames
    log.info("validated in %.1f s (period %s to %s)", time.perf_counter() - step, *period)

    def accepted(name):
        checked = results[name][0]
        return checked[checked["disposition"] == "accepted"]

    step = time.perf_counter()
    load.load_dimensions(cur, lookups)
    load.load_standard_costs(cur, batch_id, lookups["costs"])
    load.load_sales(cur, batch_id, accepted("sales_lines.csv"))
    load.load_inventory(cur, batch_id, accepted("inventory_snapshots.csv"))
    load.load_targets(cur, batch_id, accepted("sales_targets.csv"))
    files = {name: load.record_file(cur, batch_id, name, hashes[name], *results[name])
             for name in expected}
    load.record_sales_reconciliation(cur, batch_id, results["sales_lines.csv"][0],
                                     results["sales_control_totals.csv"][0])
    # Check the deferred credit note references before the batch is marked succeeded.
    cur.execute("SET CONSTRAINTS ALL IMMEDIATE")
    log.info("loaded warehouse in %.1f s", time.perf_counter() - step)
    return files
