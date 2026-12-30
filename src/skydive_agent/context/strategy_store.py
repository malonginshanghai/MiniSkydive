"""Aggregate local evidence only. No coordinates, commands, screenshots or user text."""
from contextlib import closing
from pathlib import Path
import re
import sqlite3


class StrategyStore:
    def __init__(self, root):
        self.path = Path(root) / "desktop-strategy.sqlite3"

    def update(self, app, method=None, observed=False, ms=0):
        if not app or not re.fullmatch(r"[\w.-]{1,150}", app):
            return ""
        try:
            with closing(sqlite3.connect(self.path, timeout=.06)) as db, db:
                db.execute("""CREATE TABLE IF NOT EXISTS strategy (
                    app TEXT, method TEXT, attempts INTEGER, observed INTEGER, elapsed_ms INTEGER,
                    PRIMARY KEY(app, method))""")
                if method in {"control", "point", "field", "keyboard", "native", "ocr"}:
                    db.execute("""INSERT INTO strategy VALUES (?, ?, 1, ?, ?)
                        ON CONFLICT(app,method) DO UPDATE SET attempts=attempts+1,
                        observed=observed+excluded.observed, elapsed_ms=elapsed_ms+excluded.elapsed_ms""",
                               (app, method, int(observed), max(0, round(ms))))
                # Never lower a safety gate based on statistics. Use observations
                # to prioritize evidence collection and tie-break by latency.
                rows = db.execute("""SELECT method, attempts, observed FROM strategy
                    WHERE app=? AND attempts>=3 AND method IN ('control','point','ocr')
                    ORDER BY (observed+1.0)/(attempts+2) DESC, elapsed_ms*1.0/attempts""", (app,)).fetchall()
                if any(k == "point" and n*2 < t for k, t, n in rows):
                    return "inspect"
                if rows and rows[0][2] / rows[0][1] >= .75:
                    return rows[0][0]
        except (OSError, sqlite3.Error):
            pass
        return ""
