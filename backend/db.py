"""Database backend (SQLite, berkas backend.db) mengikuti ERD revisi. Dipisah dari dataset.db (data riset/model)."""
import os
import sqlite3

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
BACKEND_DB = os.environ.get("BACKEND_DB", os.path.join(ROOT, "backend.db"))
DATASET_DB = os.environ.get("DATASET_DB", os.path.join(ROOT, "dataset.db"))
MODEL_DIR = os.environ.get("MODEL_DIR", os.path.join(ROOT, "models"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS roles (role_id INTEGER PRIMARY KEY AUTOINCREMENT, role_name TEXT UNIQUE NOT NULL, description TEXT);
CREATE TABLE IF NOT EXISTS users (user_id INTEGER PRIMARY KEY AUTOINCREMENT, role_id INTEGER NOT NULL REFERENCES roles(role_id), username TEXT UNIQUE NOT NULL,
  password_hash TEXT NOT NULL, full_name TEXT, account_status TEXT NOT NULL DEFAULT 'aktif', created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS machines (machine_id INTEGER PRIMARY KEY AUTOINCREMENT, machine_code TEXT UNIQUE NOT NULL, machine_name TEXT NOT NULL, machine_type TEXT NOT NULL,
  location TEXT, machine_status TEXT NOT NULL DEFAULT 'aktif', installation_date TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS machine_files (file_id INTEGER PRIMARY KEY AUTOINCREMENT, machine_id INTEGER NOT NULL REFERENCES machines(machine_id), file_name TEXT NOT NULL,
  file_path TEXT NOT NULL, imported_at TEXT NOT NULL, processing_status TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS machine_signals (machine_id INTEGER NOT NULL REFERENCES machines(machine_id), recorded_at TEXT NOT NULL, signal_name TEXT NOT NULL, value_num REAL,
  value_text TEXT, unit TEXT, data_quality_status TEXT, file_id INTEGER REFERENCES machine_files(file_id), PRIMARY KEY (machine_id, recorded_at, signal_name));
CREATE TABLE IF NOT EXISTS stream_checkpoints (machine_id INTEGER PRIMARY KEY REFERENCES machines(machine_id), instance_id TEXT, next_sequence INTEGER, updated_at TEXT);
CREATE TABLE IF NOT EXISTS repair_events (event_id INTEGER PRIMARY KEY AUTOINCREMENT, machine_id INTEGER NOT NULL REFERENCES machines(machine_id), event_date TEXT NOT NULL,
  event_type TEXT, component TEXT, description TEXT, cause_group TEXT, source_file TEXT, imported_at TEXT);
CREATE TABLE IF NOT EXISTS quality_records (quality_id INTEGER PRIMARY KEY AUTOINCREMENT, machine_id INTEGER NOT NULL REFERENCES machines(machine_id), recorded_at TEXT NOT NULL,
  total_characteristics INTEGER, in_tolerance INTEGER, out_of_tolerance INTEGER, quality_rate REAL);
CREATE TABLE IF NOT EXISTS prediction_results (prediction_id INTEGER PRIMARY KEY AUTOINCREMENT, machine_id INTEGER NOT NULL REFERENCES machines(machine_id), window_start TEXT,
  predicted_at TEXT NOT NULL, prediction_score REAL NOT NULL, risk_level TEXT NOT NULL, health_index REAL, health_status TEXT NOT NULL, model_name TEXT, model_version TEXT);
CREATE TABLE IF NOT EXISTS prediction_features (feature_id INTEGER PRIMARY KEY AUTOINCREMENT, prediction_id INTEGER NOT NULL REFERENCES prediction_results(prediction_id),
  feature_name TEXT NOT NULL, feature_value REAL, contribution_value REAL);
CREATE TABLE IF NOT EXISTS alerts (alert_id INTEGER PRIMARY KEY AUTOINCREMENT, machine_id INTEGER NOT NULL REFERENCES machines(machine_id), prediction_id INTEGER REFERENCES prediction_results(prediction_id),
  acknowledged_by INTEGER REFERENCES users(user_id), alert_type TEXT NOT NULL, severity TEXT NOT NULL, alert_status TEXT NOT NULL DEFAULT 'baru', created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL, acknowledged_at TEXT, resolved_at TEXT, resolution_notes TEXT);
CREATE TABLE IF NOT EXISTS maintenance_records (maintenance_id INTEGER PRIMARY KEY AUTOINCREMENT, machine_id INTEGER NOT NULL REFERENCES machines(machine_id), alert_id INTEGER REFERENCES alerts(alert_id),
  requested_by INTEGER REFERENCES users(user_id), assigned_to INTEGER REFERENCES users(user_id), maintenance_type TEXT, description TEXT, maintenance_status TEXT NOT NULL DEFAULT 'diajukan',
  requested_at TEXT, scheduled_at TEXT, started_at TEXT, completed_at TEXT);
CREATE TABLE IF NOT EXISTS inspection_records (inspection_id INTEGER PRIMARY KEY AUTOINCREMENT, maintenance_id INTEGER NOT NULL REFERENCES maintenance_records(maintenance_id),
  technician_id INTEGER REFERENCES users(user_id), inspected_at TEXT, inspection_result TEXT, inspection_notes TEXT);
CREATE TABLE IF NOT EXISTS spare_parts (part_id INTEGER PRIMARY KEY AUTOINCREMENT, part_code TEXT UNIQUE NOT NULL, part_name TEXT NOT NULL, stock_quantity INTEGER NOT NULL DEFAULT 0,
  minimum_stock INTEGER NOT NULL DEFAULT 0, unit TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS inventory_transactions (transaction_id INTEGER PRIMARY KEY AUTOINCREMENT, part_id INTEGER NOT NULL REFERENCES spare_parts(part_id),
  maintenance_id INTEGER REFERENCES maintenance_records(maintenance_id), user_id INTEGER REFERENCES users(user_id), transaction_type TEXT NOT NULL, quantity INTEGER NOT NULL,
  transaction_at TEXT NOT NULL, notes TEXT);
CREATE TABLE IF NOT EXISTS permissions (role_id INTEGER NOT NULL REFERENCES roles(role_id), permission TEXT NOT NULL, PRIMARY KEY (role_id, permission));
CREATE TABLE IF NOT EXISTS audit_logs (log_id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER REFERENCES users(user_id), username TEXT, action TEXT NOT NULL, module TEXT,
  entity TEXT, entity_id TEXT, detail TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS machine_history (history_id INTEGER PRIMARY KEY AUTOINCREMENT, machine_id INTEGER NOT NULL REFERENCES machines(machine_id), user_id INTEGER REFERENCES users(user_id),
  username TEXT, changed_at TEXT NOT NULL, field TEXT NOT NULL, old_value TEXT, new_value TEXT);
CREATE TABLE IF NOT EXISTS alert_events (event_id INTEGER PRIMARY KEY AUTOINCREMENT, alert_id INTEGER NOT NULL REFERENCES alerts(alert_id), user_id INTEGER REFERENCES users(user_id),
  username TEXT, event_type TEXT NOT NULL, detail TEXT, created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_alert_events ON alert_events(alert_id, event_id);
CREATE TABLE IF NOT EXISTS notifications (notif_id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL REFERENCES users(user_id), alert_id INTEGER REFERENCES alerts(alert_id),
  message TEXT NOT NULL, created_at TEXT NOT NULL, read_at TEXT);
CREATE INDEX IF NOT EXISTS ix_notif_user ON notifications(user_id, read_at);
CREATE TABLE IF NOT EXISTS maintenance_events (event_id INTEGER PRIMARY KEY AUTOINCREMENT, maintenance_id INTEGER NOT NULL REFERENCES maintenance_records(maintenance_id),
  user_id INTEGER REFERENCES users(user_id), username TEXT, event_type TEXT NOT NULL, detail TEXT, created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_maint_events ON maintenance_events(maintenance_id, event_id);
CREATE TABLE IF NOT EXISTS part_requests (request_id INTEGER PRIMARY KEY AUTOINCREMENT, maintenance_id INTEGER NOT NULL REFERENCES maintenance_records(maintenance_id),
  part_id INTEGER NOT NULL REFERENCES spare_parts(part_id), quantity INTEGER NOT NULL, requested_by INTEGER REFERENCES users(user_id), request_status TEXT NOT NULL DEFAULT 'diminta',
  requested_at TEXT NOT NULL, decided_by INTEGER REFERENCES users(user_id), decided_at TEXT, decision_notes TEXT, fulfilled_at TEXT, notes TEXT);
CREATE INDEX IF NOT EXISTS ix_part_req ON part_requests(request_status, maintenance_id);
CREATE TABLE IF NOT EXISTS downtime_events (downtime_id INTEGER PRIMARY KEY AUTOINCREMENT, machine_id INTEGER NOT NULL REFERENCES machines(machine_id), started_at TEXT NOT NULL, ended_at TEXT,
  category TEXT NOT NULL, reason TEXT NOT NULL, impact TEXT, maintenance_id INTEGER REFERENCES maintenance_records(maintenance_id), recorded_by INTEGER REFERENCES users(user_id),
  closed_by INTEGER REFERENCES users(user_id), created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS system_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_by INTEGER REFERENCES users(user_id), updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS notification_outbox (outbox_id INTEGER PRIMARY KEY AUTOINCREMENT, channel TEXT NOT NULL, target TEXT NOT NULL, message TEXT NOT NULL, alert_id INTEGER REFERENCES alerts(alert_id),
  status TEXT NOT NULL DEFAULT 'menunggu', attempts INTEGER NOT NULL DEFAULT 0, last_error TEXT, created_at TEXT NOT NULL, sent_at TEXT);
CREATE TABLE IF NOT EXISTS model_registry (registry_id INTEGER PRIMARY KEY AUTOINCREMENT, machine_code TEXT NOT NULL, jenis TEXT NOT NULL, version TEXT NOT NULL, file TEXT NOT NULL,
  status TEXT NOT NULL, trained_at TEXT NOT NULL, metrics TEXT, reference TEXT, note TEXT, job_id INTEGER, created_at TEXT NOT NULL, UNIQUE (machine_code, jenis, version));
CREATE TABLE IF NOT EXISTS model_checks (check_id INTEGER PRIMARY KEY AUTOINCREMENT, machine_code TEXT NOT NULL, checked_at TEXT NOT NULL, status TEXT NOT NULL, detail TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_model_checks ON model_checks(machine_code, check_id);
CREATE TABLE IF NOT EXISTS model_retrain_jobs (job_id INTEGER PRIMARY KEY AUTOINCREMENT, machine_code TEXT NOT NULL, status TEXT NOT NULL, trigger TEXT NOT NULL, requested_by TEXT,
  started_at TEXT NOT NULL, finished_at TEXT, result TEXT, error TEXT);
CREATE TABLE IF NOT EXISTS prediction_inputs (prediction_id INTEGER PRIMARY KEY REFERENCES prediction_results(prediction_id), features TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_outbox ON notification_outbox(status);
CREATE INDEX IF NOT EXISTS ix_downtime ON downtime_events(machine_id, started_at);
CREATE TABLE IF NOT EXISTS maintenance_costs (cost_id INTEGER PRIMARY KEY AUTOINCREMENT, maintenance_id INTEGER NOT NULL REFERENCES maintenance_records(maintenance_id),
  category TEXT NOT NULL, amount REAL NOT NULL, description TEXT, recorded_by INTEGER REFERENCES users(user_id), recorded_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_costs ON maintenance_costs(maintenance_id);
CREATE TABLE IF NOT EXISTS kb_articles (article_id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, machine_type TEXT, category TEXT NOT NULL, symptoms TEXT, cause TEXT, solution TEXT,
  reference_text TEXT, status TEXT NOT NULL DEFAULT 'draft', created_by INTEGER REFERENCES users(user_id), reviewed_by INTEGER REFERENCES users(user_id), created_at TEXT NOT NULL, updated_at TEXT NOT NULL, published_at TEXT);
CREATE TABLE IF NOT EXISTS shift_definitions (shift_id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL, start_time TEXT NOT NULL, end_time TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS shift_assignments (assignment_id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL REFERENCES users(user_id), work_date TEXT NOT NULL,
  shift_id INTEGER NOT NULL REFERENCES shift_definitions(shift_id), notes TEXT, assigned_by INTEGER REFERENCES users(user_id), created_at TEXT NOT NULL, UNIQUE (user_id, work_date));
CREATE INDEX IF NOT EXISTS ix_machine_history ON machine_history(machine_id, changed_at);
CREATE INDEX IF NOT EXISTS ix_audit_time ON audit_logs(created_at);
CREATE INDEX IF NOT EXISTS ix_pred_machine ON prediction_results(machine_id, predicted_at);
CREATE INDEX IF NOT EXISTS ix_alert_machine ON alerts(machine_id, alert_status);
"""


def connect(path=None):
    con = sqlite3.connect(path or BACKEND_DB, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    return con


MIGRASI = [("prediction_results", "rul_days", "REAL"), ("prediction_results", "rul_low", "REAL"), ("prediction_results", "rul_high", "REAL"), ("prediction_results", "rul_status", "TEXT"), ("prediction_results", "rul_version", "TEXT"), ("downtime_events", "source", "TEXT NOT NULL DEFAULT 'manual'"), ("roles", "display_name", "TEXT"), ("prediction_results", "is_simulated", "INTEGER NOT NULL DEFAULT 1"), ("prediction_results", "input_source", "TEXT"),
           ("machines", "serial_number", "TEXT"), ("machines", "description", "TEXT"), ("machines", "plant", "TEXT"), ("machines", "area", "TEXT"), ("machines", "line", "TEXT"),
           ("machines", "specification", "TEXT"), ("machines", "configuration", "TEXT"),
           ("alerts", "category", "TEXT NOT NULL DEFAULT 'prediktif'"), ("alerts", "title", "TEXT"), ("alerts", "trigger_detail", "TEXT"),
           ("alerts", "assigned_to", "INTEGER"), ("alerts", "assigned_by", "INTEGER"), ("alerts", "assigned_at", "TEXT"),
           ("maintenance_records", "priority", "TEXT NOT NULL DEFAULT 'sedang'"), ("maintenance_records", "review_status", "TEXT NOT NULL DEFAULT 'menunggu'"),
           ("maintenance_records", "reviewed_by", "INTEGER"), ("maintenance_records", "reviewed_at", "TEXT"), ("maintenance_records", "review_notes", "TEXT"),
           ("maintenance_records", "wo_number", "TEXT"), ("maintenance_records", "instructions", "TEXT"), ("maintenance_records", "due_at", "TEXT"), ("maintenance_records", "source", "TEXT"),
           ("spare_parts", "specification", "TEXT"), ("spare_parts", "storage_location", "TEXT"), ("spare_parts", "compatibility", "TEXT")]

MIGRASI += [("users", "email", "TEXT"), ("users", "department", "TEXT"), ("users", "job_title", "TEXT")]
# pekerjaan ditahan (menunggu suku cadang, dsb.): bukan status baru, melainkan penanda di atas status yang ada, supaya alur status dan laporan lama tidak berubah
MIGRASI += [("maintenance_records", "hold_reason", "TEXT"), ("maintenance_records", "hold_since", "TEXT"), ("maintenance_records", "hold_by", "INTEGER"), ("maintenance_records", "hold_part_request_id", "INTEGER")]

SCHEMA_AKUN = """
CREATE TABLE IF NOT EXISTS account_requests (request_id INTEGER PRIMARY KEY AUTOINCREMENT, full_name TEXT NOT NULL, email TEXT NOT NULL, department TEXT NOT NULL, job_title TEXT NOT NULL,
  requested_role TEXT NOT NULL, password_hash TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending', approved_role TEXT, reject_reason TEXT,
  reviewed_by INTEGER REFERENCES users(user_id), reviewed_at TEXT, user_id INTEGER REFERENCES users(user_id), created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_account_requests ON account_requests(status, created_at);
"""


SCHEMA_TAMBAHAN = """
CREATE TABLE IF NOT EXISTS attachments (attachment_id INTEGER PRIMARY KEY AUTOINCREMENT, maintenance_id INTEGER NOT NULL REFERENCES maintenance_records(maintenance_id),
  inspection_id INTEGER REFERENCES inspection_records(inspection_id), file_name TEXT NOT NULL, stored_name TEXT NOT NULL UNIQUE, content_type TEXT NOT NULL, size_bytes INTEGER NOT NULL,
  uploaded_by INTEGER REFERENCES users(user_id), uploaded_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_attachments ON attachments(maintenance_id);
CREATE TABLE IF NOT EXISTS data_sources (source_id INTEGER PRIMARY KEY AUTOINCREMENT, source_name TEXT NOT NULL UNIQUE, source_type TEXT NOT NULL, machine_id INTEGER REFERENCES machines(machine_id),
  endpoint_url TEXT, is_enabled INTEGER NOT NULL DEFAULT 1, notes TEXT, created_by INTEGER REFERENCES users(user_id), created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
"""


def migrasi(con):
    """Menambah kolom baru pada database lama (backend.db dari tahap sebelumnya) tanpa menghapus datanya."""
    for tabel, kolom, tipe in MIGRASI:
        ada = [r[1] for r in con.execute(f"PRAGMA table_info({tabel})")]
        if kolom not in ada:
            con.execute(f"ALTER TABLE {tabel} ADD COLUMN {kolom} {tipe}")
    con.executescript(SCHEMA_AKUN)
    con.executescript(SCHEMA_TAMBAHAN)
    con.execute("CREATE UNIQUE INDEX IF NOT EXISTS ix_users_email ON users(email)")   # email unik; akun lama tanpa email (NULL) tidak bentrok
    # pekerjaan lama yang sudah dijadwalkan/berjalan/selesai sebelum alur persetujuan ada dianggap sudah disetujui
    con.execute("UPDATE maintenance_records SET review_status='disetujui' WHERE review_status='menunggu' AND maintenance_status IN ('dijadwalkan','dikerjakan','selesai')")


def init_db(path=None):
    con = connect(path)
    con.executescript(SCHEMA)
    migrasi(con)
    con.commit()
    return con


def get_db():
    con = connect()
    try:
        yield con
    finally:
        con.close()