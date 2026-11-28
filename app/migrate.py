"""ترحيل بسيط لبنية قاعدة البيانات عند التحديث (دون فقدان البيانات).

يضيف الأعمدة الجديدة إلى الجداول الموجودة، ثم يعبّئ البيانات المشتقة مرة واحدة.
الجداول الجديدة كليًا تُنشأ تلقائيًا عبر create_all.
"""
import logging

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

log = logging.getLogger("hisab.migrate")

# (الجدول، العمود، تعريف SQL متوافق مع SQLite و PostgreSQL)
COLUMNS = [
    ("invoices", "due_date", "DATE"),
    ("purchases", "supplier_id", "INTEGER REFERENCES suppliers(id)"),
    ("purchases", "due_date", "DATE"),
    ("journal_lines", "customer_id", "INTEGER REFERENCES customers(id)"),
    ("journal_lines", "supplier_id", "INTEGER REFERENCES suppliers(id)"),
]


def migrate(engine: Engine):
    insp = inspect(engine)
    tables = set(insp.get_table_names())
    added = []
    with engine.begin() as conn:
        for table, column, ddl in COLUMNS:
            if table not in tables:
                continue
            existing = {c["name"] for c in insp.get_columns(table)}
            if column not in existing:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}"))
                added.append(f"{table}.{column}")
        if "journal_lines.customer_id" in added:
            # ربط قيود الذمم المدينة القديمة بعملائها
            conn.execute(text("""
                UPDATE journal_lines SET customer_id = (
                    SELECT i.customer_id FROM journal_entries e JOIN invoices i ON i.id = e.source_id
                    WHERE e.id = journal_lines.entry_id AND e.source = 'invoice')
                WHERE account_id = (SELECT id FROM accounts WHERE code = '1201')"""))
    if added:
        log.info("database migrated: added %s", ", ".join(added))
    return added
