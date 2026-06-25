"""
Single source of truth for all client JSON read/write operations.
All other modules must go through this interface — never read/write client files directly.
"""

import json
import os
from datetime import datetime
from app.config import CLIENTS_DIR, CLIENTS_INDEX_FILE


def _client_path(client_id: str) -> str:
    return os.path.join(CLIENTS_DIR, f"{client_id}.json")


def _load_json(path: str, default):
    if not os.path.exists(path):
        return default
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _save_json(path: str, data) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


# ---------------------------------------------------------------------------
# Index
# ---------------------------------------------------------------------------

def get_all_clients() -> list:
    """Return the lightweight client index (id, name, last_updated)."""
    index = _load_json(CLIENTS_INDEX_FILE, [])
    return sorted(index, key=lambda c: c.get("last_updated", ""), reverse=True)


def update_client_index(client_id: str, client_name: str) -> None:
    index = _load_json(CLIENTS_INDEX_FILE, [])
    entry = {"client_id": client_id, "client_name": client_name,
             "last_updated": datetime.now().isoformat()}
    # Replace existing entry or append
    index = [c for c in index if c["client_id"] != client_id]
    index.append(entry)
    _save_json(CLIENTS_INDEX_FILE, index)


def remove_from_index(client_id: str) -> None:
    index = _load_json(CLIENTS_INDEX_FILE, [])
    index = [c for c in index if c["client_id"] != client_id]
    _save_json(CLIENTS_INDEX_FILE, index)


# ---------------------------------------------------------------------------
# Client record
# ---------------------------------------------------------------------------

def client_exists(client_id: str) -> bool:
    return os.path.exists(_client_path(client_id))


def get_client(client_id: str) -> dict | None:
    path = _client_path(client_id)
    if not os.path.exists(path):
        return None
    return _load_json(path, None)


def patch_client_meta(client_id: str, updates: dict) -> bool:
    """
    Update non-portfolio fields (goals, settings, etc.) without archiving
    portfolio history. Use this instead of save_client for metadata-only changes.
    """
    path = _client_path(client_id)
    client = _load_json(path, None)
    if not client:
        return False
    client.update(updates)
    client["last_updated"] = datetime.now().isoformat()
    _save_json(path, client)
    update_client_index(client_id, client["client_name"])
    return True


def save_client(client_data: dict) -> None:
    """
    Persist a client record. If a portfolio already exists for this client,
    the current portfolio is archived into history before being replaced.
    """
    client_id = client_data["client_id"]
    path = _client_path(client_id)

    existing = _load_json(path, None)

    if existing and existing.get("portfolio"):
        # Archive current portfolio into history
        history_entry = {
            "uploaded_at": existing.get("last_updated", datetime.now().isoformat()),
            "portfolio": existing["portfolio"],
        }
        client_data.setdefault("history", existing.get("history", []))
        client_data["history"].append(history_entry)
    else:
        client_data.setdefault("history", [])

    client_data["last_updated"] = datetime.now().isoformat()
    _save_json(path, client_data)
    update_client_index(client_id, client_data["client_name"])
