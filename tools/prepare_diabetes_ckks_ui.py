#!/usr/bin/env python3
"""Export a small CKKS DB from the *full* Diabetes pipeline without re-fitting.

The medical UI uses the full-data preprocessor; using separately fitted sample
vectors would invalidate sample CKKS versus full-DB plaintext comparisons.
Exports plaintext research vectors only to ignored BlindMatchCore/data/.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import shutil
import tempfile
from itertools import islice
from pathlib import Path


def sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_row(row: list[str], number: int) -> None:
    if len(row) != 64:
        raise ValueError(f"Vector row {number}: expected 64 columns, got {len(row)}")
    try:
        data = [float(v) for v in row]
    except ValueError as exc:
        raise ValueError(f"Vector row {number}: invalid number") from exc
    if not all(math.isfinite(v) for v in data) or abs(math.sqrt(math.fsum(v*v for v in data))-1) > 1e-6:
        raise ValueError(f"Vector row {number}: invalid/non-L2-normalized vector")


def export(pipeline: Path, destination: Path, count: int = 1004, force: bool = False) -> Path:
    pipeline, destination = pipeline.expanduser().resolve(), destination.expanduser().resolve()
    if not 1 <= count <= 8192:
        raise ValueError("--records must be 1..8192 (CKKS MVP single-session limit)")
    if pipeline == destination or pipeline in destination.parents:
        raise ValueError("Output cannot be inside the source pipeline folder")
    meta_path = pipeline / "metadata.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    if meta.get("dataset") != "diabetes" or meta.get("padded_dimension") != 64:
        raise ValueError("Expected full Diabetes 64D pipeline artifacts")
    if int(meta.get("registered_records", 0)) < count:
        raise ValueError("Full database contains fewer than requested sample records")
    vector_file = pipeline / "database_vectors.csv"
    id_file = pipeline / "database_ids.csv"
    query_file = pipeline / "query_vectors.csv"
    fitted = pipeline / "preprocessor.joblib"
    for file in (vector_file, id_file, query_file, fitted):
        if not file.is_file():
            raise FileNotFoundError(file)
    if destination.exists() and any(destination.iterdir()) and not force:
        raise FileExistsError(f"{destination} already contains a sample. Use --force to regenerate; then run CKKS setup again")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="ckks-diabetes-export-", dir=destination.parent) as tmp:
        tmpdir = Path(tmp)
        with vector_file.open(newline="", encoding="utf-8") as src, (tmpdir / "database.csv").open("w", newline="", encoding="utf-8") as out:
            reader, writer = csv.reader(src), csv.writer(out)
            rows = list(islice(reader, count))
            if len(rows) != count:
                raise ValueError("Source vector CSV has too few rows")
            for i, row in enumerate(rows, 1):
                validate_row(row, i)
                writer.writerow(row)
        with id_file.open(newline="", encoding="utf-8") as src:
            reader = csv.DictReader(src)
            if "record_id" not in (reader.fieldnames or []):
                raise ValueError("database_ids.csv has no record_id column")
            ids = [r["record_id"] for r in islice(reader, count)]
        if len(ids) != count or not all(ids) or len(set(ids)) != count:
            raise ValueError("Source DB ID count/uniqueness mismatch")
        (tmpdir / "ids.txt").write_text("\n".join(ids) + "\n", encoding="utf-8")
        with query_file.open(newline="", encoding="utf-8") as src:
            row = next(csv.reader(src), None)
        if row is None:
            raise ValueError("query_vectors.csv is empty")
        validate_row(row, 1)
        with (tmpdir / "query.csv").open("w", newline="", encoding="utf-8") as out:
            csv.writer(out).writerow(row)
        src_stat = vector_file.stat()
        manifest = {
            "dataset": "diabetes", "dimension": 64, "sample_records": count,
            "source_preprocessor_sha256": sha(fitted), "source_metadata_sha256": sha(meta_path),
            "source_database_size": src_stat.st_size,
            "source_database_mtime_ns": src_stat.st_mtime_ns,
            "sample_database_sha256": sha(tmpdir / "database.csv"),
            "sample_ids_sha256": sha(tmpdir / "ids.txt"),
            "sample_kind": "first N records from full preprocessing; NOT separately fitted",
        }
        (tmpdir / "ui_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        destination.mkdir(parents=True, exist_ok=True)
        for name in ("database.csv", "ids.txt", "query.csv", "ui_manifest.json"):
            os.replace(tmpdir / name, destination / name)
    print(f"Exported {count:,} x 64D Diabetes CKKS sample to {destination}")
    print("IMPORTANT: run ckks-client setup AFTER this export; do not use old client session")
    return destination


def main() -> None:
    parser = argparse.ArgumentParser(description="Export same-preprocessor Diabetes CKKS UI sample")
    parser.add_argument("--pipeline-dir", type=Path, default=Path.home() / "CyperCare/preprocessing/data/processed/diabetes")
    parser.add_argument("--core-dir", type=Path, default=Path.home() / "CyperCare/BlindMatchCore")
    parser.add_argument("--records", type=int, default=1004)
    parser.add_argument("--force", action="store_true", help="Overwrite sample files; requires re-enrolling CKKS session")
    args = parser.parse_args()
    try:
        export(args.pipeline_dir, args.core_dir / "data/diabetes/ui-sample-64", args.records, args.force)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
