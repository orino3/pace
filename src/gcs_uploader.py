"""
Simple utility for uploading files to Google Cloud Storage.
"""

import logging
from pathlib import Path
from typing import Optional

from google.cloud import storage
from google.cloud.exceptions import Conflict

logger = logging.getLogger(__name__)


def upload_file_to_gcs(
    file_path: str | Path,
    bucket_name: str,
    destination_name: Optional[str] = None,
) -> str:
    """
    Upload a file to a GCS bucket.
    
    If the bucket doesn't exist, it will be created automatically.

    Args:
        file_path: Path to the local file to upload.
        bucket_name: Name of the GCS bucket (without gs:// prefix).
        destination_name: Optional destination path/name in the bucket.
                          If not provided, uses the file's name.

    Returns:
        The GCS path of the uploaded file (gs://bucket/path).

    Raises:
        FileNotFoundError: If the local file doesn't exist.
        RuntimeError: If the upload fails.
    """
    file_path = Path(file_path)
    
    if not file_path.exists():
        raise FileNotFoundError(f"File not found: {file_path}")
    
    if destination_name is None:
        destination_name = file_path.name
    
    client = storage.Client()
    bucket = client.bucket(bucket_name)
    
    # Check if bucket exists, create if it doesn't
    if not bucket.exists():
        logger.info(f"Bucket '{bucket_name}' does not exist. Creating it...")
        try:
            bucket.create()
            logger.info(f"Successfully created bucket '{bucket_name}'")
        except Conflict:
            # Bucket was created by another process/thread, which is fine
            logger.info(f"Bucket '{bucket_name}' was created by another process")
        except Exception as e:
            raise RuntimeError(f"Failed to create bucket '{bucket_name}': {e}") from e
    
    blob = bucket.blob(destination_name)
    
    blob.upload_from_filename(str(file_path))
    
    return f"gs://{bucket_name}/{destination_name}"

