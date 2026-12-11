"""Log aktivitas dan audit: siapa melakukan apa, kapan. Dicatat untuk login, perubahan data, konfigurasi, dan aksi penting."""
import json
from datetime import datetime, timezone


def catat(db, user, aksi, modul, entitas=None, entitas_id=None, detail=None, username=None):
    db.execute("INSERT INTO audit_logs(user_id, username, action, module, entity, entity_id, detail, created_at) VALUES (?,?,?,?,?,?,?,?)",
               (user["user_id"] if user else None, (user["username"] if user else username), aksi, modul, entitas,
                None if entitas_id is None else str(entitas_id), json.dumps(detail, ensure_ascii=False) if detail is not None else None, datetime.now(timezone.utc).isoformat()))
    db.commit()
