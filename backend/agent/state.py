from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

MAX_CHOICES = 5


class WorkflowError(Exception):
    def __init__(self, message: str, status_code: int = 409):
        super().__init__(message)
        self.status_code = status_code


class Choice(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    college_id: str = Field(min_length=1, max_length=16)
    major_id: str = Field(min_length=1, max_length=16)


class ChoiceCheck(BaseModel):
    order: int
    expected: Choice | None
    actual: Choice | None
    matches: bool


class Review(BaseModel):
    revision: int
    review_id: str
    checks: list[ChoiceCheck]

    @property
    def passed(self) -> bool:
        return bool(self.checks) and all(check.matches for check in self.checks)


class Receipt(BaseModel):
    number: str
    submitted_at: str
    choices: list[Choice]


class ScoreFact(BaseModel):
    value: int
    source: Literal["photo", "conversation", "manual"]
    confirmed: bool


class Draft(BaseModel):
    id: str
    revision: int = 0
    status: Literal["collecting", "review", "submitting", "submitted"] = "collecting"
    choices: list[Choice] = Field(default_factory=list)
    score: ScoreFact | None = None
    rank: ScoreFact | None = None
    interests: set[str] = Field(default_factory=set)
    excluded_interests: set[str] = Field(default_factory=set)
    popular: bool = False
    career: str = ""
    city: str = ""
    expecting: Literal["interest", "career", "city", "major", "school"] | None = None
    pending_college: str | None = None
    pending_major: str | None = None
    pending_order: int | None = None
    review: Review | None = None
    receipt: Receipt | None = None

    def invalidate_review(self) -> None:
        self.revision += 1
        self.status = "collecting"
        self.review = None

    def ensure_editable(self) -> None:
        if self.status in ("submitting", "submitted"):
            raise WorkflowError("这份志愿已进入提交流程，请查看当前状态。")
