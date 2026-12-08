"""方案编辑操作：移动、删除、插入、锁定、排序、按条件剔除，以及版本对比与恢复。

批量删除、整批重排、恢复旧版等破坏性操作先返回变更预览，经确认后生成新版本。
"""
from typing import Any, Literal

from pydantic import BaseModel, Field

from backend.agent.hebei.data import HebeiCatalog
from backend.agent.hebei.models import Plan, PlanItem, WorkflowError
from backend.agent.hebei.rules import MAX_CHOICES, TIERS


class ChangeAction(BaseModel):
    op: Literal["move", "remove", "insert", "lock", "unlock", "sort", "filter_remove"]
    plan_id: str | None = None
    position: int | None = Field(default=None, ge=1)          # move 目标位 / insert 插入位
    item: PlanItem | None = None                               # insert 内容
    by: Literal["tier", "city", "tuition", "reference"] | None = None  # sort 依据
    field: Literal["tuition", "city", "tier", "college"] | None = None  # filter_remove 条件
    threshold: int | None = None
    values: list[str] | None = None


DESTRUCTIVE = {"filter_remove", "sort"}


def needs_confirmation(actions: list[ChangeAction]) -> bool:
    if any(action.op in DESTRUCTIVE for action in actions):
        return True
    removes = sum(1 for action in actions if action.op == "remove")
    return removes >= 3


def _find(items: list[PlanItem], plan_id: str) -> int:
    for index, item in enumerate(items):
        if item.plan_id == plan_id:
            return index
    raise WorkflowError(f"方案中没有 {plan_id} 对应的条目。", 422)


def apply_changes(catalog: HebeiCatalog, items: list[PlanItem],
                  actions: list[ChangeAction]) -> tuple[list[PlanItem], str]:
    result = [item.model_copy(deep=True) for item in items]
    notes: list[str] = []
    for action in actions:
        if action.op == "move":
            if not action.plan_id or action.position is None:
                raise WorkflowError("移动条目需要 plan_id 与目标位置。", 422)
            index = _find(result, action.plan_id)
            item = result.pop(index)
            target = min(action.position, len(result) + 1) - 1
            result.insert(target, item)
            notes.append(f"{item.college_code}·{item.major_code} 移到第 {target + 1} 位")
        elif action.op == "remove":
            if not action.plan_id:
                raise WorkflowError("删除条目需要 plan_id。", 422)
            index = _find(result, action.plan_id)
            item = result.pop(index)
            notes.append(f"移除第 {index + 1} 位 {item.college_code}·{item.major_code}")
        elif action.op == "insert":
            if action.item is None:
                raise WorkflowError("插入条目需要 item。", 422)
            if any(item.plan_id == action.item.plan_id for item in result):
                raise WorkflowError("该条目已在方案中。", 422)
            record = catalog.get_plan(action.item.plan_id)
            if record is None:
                raise WorkflowError("插入的计划不在当前快照中。", 422)
            position = len(result) if action.position is None else min(action.position, len(result) + 1) - 1
            result.insert(position, action.item.model_copy(deep=True))
            notes.append(f"加入 {action.item.college_code}·{action.item.major_code} 第 {position + 1} 位")
        elif action.op in ("lock", "unlock"):
            if not action.plan_id:
                raise WorkflowError("锁定/解锁需要 plan_id。", 422)
            index = _find(result, action.plan_id)
            result[index].locked = action.op == "lock"
            notes.append(("锁定" if action.op == "lock" else "解锁") + f"第 {index + 1} 位")
        elif action.op == "sort":
            locked_positions = {
                index: item for index, item in enumerate(result) if item.locked
            }
            unlocked = [item for item in result if not item.locked]
            if action.by == "tier":
                order = {tier: index for index, tier in enumerate(TIERS)}
                unlocked.sort(key=lambda item: (order.get(item.tier or "", 9), item.plan_id))
            elif action.by == "city":
                unlocked.sort(key=lambda item: (
                    (catalog.get_plan(item.plan_id).city if catalog.get_plan(item.plan_id) else ""),
                    item.plan_id,
                ))
            elif action.by == "tuition":
                unlocked.sort(key=lambda item: (
                    (catalog.get_plan(item.plan_id).tuition or 0) if catalog.get_plan(item.plan_id) else 0,
                    item.plan_id,
                ))
            elif action.by == "reference":
                unlocked.sort(key=lambda item: (
                    (item.reference or {}).get("ratio") if (item.reference or {}).get("ratio") is not None else 9,
                    item.plan_id,
                ))
            else:
                raise WorkflowError("排序依据须为 tier/city/tuition/reference。", 422)
            merged: list[PlanItem] = []
            unlock_iter = iter(unlocked)
            for index in range(len(result)):
                if index in locked_positions:
                    merged.append(locked_positions[index])
                else:
                    merged.append(next(unlock_iter))
            result = merged
            notes.append(f"整批按 {action.by} 重排（锁定条目保持原位）")
        elif action.op == "filter_remove":
            kept: list[PlanItem] = []
            removed = 0
            for item in result:
                record = catalog.get_plan(item.plan_id)
                drop = False
                if action.field == "tuition" and action.threshold is not None:
                    drop = record is not None and record.tuition is not None and record.tuition > action.threshold
                elif action.field == "city" and action.values:
                    drop = record is not None and record.city not in action.values
                elif action.field == "tier" and action.values:
                    drop = item.tier in action.values
                elif action.field == "college" and action.values:
                    drop = record is not None and not any(value in record.college for value in action.values)
                if drop and not item.locked:
                    removed += 1
                else:
                    kept.append(item)
            result = kept
            notes.append(f"按条件剔除 {removed} 条（锁定条目保留）")
        else:
            raise WorkflowError(f"未知操作 {action.op}。", 422)
    if len(result) > MAX_CHOICES:
        raise WorkflowError(f"变更后超过 {MAX_CHOICES} 条上限。", 422)
    return result, "；".join(notes) or "无变更"


def diff_items(before: list[PlanItem], after: list[PlanItem]) -> dict[str, Any]:
    before_map = {item.plan_id: (index, item) for index, item in enumerate(before)}
    after_map = {item.plan_id: (index, item) for index, item in enumerate(after)}
    added = [
        {"plan_id": key, "position": index + 1, "college_code": item.college_code,
         "major_code": item.major_code, "tier": item.tier}
        for key, (index, item) in after_map.items() if key not in before_map
    ]
    removed = [
        {"plan_id": key, "position": index + 1, "college_code": item.college_code,
         "major_code": item.major_code, "tier": item.tier}
        for key, (index, item) in before_map.items() if key not in after_map
    ]
    moved = []
    tier_changed = []
    for key, (index, item) in after_map.items():
        if key in before_map:
            old_index, old_item = before_map[key]
            if old_index != index:
                moved.append({"plan_id": key, "from": old_index + 1, "to": index + 1})
            if old_item.tier != item.tier:
                tier_changed.append({"plan_id": key, "from": old_item.tier, "to": item.tier})
    return {
        "added": added, "removed": removed, "moved": moved, "tier_changed": tier_changed,
        "before_count": len(before), "after_count": len(after),
        "order_changed": [item.plan_id for item in before] != [item.plan_id for item in after],
    }


def restore_version(plan: Plan, target_version: int) -> tuple[list[PlanItem], str]:
    version = plan.version(target_version)
    if target_version == plan.current_version:
        raise WorkflowError("该版本已是当前版本。", 422)
    return (
        [item.model_copy(deep=True) for item in version.items],
        f"恢复版本 {target_version}（{len(version.items)} 条），生成新版本。",
    )
