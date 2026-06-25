"""
Client lifecycle management. Depends only on the storage module.
"""

import re
from datetime import datetime
from app.modules.storage.client_store import (
    get_all_clients,
    get_client as _get_client,
    client_exists,
    update_client_index,
)


def generate_client_id(client_name: str) -> str:
    """Create a stable, URL-safe client ID from name + date."""
    slug = re.sub(r"[^a-z0-9]+", "-", client_name.lower()).strip("-")
    date_tag = datetime.now().strftime("%Y%m%d%H%M%S")
    return f"{slug}-{date_tag}"


def create_client(client_name: str) -> dict:
    """
    Initialise a new client record (no portfolio yet).
    Returns the new client dict.
    """
    client_id = generate_client_id(client_name)
    client = {
        "client_id": client_id,
        "client_name": client_name,
        "created_at": datetime.now().isoformat(),
        "last_updated": datetime.now().isoformat(),
        "portfolio": [],
        "history": [],
    }
    # Write to index only (no portfolio file until first upload)
    update_client_index(client_id, client_name)
    return client


def get_client(client_id: str) -> dict | None:
    return _get_client(client_id)


def list_clients() -> list:
    return get_all_clients()
