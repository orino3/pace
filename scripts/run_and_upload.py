#!/usr/bin/env python
"""
Utility entrypoint for Cloud Run deployments.

1. Runs the pipeline via `python -m src.main`.
2. Archives the configured output directory into a ZIP.
3. Uploads the archive to a destination inside a GCS bucket.
"""

from __future__ import annotations

import datetime as dt
import logging
import os
import shlex
import shutil
import subprocess
import tempfile
from pathlib import Path

from google.cloud import storage
from dotenv import load_dotenv


# Load .env once so local/Cloud Run parity is easy.
load_dotenv(override=False)

logger = logging.getLogger("cloud_run_runner")
logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)


OUTPUT_DIR = Path(os.getenv("OUTPUT_DIR", "/app/output")).resolve()
PIPELINE_ARGS = os.getenv("PIPELINE_ARGS", "")
ARCHIVE_PREFIX = os.getenv("OUTPUT_ARCHIVE_PREFIX", "lawsuit_output")
GCS_BUCKET = os.getenv("GCS_BUCKET")
# Optional manual override; otherwise we derive from the current run date.
GCS_PATH = os.getenv("GCS_PATH")


def _run_pipeline() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    cmd = ["python", "-m", "src.main", "--output-dir", str(OUTPUT_DIR)]
    if PIPELINE_ARGS:
        cmd.extend(shlex.split(PIPELINE_ARGS))
    logger.info("Running pipeline command: %s", " ".join(cmd))
    subprocess.run(cmd, check=True)


def _build_archive() -> Path:
    timestamp = dt.datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
    archive_stem = f"{ARCHIVE_PREFIX}_{timestamp}"
    temp_dir = Path(tempfile.gettempdir())
    archive_base = temp_dir / archive_stem
    logger.info("Creating archive %s.zip from %s", archive_base, OUTPUT_DIR)
    archive_file = shutil.make_archive(
        base_name=str(archive_base),
        format="zip",
        root_dir=OUTPUT_DIR,
    )
    return Path(archive_file)


def _upload_to_gcs(archive_path: Path) -> str:
    if not GCS_BUCKET:
        raise RuntimeError("GCS_BUCKET environment variable must be set.")

    if GCS_PATH:
        destination = GCS_PATH
    else:
        today = dt.datetime.utcnow().date()
        destination = f"{today:%Y/%m/%d}/{archive_path.name}"

    client = storage.Client()
    bucket = client.bucket(GCS_BUCKET)
    blob = bucket.blob(destination)
    logger.info("Uploading %s to gs://%s/%s", archive_path, GCS_BUCKET, destination)
    blob.upload_from_filename(str(archive_path))
    return destination


def main() -> None:
    try:
        _run_pipeline()
        archive_path = _build_archive()
        gcs_destination = _upload_to_gcs(archive_path)
        logger.info("Upload complete: gs://%s/%s", GCS_BUCKET, gcs_destination)
    except subprocess.CalledProcessError as exc:
        logger.error("Pipeline failed (exit code %s).", exc.returncode)
        raise
    except Exception:  # pragma: no cover - entrypoint safeguard
        logger.exception("Cloud Run entrypoint failed.")
        raise


if __name__ == "__main__":
    main()

