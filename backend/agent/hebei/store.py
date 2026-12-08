"""河北业务 SQLite 存储：档案、方案版本、审核、浏览器任务、快照与设置。

增量迁移：删除旧江苏数据表（用户要求），保留旧模拟草稿表不动。
所有写操作在单个 IMMEDIATE 事务内完成版本校验与提交。
"""
import secrets
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager

from backend.agent.hebei.models import (
    BrowserTask, ExportRecord, ModelSettings, Plan, Profile, ReviewReport,
    SnapshotBundle, WorkflowError,
)


class HebeiStore:
    def __init__(self, path: str):
        self.path = path

    @contextmanager
    def connection(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self.path)) as connection, connection:
            if write:
                connection.execute("BEGIN IMMEDIATE")
            yield connection

    def setup(self) -> None:
        with self.connection(write=True) as connection:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS hebei_profiles (
                    id TEXT PRIMARY KEY,
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS hebei_plans (
                    id TEXT PRIMARY KEY,
                    profile_id TEXT NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS hebei_plans_by_profile
                    ON hebei_plans (profile_id);
                CREATE TABLE IF NOT EXISTS hebei_reviews (
                    id TEXT PRIMARY KEY,
                    plan_id TEXT NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS hebei_reviews_by_plan
                    ON hebei_reviews (plan_id);
                CREATE TABLE IF NOT EXISTS hebei_tasks (
                    id TEXT PRIMARY KEY,
                    profile_id TEXT NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS hebei_task_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id TEXT NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS hebei_task_events_by_task
                    ON hebei_task_events (task_id, id);
                CREATE TABLE IF NOT EXISTS hebei_exports (
                    id TEXT PRIMARY KEY,
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS hebei_settings (
                    slot INTEGER PRIMARY KEY CHECK (slot = 1),
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS hebei_snapshot (
                    slot INTEGER PRIMARY KEY CHECK (slot = 1),
                    digest TEXT NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS hebei_snapshot_prev (
                    slot INTEGER PRIMARY KEY CHECK (slot = 1),
                    digest TEXT NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS hebei_plans_data (
                    plan_id TEXT NOT NULL,
                    batch TEXT NOT NULL,
                    first_subject TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    PRIMARY KEY (plan_id, batch, first_subject)
                );
                CREATE INDEX IF NOT EXISTS hebei_plans_data_filter
                    ON hebei_plans_data (batch, first_subject);
                CREATE TABLE IF NOT EXISTS hebei_file_baseline (
                    slot INTEGER PRIMARY KEY CHECK (slot = 1),
                    digest TEXT NOT NULL
                );
                DROP TABLE IF EXISTS jiangsu_plans;
                DROP TABLE IF EXISTS jiangsu_dataset;
            """)

    # ---------- 档案 ----------

    def create_profile(self, label: str) -> Profile:
        profile = Profile(id=secrets.token_urlsafe(16), label=label)
        with self.connection(write=True) as connection:
            connection.execute(
                "INSERT INTO hebei_profiles (id, payload) VALUES (?, ?)",
                (profile.id, profile.model_dump_json()),
            )
        return profile

    def list_profiles(self) -> list[Profile]:
        with self.connection() as connection:
            return [
                Profile.model_validate_json(row[0])
                for row in connection.execute("SELECT payload FROM hebei_profiles ORDER BY rowid")
            ]

    def get_profile(self, profile_id: str) -> Profile:
        with self.connection() as connection:
            row = connection.execute(
                "SELECT payload FROM hebei_profiles WHERE id = ?", (profile_id,)
            ).fetchone()
        if row is None:
            raise WorkflowError("找不到这个考生档案。", 404)
        return Profile.model_validate_json(row[0])

    def edit_profile(self, profile_id: str, expected_version: int,
                     change: Callable[[Profile], None]) -> Profile:
        with self.connection(write=True) as connection:
            row = connection.execute(
                "SELECT payload FROM hebei_profiles WHERE id = ?", (profile_id,)
            ).fetchone()
            if row is None:
                raise WorkflowError("找不到这个考生档案。", 404)
            profile = Profile.model_validate_json(row[0])
            if profile.version != expected_version:
                raise WorkflowError("档案已更新，请刷新后再操作。")
            change(profile)
            profile.bump()
            connection.execute(
                "UPDATE hebei_profiles SET payload = ? WHERE id = ?",
                (profile.model_dump_json(), profile_id),
            )
            return profile

    def delete_profile(self, profile_id: str) -> None:
        with self.connection(write=True) as connection:
            row = connection.execute(
                "SELECT id FROM hebei_profiles WHERE id = ?", (profile_id,)
            ).fetchone()
            if row is None:
                raise WorkflowError("找不到这个考生档案。", 404)
            connection.execute("DELETE FROM hebei_profiles WHERE id = ?", (profile_id,))
            connection.execute("DELETE FROM hebei_plans WHERE profile_id = ?", (profile_id,))
            connection.execute("DELETE FROM hebei_tasks WHERE profile_id = ?", (profile_id,))

    # ---------- 方案 ----------

    def save_new_plan(self, plan: Plan) -> Plan:
        with self.connection(write=True) as connection:
            connection.execute(
                "INSERT INTO hebei_plans (id, profile_id, payload) VALUES (?, ?, ?)",
                (plan.id, plan.profile_id, plan.model_dump_json()),
            )
        return plan

    def list_plans(self, profile_id: str | None = None) -> list[Plan]:
        with self.connection() as connection:
            if profile_id:
                rows = connection.execute(
                    "SELECT payload FROM hebei_plans WHERE profile_id = ? ORDER BY rowid",
                    (profile_id,),
                )
            else:
                rows = connection.execute("SELECT payload FROM hebei_plans ORDER BY rowid")
            return [Plan.model_validate_json(row[0]) for row in rows]

    def get_plan(self, plan_id: str) -> Plan:
        with self.connection() as connection:
            row = connection.execute(
                "SELECT payload FROM hebei_plans WHERE id = ?", (plan_id,)
            ).fetchone()
        if row is None:
            raise WorkflowError("找不到这份方案。", 404)
        return Plan.model_validate_json(row[0])

    def edit_plan(self, plan_id: str, expected_version: int,
                  change: Callable[[Plan], None]) -> Plan:
        """在同一写事务内校验当前版本号并提交变更。"""
        with self.connection(write=True) as connection:
            row = connection.execute(
                "SELECT payload FROM hebei_plans WHERE id = ?", (plan_id,)
            ).fetchone()
            if row is None:
                raise WorkflowError("找不到这份方案。", 404)
            plan = Plan.model_validate_json(row[0])
            if plan.current_version != expected_version:
                raise WorkflowError(
                    f"方案已更新到版本 {plan.current_version}，请基于最新版本重新确认。"
                )
            change(plan)
            connection.execute(
                "UPDATE hebei_plans SET payload = ? WHERE id = ?",
                (plan.model_dump_json(), plan_id),
            )
            return plan

    def delete_plan(self, plan_id: str) -> None:
        with self.connection(write=True) as connection:
            connection.execute("DELETE FROM hebei_plans WHERE id = ?", (plan_id,))
            connection.execute("DELETE FROM hebei_reviews WHERE plan_id = ?", (plan_id,))

    # ---------- 审核 ----------

    def save_review(self, report: ReviewReport) -> ReviewReport:
        with self.connection(write=True) as connection:
            connection.execute(
                "INSERT OR REPLACE INTO hebei_reviews (id, plan_id, payload) VALUES (?, ?, ?)",
                (report.review_id, report.plan_id, report.model_dump_json()),
            )
        return report

    def get_review(self, review_id: str) -> ReviewReport:
        with self.connection() as connection:
            row = connection.execute(
                "SELECT payload FROM hebei_reviews WHERE id = ?", (review_id,)
            ).fetchone()
        if row is None:
            raise WorkflowError("找不到这份审核记录。", 404)
        return ReviewReport.model_validate_json(row[0])

    def latest_review(self, plan_id: str, plan_version: int) -> ReviewReport | None:
        with self.connection() as connection:
            rows = connection.execute(
                "SELECT payload FROM hebei_reviews WHERE plan_id = ? ORDER BY rowid DESC",
                (plan_id,),
            )
            for (payload,) in rows:
                report = ReviewReport.model_validate_json(payload)
                if report.plan_version == plan_version:
                    return report
        return None

    # ---------- 浏览器任务 ----------

    def save_task(self, task: BrowserTask) -> BrowserTask:
        with self.connection(write=True) as connection:
            connection.execute(
                "INSERT OR REPLACE INTO hebei_tasks (id, profile_id, payload) VALUES (?, ?, ?)",
                (task.id, task.profile_id, task.model_dump_json()),
            )
        return task

    def get_task(self, task_id: str) -> BrowserTask:
        with self.connection() as connection:
            row = connection.execute(
                "SELECT payload FROM hebei_tasks WHERE id = ?", (task_id,)
            ).fetchone()
        if row is None:
            raise WorkflowError("找不到这个浏览器任务。", 404)
        return BrowserTask.model_validate_json(row[0])

    def list_tasks(self, profile_id: str | None = None) -> list[BrowserTask]:
        with self.connection() as connection:
            if profile_id:
                rows = connection.execute(
                    "SELECT payload FROM hebei_tasks WHERE profile_id = ? ORDER BY rowid",
                    (profile_id,),
                )
            else:
                rows = connection.execute("SELECT payload FROM hebei_tasks ORDER BY rowid")
            return [BrowserTask.model_validate_json(row[0]) for row in rows]

    def task_event(self, task_id: str, message: str, **extra) -> int:
        import json
        payload = json.dumps({"text": message, **extra}, ensure_ascii=False)
        with self.connection(write=True) as connection:
            cursor = connection.execute(
                "INSERT INTO hebei_task_events (task_id, payload) VALUES (?, ?)",
                (task_id, payload),
            )
            return cursor.lastrowid

    def task_events_after(self, task_id: str, after: int) -> list[tuple[int, str]]:
        with self.connection() as connection:
            return connection.execute(
                "SELECT id, payload FROM hebei_task_events WHERE task_id = ? AND id > ? "
                "ORDER BY id LIMIT 100",
                (task_id, after),
            ).fetchall()

    def active_official_task(self, profile_id: str) -> BrowserTask | None:
        for task in self.list_tasks(profile_id):
            if task.mode == "河北正式" and task.state not in ("已核实", "已停止"):
                return task
        return None

    # ---------- 快照 ----------

    def install_snapshot(self, bundle: SnapshotBundle, digest: str) -> None:
        """原子发布：保留上一份可用快照供回退。"""
        with self.connection(write=True) as connection:
            current = connection.execute(
                "SELECT digest, payload FROM hebei_snapshot WHERE slot = 1"
            ).fetchone()
            if current and current[0] == digest:
                return
            if current:
                connection.execute(
                    "INSERT OR REPLACE INTO hebei_snapshot_prev (slot, digest, payload) VALUES (1, ?, ?)",
                    (current[0], current[1]),
                )
            connection.execute("DELETE FROM hebei_plans_data")
            connection.executemany(
                "INSERT INTO hebei_plans_data (plan_id, batch, first_subject, payload) VALUES (?, ?, ?, ?)",
                [
                    (plan.plan_id, plan.batch, plan.first_subject, plan.model_dump_json())
                    for plan in bundle.plans
                ],
            )
            connection.execute(
                "INSERT OR REPLACE INTO hebei_snapshot (slot, digest, payload) VALUES (1, ?, ?)",
                (digest, bundle.model_dump_json()),
            )

    def current_snapshot(self) -> tuple[SnapshotBundle, str] | None:
        with self.connection() as connection:
            row = connection.execute(
                "SELECT payload, digest FROM hebei_snapshot WHERE slot = 1"
            ).fetchone()
        if row is None:
            return None
        return SnapshotBundle.model_validate_json(row[0]), row[1]

    def file_baseline(self) -> str | None:
        with self.connection() as connection:
            row = connection.execute(
                "SELECT digest FROM hebei_file_baseline WHERE slot = 1"
            ).fetchone()
        return row[0] if row else None

    def set_file_baseline(self, digest: str) -> None:
        with self.connection(write=True) as connection:
            connection.execute(
                "INSERT OR REPLACE INTO hebei_file_baseline (slot, digest) VALUES (1, ?)",
                (digest,),
            )

    def rollback_snapshot(self) -> str:
        with self.connection(write=True) as connection:
            previous = connection.execute(
                "SELECT digest, payload FROM hebei_snapshot_prev WHERE slot = 1"
            ).fetchone()
            if previous is None:
                raise WorkflowError("没有可回退的上一份快照。", 404)
            current = connection.execute(
                "SELECT digest, payload FROM hebei_snapshot WHERE slot = 1"
            ).fetchone()
            bundle = SnapshotBundle.model_validate_json(previous[1])
            connection.execute("DELETE FROM hebei_plans_data")
            connection.executemany(
                "INSERT INTO hebei_plans_data (plan_id, batch, first_subject, payload) VALUES (?, ?, ?, ?)",
                [
                    (plan.plan_id, plan.batch, plan.first_subject, plan.model_dump_json())
                    for plan in bundle.plans
                ],
            )
            connection.execute(
                "INSERT OR REPLACE INTO hebei_snapshot (slot, digest, payload) VALUES (1, ?, ?)",
                (previous[0], previous[1]),
            )
            if current:
                connection.execute(
                    "INSERT OR REPLACE INTO hebei_snapshot_prev (slot, digest, payload) VALUES (1, ?, ?)",
                    (current[0], current[1]),
                )
            return previous[0]

    # ---------- 导出与设置 ----------

    def save_export(self, record: ExportRecord) -> ExportRecord:
        with self.connection(write=True) as connection:
            connection.execute(
                "INSERT OR REPLACE INTO hebei_exports (id, payload) VALUES (?, ?)",
                (record.id, record.model_dump_json()),
            )
        return record

    def get_export(self, export_id: str) -> ExportRecord:
        with self.connection() as connection:
            row = connection.execute(
                "SELECT payload FROM hebei_exports WHERE id = ?", (export_id,)
            ).fetchone()
        if row is None:
            raise WorkflowError("找不到这个导出请求。", 404)
        return ExportRecord.model_validate_json(row[0])

    def get_settings(self) -> ModelSettings:
        with self.connection() as connection:
            row = connection.execute(
                "SELECT payload FROM hebei_settings WHERE slot = 1"
            ).fetchone()
        return ModelSettings.model_validate_json(row[0]) if row else ModelSettings()

    def save_settings(self, settings: ModelSettings) -> ModelSettings:
        with self.connection(write=True) as connection:
            connection.execute(
                "INSERT OR REPLACE INTO hebei_settings (slot, payload) VALUES (1, ?)",
                (settings.model_dump_json(),),
            )
        return settings
