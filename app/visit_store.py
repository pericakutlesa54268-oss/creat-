import json
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from pydantic import BaseModel, ConfigDict, StringConstraints
from typing import Annotated

VISIT_FIELDS = {
    "eatenAt": "进食时间",
    "food": "食用情况",
    "symptomText": "出现过的症状",
    "symptomAt": "症状开始时间",
    "course": "症状变化",
    "people": "同餐情况",
    "sample": "剩样情况",
}

CardText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]


class VisitFields(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    eatenAt: CardText
    food: CardText
    symptomText: CardText
    symptomAt: CardText
    course: CardText
    people: CardText
    sample: CardText


class CardConflict(Exception):
    pass


class VisitStore:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS visit_cards (
                    case_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL CHECK (status IN ('draft', 'final')),
                    fields_json TEXT NOT NULL,
                    is_demo INTEGER NOT NULL
                )
            """)

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.execute("PRAGMA secure_delete = ON")
            yield db

    def save_draft(self, case_id, fields: VisitFields, *, is_demo=False, create=False):
        values = fields.model_dump()
        data = json.dumps(values, ensure_ascii=False)
        with self.connect() as db:
            if create:
                db.execute("""
                    INSERT INTO visit_cards VALUES (?, 'draft', ?, ?)
                    ON CONFLICT(case_id) DO NOTHING
                """, (str(case_id), data, int(is_demo)))
                return self.read_card(db, case_id)
            updated = db.execute("""
                UPDATE visit_cards SET fields_json = ?
                WHERE case_id = ? AND status = 'draft'
            """, (data, str(case_id)))
            if updated.rowcount != 1:
                raise CardConflict("草稿已删除或确认，请重新打开就诊卡")
            return self.read_card(db, case_id)

    def confirm(self, case_id, fields: VisitFields):
        with self.connect() as db:
            updated = db.execute("""
                UPDATE visit_cards SET status = 'final', fields_json = ?
                WHERE case_id = ? AND status = 'draft'
            """, (json.dumps(fields.model_dump(), ensure_ascii=False), str(case_id)))
            result = self.read_card(db, case_id)
            if updated.rowcount != 1 and not (
                result and result["status"] == "final" and result["visit_fields"] == fields.model_dump()
            ):
                raise CardConflict("草稿已删除或确认，请重新打开就诊卡")
            return result

    @staticmethod
    def read_card(db, case_id):
        row = db.execute("""
            SELECT status, fields_json, is_demo FROM visit_cards WHERE case_id = ?
        """, (str(case_id),)).fetchone()
        if row is None:
            return None
        status, fields_json, demo = row
        return {"status": status, "visit_fields": json.loads(fields_json), "is_demo": bool(demo)}

    def get_draft(self, case_id):
        with self.connect() as db:
            return self.read_card(db, case_id)

    def delete_draft(self, case_id):
        with self.connect() as db:
            db.execute("DELETE FROM visit_cards WHERE case_id = ?", (str(case_id),))
