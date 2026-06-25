"""
Handles file upload validation and temporary storage.
Returns a file path for downstream modules to consume.
"""

import os
import uuid
from werkzeug.utils import secure_filename
from app.config import UPLOAD_FOLDER, ALLOWED_EXTENSIONS


def is_allowed_file(filename: str) -> bool:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    return ext in ALLOWED_EXTENSIONS


def save_upload(file_storage) -> tuple[str, str]:
    """
    Save a Werkzeug FileStorage object to the upload folder.
    Returns (absolute_path, original_filename).
    """
    original_name = secure_filename(file_storage.filename)
    ext = original_name.rsplit(".", 1)[-1].lower() if "." in original_name else "bin"
    unique_name = f"{uuid.uuid4().hex}.{ext}"
    dest = os.path.join(UPLOAD_FOLDER, unique_name)
    os.makedirs(UPLOAD_FOLDER, exist_ok=True)
    file_storage.save(dest)
    return dest, original_name


def delete_upload(file_path: str) -> None:
    """Remove a temporary upload file after processing."""
    try:
        if os.path.exists(file_path):
            os.remove(file_path)
    except OSError:
        pass
