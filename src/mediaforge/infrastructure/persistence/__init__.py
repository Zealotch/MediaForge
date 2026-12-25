"""SQLite database connection management, schema migrations, and repositories.

Layer rule: Owns all SQL, WAL configuration, transactions, and safe `sqlite3.backup()`.
"""
