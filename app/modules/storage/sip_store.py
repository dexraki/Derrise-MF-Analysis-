import json
import os
from datetime import datetime
from app.config import SIP_CLIENTS_DIR, SIP_CLIENTS_INDEX_FILE


def _path(client_id: str) -> str:
    return os.path.join(SIP_CLIENTS_DIR, f"{client_id}.json")


def _load(path: str, default):
    if not os.path.exists(path):
        return default
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _save(path: str, data) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def get_all_sip_clients() -> list:
    index = _load(SIP_CLIENTS_INDEX_FILE, [])
    return sorted(index, key=lambda c: c.get("last_updated", ""), reverse=True)


def update_sip_index(client_id: str, client_name: str) -> None:
    index = _load(SIP_CLIENTS_INDEX_FILE, [])
    entry = {
        "client_id": client_id,
        "client_name": client_name,
        "last_updated": datetime.now().isoformat(),
    }
    index = [c for c in index if c["client_id"] != client_id]
    index.append(entry)
    _save(SIP_CLIENTS_INDEX_FILE, index)


def get_sip_client(client_id: str) -> dict | None:
    return _load(_path(client_id), None)


def save_sip_client(data: dict) -> None:
    data["last_updated"] = datetime.now().isoformat()
    _save(_path(data["client_id"]), data)
    update_sip_index(data["client_id"], data["client_name"])


def patch_sip_client(client_id: str, updates: dict) -> bool:
    path = _path(client_id)
    client = _load(path, None)
    if not client:
        return False
    client.update(updates)
    client["last_updated"] = datetime.now().isoformat()
    _save(path, client)
    update_sip_index(client_id, client["client_name"])
    return True
