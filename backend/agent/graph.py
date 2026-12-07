import asyncio
import secrets
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph

from backend.agent.browser import AdmissionBrowser
from backend.agent.catalog import validate_choices
from backend.agent.conversation import converse
from backend.agent.state import ChoiceCheck, Draft, Review, WorkflowError
from backend.agent.store import DraftStore


class WorkflowState(TypedDict, total=False):
    action: Literal["preview", "submit", "chat"]
    draft: Draft
    approval_token: str
    screenshot: str | None
    message: str
    reply: str
    suggestions: list[dict]


def build_admissions_graph(store: DraftStore, browser: AdmissionBrowser):
    def validate(state: WorkflowState) -> dict:
        draft = state["draft"]
        validate_choices(draft.choices)
        return {}

    async def preview(state: WorkflowState) -> dict:
        draft = state["draft"]
        store.event(draft.id, "正在打开模拟站并填写志愿。")
        actual, screenshot = await browser.preview(draft.id, draft.choices)
        checks = []
        for index, value in enumerate(actual):
            expected = draft.choices[index] if index < len(draft.choices) else None
            if expected is not None or value is not None:
                checks.append(ChoiceCheck(
                    order=index + 1, expected=expected, actual=value, matches=expected == value,
                ))

        def save_review(current: Draft) -> None:
            if current.revision != draft.revision:
                raise WorkflowError("预填期间草稿已更新，请重新预填。")
            current.review = Review(
                revision=draft.revision, review_id=secrets.token_urlsafe(16), checks=checks,
            )
            current.status = "review"

        updated = store.edit(draft.id, save_review)
        store.event(
            draft.id, "逐项回读通过，等待人工确认。" if updated.review.passed
            else "发现网页选项与草稿不一致，请查看核对结果。",
        )
        return {"draft": updated, "screenshot": screenshot}

    async def submit(state: WorkflowState) -> dict:
        draft = state["draft"]
        token = state["approval_token"]
        store.event(draft.id, "已确认当前版本，正在回读并提交。")
        try:
            number = await browser.submit(draft.id, draft.choices, token)
        except (WorkflowError, asyncio.CancelledError) as error:
            updated = store.release(draft.id, token, invalidate=True)
            if not updated.receipt or isinstance(error, asyncio.CancelledError):
                raise
            store.event(draft.id, "模拟站已收件，已从提交记录核对回执。")
            return {"draft": updated}
        updated = store.get(draft.id)
        if not updated.receipt or updated.receipt.number != number:
            raise WorkflowError("网页回执与模拟站记录不一致，请查询当前提交状态。", 502)
        store.event(draft.id, "已收到模拟站回执。")
        return {"draft": updated}

    def chat(state: WorkflowState) -> dict:
        def update(draft: Draft) -> None:
            nonlocal reply, suggestions
            reply, suggestions = converse(draft, state["message"])

        reply, suggestions = "", []
        draft = store.edit(state["draft"].id, update)
        return {"draft": draft, "reply": reply, "suggestions": suggestions}

    workflow = StateGraph(WorkflowState)
    workflow.add_node("chat", chat)
    workflow.add_node("validate", validate)
    workflow.add_node("preview", preview)
    workflow.add_node("submit", submit)
    workflow.add_conditional_edges(START, lambda state: state["action"], {
        "preview": "validate", "submit": "submit", "chat": "chat",
    })
    workflow.add_edge("validate", "preview")
    workflow.add_edge("preview", END)
    workflow.add_edge("submit", END)
    workflow.add_edge("chat", END)
    return workflow.compile()
