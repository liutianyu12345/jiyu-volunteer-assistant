import hashlib
import hmac
import secrets
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from datetime import datetime, timezone

from backend.agent.state import Choice, Draft, Receipt, WorkflowError


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class DraftStore:
    def __init__(self, path: str):
        self.path = path

    @contextmanager
    def connection(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self.path)) as connection, connection:
            if write:
                connection.execute("BEGIN IMMEDIATE")
            yield connection

    def setup(self) -> None:
        with self.connection() as connection:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS admission_drafts (
                    id TEXT PRIMARY KEY,
                    payload TEXT NOT NULL,
                    approval_hash TEXT
                );
                CREATE TABLE IF NOT EXISTS admission_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    draft_id TEXT NOT NULL,
                    message TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS admission_events_by_draft
                    ON admission_events (draft_id, id);
            """)

    def create(self) -> Draft:
        draft = Draft(id=secrets.token_urlsafe(24))
        with self.connection(write=True) as connection:
            connection.execute(
                "INSERT INTO admission_drafts (id, payload) VALUES (?, ?)",
                (draft.id, draft.model_dump_json()),
            )
        return draft

    @staticmethod
    def _load(connection: sqlite3.Connection, draft_id: str) -> tuple[Draft, str | None]:
        row = connection.execute(
            "SELECT payload, approval_hash FROM admission_drafts WHERE id = ?", (draft_id,)
        ).fetchone()
        if row is None:
            raise WorkflowError("找不到这份志愿草稿。", 404)
        return Draft.model_validate_json(row[0]), row[1]

    @staticmethod
    def _save(connection: sqlite3.Connection, draft: Draft, approval_hash: str | None) -> None:
        connection.execute(
            "UPDATE admission_drafts SET payload = ?, approval_hash = ? WHERE id = ?",
            (draft.model_dump_json(), approval_hash, draft.id),
        )

    def get(self, draft_id: str) -> Draft:
        with self.connection() as connection:
            draft, _ = self._load(connection, draft_id)
            return draft

    def edit(self, draft_id: str, change: Callable[[Draft], None]) -> Draft:
        with self.connection(write=True) as connection:
            draft, approval_hash = self._load(connection, draft_id)
            draft.ensure_editable()
            change(draft)
            self._save(connection, draft, approval_hash)
            return draft

    def claim(self, draft_id: str, revision: int, review_id: str) -> tuple[Draft, str | None]:
        with self.connection(write=True) as connection:
            draft, _ = self._load(connection, draft_id)
            review = draft.review
            if (
                review is None or review.revision != revision or draft.revision != revision
                or review.review_id != review_id or not review.passed
            ):
                raise WorkflowError("网页核对记录已失效，请重新预填并确认。")
            if draft.status in ("submitting", "submitted"):
                return draft, None
            token = secrets.token_urlsafe(32)
            draft.status = "submitting"
            self._save(connection, draft, token_hash(token))
            return draft, token

    def accept(self, draft_id: str, token: str, choices: list[Choice]) -> Receipt:
        with self.connection(write=True) as connection:
            draft, approval_hash = self._load(connection, draft_id)
            if not approval_hash or not hmac.compare_digest(approval_hash, token_hash(token)):
                raise WorkflowError("请先在助手中确认已核对的志愿。", 403)
            if choices != draft.choices:
                raise WorkflowError("网页送出的志愿与已确认内容不同。")
            if draft.receipt:
                return draft.receipt
            if draft.status != "submitting":
                raise WorkflowError("本次提交确认已失效。")
            draft.receipt = Receipt(
                number=f"SIM-{secrets.token_hex(8).upper()}",
                submitted_at=datetime.now(timezone.utc).isoformat(),
                choices=choices,
            )
            draft.status = "submitted"
            self._save(connection, draft, approval_hash)
            return draft.receipt

    def release(self, draft_id: str, token: str, *, invalidate: bool) -> Draft:
        with self.connection(write=True) as connection:
            draft, approval_hash = self._load(connection, draft_id)
            if draft.status == "submitting" and approval_hash == token_hash(token):
                if invalidate:
                    draft.invalidate_review()
                else:
                    draft.status = "review"
                self._save(connection, draft, None)
            return draft

    def recover_interrupted_submissions(self) -> None:
        # A single local server owns browser actions. Revoking an orphaned token
        # also rejects any late form request that never reached a commit.
        with self.connection(write=True) as connection:
            rows = connection.execute(
                "SELECT payload FROM admission_drafts WHERE approval_hash IS NOT NULL"
            ).fetchall()
            for (payload,) in rows:
                draft = Draft.model_validate_json(payload)
                if draft.status == "submitting":
                    draft.invalidate_review()
                    self._save(connection, draft, None)

    def event(self, draft_id: str, message: str) -> None:
        with self.connection(write=True) as connection:
            connection.execute(
                "INSERT INTO admission_events (draft_id, message) VALUES (?, ?)",
                (draft_id, message),
            )

    def events_after(self, draft_id: str, after: int) -> list[tuple[int, str]]:
        with self.connection() as connection:
            return connection.execute(
                "SELECT id, message FROM admission_events WHERE draft_id = ? AND id > ? ORDER BY id LIMIT 50",
                (draft_id, after),
            ).fetchall()
