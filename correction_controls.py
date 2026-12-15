"""Per-rule OCR correction switches and undo; no model retraining."""


def ensure_schema(connection):
    connection.execute("""CREATE TABLE IF NOT EXISTS correction_switches (
        error_text TEXT NOT NULL, correct_text TEXT NOT NULL, engine TEXT NOT NULL,
        enabled INTEGER NOT NULL, PRIMARY KEY(error_text, correct_text, engine))""")
    connection.execute("""CREATE TABLE IF NOT EXISTS correction_switch_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT, error_text TEXT NOT NULL,
        correct_text TEXT NOT NULL, engine TEXT NOT NULL, previous INTEGER NOT NULL,
        undone INTEGER NOT NULL DEFAULT 0)""")


def disabled_rules(connection):
    exists = connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='correction_switches'").fetchone()
    if not exists:
        return set()  # Backward-compatible with old databases and caller-supplied test connections.
    return set(connection.execute("SELECT error_text, correct_text, engine FROM correction_switches WHERE enabled=0"))


def set_enabled(connection, error, correction, engine, enabled):
    if type(enabled) is not bool:
        raise ValueError("enabled должен быть bool")
    key = (error, correction, engine or "")
    if not connection.execute("SELECT 1 FROM corrections WHERE error_text=? AND correct_text=? AND COALESCE(engine,'')=?", key).fetchone():
        raise ValueError("Правило не найдено")
    ensure_schema(connection)
    with connection:
        previous = key not in disabled_rules(connection)
        if previous == enabled:
            return False
        connection.execute("INSERT INTO correction_switch_history(error_text,correct_text,engine,previous) VALUES (?,?,?,?)", (*key, int(previous)))
        connection.execute("INSERT OR REPLACE INTO correction_switches VALUES (?,?,?,?)", (*key, int(enabled)))
    return True


def undo(connection, error, correction, engine):
    ensure_schema(connection)
    key = (error, correction, engine or "")
    with connection:
        row = connection.execute("""SELECT id,previous FROM correction_switch_history
            WHERE error_text=? AND correct_text=? AND engine=? AND undone=0 ORDER BY id DESC LIMIT 1""", key).fetchone()
        if row is None:
            return False
        connection.execute("INSERT OR REPLACE INTO correction_switches VALUES (?,?,?,?)", (*key, row[1]))
        connection.execute("UPDATE correction_switch_history SET undone=1 WHERE id=?", (row[0],))
    return True


def clear_controls(connection, engine=None):
    ensure_schema(connection)
    for table in ("correction_switches", "correction_switch_history"):
        if engine:
            connection.execute("DELETE FROM " + table + " WHERE engine=?", (engine,))
        else:
            connection.execute("DELETE FROM " + table)
