import hashlib
import re
import unicodedata
from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, HttpUrl, field_validator, model_validator

from backend.agent.conversation import score_values
from backend.agent.store import DraftStore

FirstSubject = Literal["物理", "历史"]
Elective = Literal["思想政治", "地理", "化学", "生物"]
ELECTIVES = ("思想政治", "地理", "化学", "生物")
BUNDLE = Path(__file__).resolve().parents[1] / "data" / "jiangsu_2026.json"

# Expand common interest terms to the program names used by the published plans.
KEYWORD_ALIASES = {
    "编程": ("计算机", "软件工程", "人工智能", "信息安全", "物联网", "网络工程"),
    "数据分析": ("数据", "统计", "信息与计算科学", "经济统计"),
    "写作": ("汉语言", "新闻", "广告", "网络与新媒体"),
    "医学": ("医学", "护理", "药学", "生物医"),
}


class OfficialSource(BaseModel):
    publisher: str
    title: str
    url: HttpUrl


class RankReference(BaseModel):
    year: int
    level: Literal["专业录取", "专业组投档"]
    score: int = Field(gt=0, le=750)
    rank: int | None = Field(default=None, gt=0)
    rank_low: int | None = Field(default=None, gt=0)
    rank_source: str | None = None
    source: str
    locator: str | None = None

    @model_validator(mode="after")
    def check_rank(self):
        if self.rank_low is not None and (
            self.rank is None or self.rank_low > self.rank or not self.rank_source
        ):
            raise ValueError("Invalid score-based rank band")
        return self


class OfficialPlan(BaseModel):
    college: str
    first_subject: FirstSubject
    group_code: str = Field(pattern=r"^\d{2}$")
    major_code: str | None = Field(default=None, pattern=r"^[0-9A-Z]{1,3}$")
    major: str = Field(min_length=1)
    required_electives: set[Elective] = Field(max_length=2)
    quota: int = Field(gt=0)
    notes: str = ""
    reference: RankReference | None = None


class OfficialCollege(BaseModel):
    name: str
    city: str
    source: str


class OfficialBundle(BaseModel):
    year: Literal[2026]
    province: Literal["江苏"]
    batch: Literal["普通类本科批"]
    sources: dict[str, OfficialSource]
    colleges: dict[str, OfficialCollege]
    plans: list[OfficialPlan] = Field(min_length=1)

    @model_validator(mode="after")
    def check_references(self):
        keys = set()
        for school in self.colleges.values():
            if school.source not in self.sources:
                raise ValueError(f"Missing plan source for {school.name}")
        for plan in self.plans:
            key = (plan.college, plan.first_subject, plan.group_code, plan.major_code or plan.major)
            if key in keys or plan.college not in self.colleges:
                raise ValueError(f"Invalid or duplicate Jiangsu plan {key}")
            keys.add(key)
            if plan.reference and (
                plan.reference.year > self.year or plan.reference.source not in self.sources
                or (plan.reference.rank_source and plan.reference.rank_source not in self.sources)
            ):
                raise ValueError(f"Invalid rank source for {plan.major}")
        return self


class ResearchProfile(BaseModel):
    first_subject: FirstSubject | None = None
    electives: list[Elective] = Field(default_factory=list, max_length=2)
    rank: int | None = Field(default=None, gt=0, le=9_999_999)
    keyword: str = Field(default="", max_length=80)
    college: str = Field(default="", max_length=24)

    def advance(self, message: str) -> tuple[str, list[str]]:
        text = unicodedata.normalize("NFKC", message)
        subject_text = re.split(r"想看|想了解|喜欢|感兴趣|关注|考虑|位次|排名", text, maxsplit=1)[0]
        first_match = re.search(
            r"(?:首选(?:科目)?(?:是|为|[:\s])?|我是|我选)\s*(物理|历史)|"
            r"^(物理|历史)(?:类|$|[,\s+，、])|(物理|历史)类",
            subject_text,
        )
        first = next((value for value in first_match.groups() if value), None) if first_match else None
        electives = [
            name for name in ELECTIVES
            if name in subject_text or (name == "思想政治" and "政治" in subject_text)
        ]
        if first:
            self.first_subject = first
        if len(electives) == 2:
            self.electives = electives
        elif len(electives) == 1 and electives[0] not in self.electives:
            if len(self.electives) == 2:
                return "当前已有两门再选科目。请把调整后的两门一起告诉我，或直接修改下面的筛选条件。", []
            self.electives.append(electives[0])
        elif len(electives) > 2:
            return "再选科目需要两门。请告诉我最终确认的两门，或在下面直接勾选。", []

        rank_in_ten_thousands = re.search(r"(?:位次|排名)(?:大约|大概|是|为|[:\s])*([0-9]{1,3}(?:\.[0-9]{1,4})?)\s*万", text)
        if rank_in_ten_thousands:
            rank = int(Decimal(rank_in_ten_thousands[1]) * 10_000)
            if rank > 0:
                self.rank = rank
        else:
            ranks = score_values(text)["rank"]
            if len(ranks) == 1:
                self.rank = next(iter(ranks))

        interest = re.search(r"(?:感兴趣的是|想了解|想看|喜欢|关注|考虑)\s*([^，,。；;！？!？]+)", text)
        if interest is None:
            interest = re.search(r"对([^，,。；;！？!？]+)感兴趣", text)
        if interest:
            self.keyword = re.sub(r"(?:相关专业|专业方向|专业|方向)$", "", interest[1].strip())[:80]
        elif not first and not electives and not self.keyword and text in KEYWORD_ALIASES:
            self.keyword = text

        if not self.first_subject:
            return "先确认首选科目。你选的是物理还是历史？", ["物理", "历史"]
        if len(self.electives) != 2:
            known = f"已记录再选{self.electives[0]}。另一门是什么？" if self.electives else "你的两门再选科目是什么？"
            return known, [name for name in ELECTIVES if name not in self.electives]
        subjects = self.first_subject + "、" + "、".join(self.electives)
        if self.rank is None:
            return f"选科已填入：{subjects}。如果知道江苏同科类位次，可以发给我。也可以直接筛选。", []
        return f"已填入{subjects}，位次 {self.rank:,}。可以补充想看的专业，或直接筛选并查看官方依据。", []


class RecommendationQuery(BaseModel):
    first_subject: FirstSubject
    electives: list[Elective] = Field(min_length=2, max_length=2)
    rank: int | None = Field(default=None, gt=0, le=9_999_999)
    college: str = Field(default="", max_length=24)
    keyword: str = Field(default="", max_length=80)
    page: int = Field(default=1, ge=1, le=100)

    @field_validator("electives")
    @classmethod
    def check_distinct(cls, value):
        if len(set(value)) != 2:
            raise ValueError("请选择两门不同的再选科目")
        return value


class JiangsuCatalog:
    page_size = 8

    def __init__(self, store: DraftStore):
        self.store = store
        self.info: dict = {}
        self.colleges: dict[str, OfficialCollege] = {}
        self.sources: dict[str, OfficialSource] = {}

    def setup(self, path: Path = BUNDLE) -> None:
        contents = path.read_bytes()
        digest = hashlib.sha256(contents).hexdigest()
        bundle = OfficialBundle.model_validate_json(contents)
        with self.store.connection() as connection:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS jiangsu_dataset (
                    slot INTEGER PRIMARY KEY CHECK (slot = 1),
                    digest TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS jiangsu_plans (
                    first_subject TEXT NOT NULL,
                    college TEXT NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS jiangsu_plan_filter
                    ON jiangsu_plans (first_subject, college);
            """)
        with self.store.connection(write=True) as connection:
            installed = connection.execute("SELECT digest FROM jiangsu_dataset WHERE slot = 1").fetchone()
            if installed is None or installed[0] != digest:
                connection.execute("DELETE FROM jiangsu_plans")
                connection.executemany(
                    "INSERT INTO jiangsu_plans (first_subject, college, payload) VALUES (?, ?, ?)",
                    [(plan.first_subject, plan.college, plan.model_dump_json()) for plan in bundle.plans],
                )
                connection.execute(
                    "INSERT OR REPLACE INTO jiangsu_dataset (slot, digest) VALUES (1, ?)", (digest,)
                )
        self.colleges, self.sources = bundle.colleges, bundle.sources
        self.info = {
            "year": bundle.year, "province": bundle.province, "batch": bundle.batch,
            "row_count": len(bundle.plans), "electives": ELECTIVES,
            "colleges": [
                {"id": key, "name": school.name, "city": school.city}
                for key, school in bundle.colleges.items()
            ],
        }

    def recommend(self, query: RecommendationQuery) -> dict:
        params = [query.first_subject]
        statement = "SELECT payload FROM jiangsu_plans WHERE first_subject = ?"
        if query.college:
            statement += " AND college = ?"
            params.append(query.college)
        with self.store.connection() as connection:
            plans = [OfficialPlan.model_validate_json(row[0]) for row in connection.execute(statement, params)]

        electives = set(query.electives)
        keywords = list(dict.fromkeys(re.findall(r"[\w]+", unicodedata.normalize("NFKC", query.keyword).casefold())))
        results = []
        for plan in plans:
            if not plan.required_electives <= electives:
                continue
            college = self.colleges[plan.college]
            searchable = unicodedata.normalize("NFKC", f"{college.name} {college.city} {plan.major}").casefold()
            matched = [
                keyword for keyword in keywords
                if any(term in searchable for term in (keyword, *KEYWORD_ALIASES.get(keyword, ())))
            ]
            if keywords and not matched:
                continue
            reference = plan.reference
            rank_difference = None
            if reference and reference.rank is not None and query.rank is not None:
                low = reference.rank_low or reference.rank
                nearest = max(low, min(query.rank, reference.rank))
                rank_difference = nearest - query.rank
            group = self._card(plan, college, matched, rank_difference)
            sort_key = (
                -len(matched), rank_difference is None, abs(rank_difference or 0),
                college.name, plan.group_code, plan.major_code or plan.major,
            )
            results.append((sort_key, group))

        results.sort(key=lambda result: result[0])
        start = (query.page - 1) * self.page_size
        return {
            "total": len(results), "page": query.page, "page_size": self.page_size,
            "items": [card for _, card in results[start:start + self.page_size]],
        }

    def _card(self, plan: OfficialPlan, college: OfficialCollege,
              matched: list[str], rank_difference: int | None) -> dict:
        row = plan.model_dump(mode="json", exclude={"reference"})
        row.update({
            "college": college.name, "city": college.city, "matched_keywords": matched,
            "required_electives": [subject for subject in ELECTIVES if subject in plan.required_electives],
            "source": self.sources[college.source].model_dump(mode="json"),
            "reference": None,
        })
        if plan.reference:
            row["reference"] = {
                **plan.reference.model_dump(),
                "source": self.sources[plan.reference.source].model_dump(mode="json"),
                "rank_source": self.sources[plan.reference.rank_source].model_dump(mode="json")
                if plan.reference.rank_source else None,
                "rank_difference": rank_difference,
            }
        return row
