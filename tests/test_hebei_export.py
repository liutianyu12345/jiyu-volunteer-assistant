"""河北导出模块测试：预览讨论稿判定、xlsx 代号文本、pdf 生成、覆盖保护与原子替换。"""
import tempfile
import unittest
from pathlib import Path

from openpyxl import load_workbook

from backend.agent.hebei import export
from backend.agent.hebei.data import HebeiCatalog
from backend.agent.hebei.models import (
    Fact, Plan, PlanItem, PlanRecord, ReviewItem, ReviewReport,
    SnapshotBundle, SourceRef, WorkflowError,
)
from backend.agent.hebei.rules import RULES_VERSION
from backend.agent.hebei.store import HebeiStore

MAIN_COLUMNS = ["序号", "院校代号", "专业代号", "院校名称", "专业名称", "档位", "入选理由", "锁定"]


def make_bundle() -> SnapshotBundle:
    sources = {
        "src-plan": SourceRef(
            id="src-plan", publisher="河北省教育考试院",
            title="2026年河北省普通高校招生计划（物理科目组合）",
            url="https://www.hebeea.edu.cn/plan2026", published="2026-06-20",
            locator="本科批 物理 P12",
        ),
        "src-guide": SourceRef(
            id="src-guide", publisher="河北省教育考试院",
            title="2026年河北省普通高考志愿填报须知",
            url="https://www.hebeea.edu.cn/guide2026", published="2026-06-18",
        ),
    }
    plans = [
        PlanRecord(plan_id="p-0123-05", college_code="0123", major_code="05",
                   college="河北示例大学", major="计算机科学与技术",
                   batch="本科批", first_subject="物理", quota=30, source_id="src-plan"),
        PlanRecord(plan_id="p-0123-06", college_code="0123", major_code="06",
                   college="河北示例大学", major="软件工程",
                   batch="本科批", first_subject="物理", quota=25, source_id="src-plan"),
        PlanRecord(plan_id="p-0456-01", college_code="0456", major_code="01",
                   college="燕赵示例学院", major="汉语言文学",
                   batch="本科批", first_subject="物理", quota=40, source_id="src-plan"),
        PlanRecord(plan_id="p-0456-02", college_code="0456", major_code="02",
                   college="燕赵示例学院", major="法学",
                   batch="本科批", first_subject="物理", quota=35, source_id="src-plan"),
    ]
    return SnapshotBundle(year=2026, label="导出测试快照", sources=sources, plans=plans)


class HebeiExportTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.base = Path(self.directory.name)
        self.out = self.base / "out"
        self.out.mkdir()
        self.store = HebeiStore(str(self.base / "test.sqlite"))
        self.store.setup()

        bundle = make_bundle()
        bundle_path = self.base / "bundle.json"
        bundle_path.write_text(bundle.model_dump_json(), encoding="utf-8")
        self.catalog = HebeiCatalog(self.store)
        self.catalog.setup(bundle_path)

        self.profile = self.store.create_profile("张同学")

        def fill(profile):
            profile.first_subject = "物理"
            profile.electives = ["化学", "生物"]
            profile.score = Fact(value=600, source="考生确认", confirmed=True)
            profile.rank = Fact(value=20000, source="考生确认", confirmed=True)

        self.profile = self.store.edit_profile(self.profile.id, self.profile.version, fill)

        self.plan = Plan(id="plan-export-test", profile_id=self.profile.id,
                         name="导出测试方案", batch="本科批", round="集中填报",
                         year=2026, first_subject="物理")
        items = [
            PlanItem(plan_id=record.plan_id, college_code=record.college_code,
                     major_code=record.major_code, tier="稳",
                     reason="位次匹配，历史参考充分", locked=index == 0,
                     source_ids=[record.source_id])
            for index, record in enumerate(bundle.plans)
        ]
        self.plan.append_version(items, "初始生成", self.profile.version,
                                 self.catalog.digest, RULES_VERSION)
        self.store.save_new_plan(self.plan)

    # ---------- 辅助 ----------

    def preview(self, format="both", anonymized=True):
        return export.preview_export(self.store, self.catalog, self.plan,
                                     format=format, anonymized=anonymized)

    def write(self, request_id, name, overwrite=False):
        return export.write_export(self.store, self.catalog, request_id,
                                   str(self.out / name), overwrite=overwrite)

    def save_review(self, severities):
        report = ReviewReport(
            review_id="rev-" + "-".join(severities), plan_id=self.plan.id,
            plan_version=self.plan.current_version, profile_version=self.profile.version,
            snapshot_id=self.catalog.digest, rules_version=RULES_VERSION,
            items=[ReviewItem(check=f"检查{index}", severity=severity,
                              evidence=f"证据{index}", suggestion=f"建议{index}",
                              rule_source=RULES_VERSION)
                   for index, severity in enumerate(severities, 1)],
        )
        self.store.save_review(report)
        return report

    @staticmethod
    def main_header_row(sheet):
        for row in sheet.iter_rows():
            if [cell.value for cell in row[:8]] == MAIN_COLUMNS:
                return row[0].row
        raise AssertionError("志愿主表缺少表头行")

    # ---------- 预览 ----------

    def test_stale_preview_does_not_overwrite(self):
        self.save_review(["通过"])
        request_id = self.preview(format="xlsx")["request_id"]
        path=self.out / "保留.xlsx"
        path.write_bytes(b"original")
        self.store.edit_profile(self.profile.id,self.profile.version,lambda p:setattr(p,"label","另一个昵称"))
        with self.assertRaises(WorkflowError) as failure:
            self.write(request_id,path.name,overwrite=True)
        self.assertEqual(failure.exception.status_code,409)
        self.assertEqual(path.read_bytes(),b"original")
        self.assertTrue(self.preview()["discussion_draft"])

    def test_preview_without_review_is_discussion_draft(self):
        result = self.preview()
        self.assertEqual(result["plan_name"], "志愿方案")
        self.assertEqual(result["version"], 1)
        self.assertEqual(result["formats"], ["xlsx", "pdf"])
        self.assertEqual(result["rows"], 4)
        self.assertTrue(result["discussion_draft"])
        self.assertTrue(result["anonymized"])
        self.assertTrue(result["request_id"])
        for fmt in ("xlsx", "pdf"):
            record = self.store.get_export(result["request_id"] + "-" + fmt)
            self.assertEqual(record.path, "")
            self.assertTrue(record.discussion_draft)

    def test_preview_with_pending_review_is_discussion_draft(self):
        self.save_review(["通过", "待核验"])
        self.assertTrue(self.preview()["discussion_draft"])

    def test_preview_with_clean_review_is_not_draft(self):
        self.save_review(["通过", "通过"])
        result = self.preview(format="xlsx")
        self.assertFalse(result["discussion_draft"])
        self.assertEqual(result["formats"], ["xlsx"])
        record = self.store.get_export(result["request_id"])
        self.assertEqual(record.format, "xlsx")
        self.assertFalse(record.discussion_draft)

    def test_preview_rejects_unknown_format(self):
        with self.assertRaises(WorkflowError) as caught:
            self.preview(format="docx")
        self.assertEqual(caught.exception.status_code, 422)

    # ---------- Excel ----------

    def test_xlsx_codes_are_text_with_leading_zeros(self):
        request_id = self.preview(format="xlsx")["request_id"]
        result = self.write(request_id, "志愿表.xlsx")
        self.assertEqual(result["paths"], [str(self.out / "志愿表.xlsx")])
        workbook = load_workbook(self.out / "志愿表.xlsx")
        self.assertEqual(workbook.sheetnames, ["志愿主表", "审核明细", "资料来源"])
        sheet = workbook["志愿主表"]
        header = self.main_header_row(sheet)
        colleges, majors = [], []
        for offset in range(1, 5):
            college_cell = sheet.cell(row=header + offset, column=2)
            major_cell = sheet.cell(row=header + offset, column=3)
            self.assertIsInstance(college_cell.value, str)
            self.assertIsInstance(major_cell.value, str)
            self.assertEqual(college_cell.number_format, "@")
            self.assertEqual(major_cell.number_format, "@")
            colleges.append(college_cell.value)
            majors.append(major_cell.value)
        self.assertEqual(colleges, ["0123", "0123", "0456", "0456"])
        self.assertEqual(majors, ["05", "06", "01", "02"])
        self.assertEqual(sheet.cell(row=header + 1, column=8).value, "是")
        self.assertEqual(sheet.cell(row=header + 2, column=8).value, "否")
        self.assertEqual(sheet.cell(row=header + 1, column=4).value, "河北示例大学")

    def test_xlsx_draft_banner_and_anonymous_label(self):
        request_id = self.preview(format="xlsx")["request_id"]
        self.write(request_id, "匿名.xlsx")
        sheet = load_workbook(self.out / "匿名.xlsx")["志愿主表"]
        self.assertEqual(sheet.cell(row=1, column=1).value, export.DRAFT_BANNER)
        values = [cell.value for row in sheet.iter_rows() for cell in row if cell.value]
        self.assertIn("匿名考生", values)
        self.assertNotIn("张同学", values)
        self.assertIn("未审核", values)
        self.assertTrue(any(isinstance(value, str) and self.catalog.digest[:8] in value
                            for value in values))

    def test_family_export_opt_in_confirmed_values(self):
        for hide in [True, False]:
            result = export.preview_export(self.store, self.catalog, self.plan,
                                           format="xlsx", anonymized=True, hide_scores=hide)
            name = f"sample-{hide}.xlsx"
            self.write(result["request_id"], name)
            book = load_workbook(self.out / name)
            content = " ".join(str(c.value) for sheet in book for row in sheet for c in row)
            self.assertNotIn(self.profile.label, content)
            self.assertNotIn(self.plan.name, content)
            self.assertEqual("总分 600" in content, not hide)
            self.assertEqual("位次 20000" in content, not hide)
            book.close()

    def test_xlsx_non_anonymized_uses_profile_label(self):
        request_id = self.preview(format="xlsx", anonymized=False)["request_id"]
        self.write(request_id, "实名.xlsx")
        sheet = load_workbook(self.out / "实名.xlsx")["志愿主表"]
        values = [cell.value for row in sheet.iter_rows() for cell in row if cell.value]
        self.assertIn("张同学", values)

    def test_xlsx_review_and_source_sheets(self):
        self.save_review(["通过", "待核验", "风险"])
        request_id = self.preview(format="xlsx")["request_id"]
        self.write(request_id, "审核.xlsx")
        workbook = load_workbook(self.out / "审核.xlsx")
        detail = workbook["审核明细"]
        texts = [cell.value for row in detail.iter_rows() for cell in row if cell.value]
        self.assertIn("检查2", texts)
        self.assertIn("待核验", texts)
        self.assertNotIn("证据2", texts)
        self.assertNotIn("建议2", texts)
        sources = workbook["资料来源"]
        source_texts = [cell.value for row in sources.iter_rows() for cell in row if cell.value]
        self.assertIn("河北省教育考试院", source_texts)
        self.assertIn("https://www.hebeea.edu.cn/plan2026", source_texts)
        self.assertIn("本科批 物理 P12", source_texts)
        self.assertEqual(workbook["志愿主表"].cell(row=1, column=1).value, export.DRAFT_BANNER)

    def test_xlsx_no_review_sheet_says_unreviewed(self):
        request_id = self.preview(format="xlsx")["request_id"]
        self.write(request_id, "未审核.xlsx")
        detail = load_workbook(self.out / "未审核.xlsx")["审核明细"]
        self.assertEqual(detail.cell(row=1, column=1).value, "未审核")

    # ---------- PDF ----------

    def test_pdf_generated_and_nonempty(self):
        request_id = self.preview(format="pdf")["request_id"]
        result = self.write(request_id, "志愿表.pdf")
        target = self.out / "志愿表.pdf"
        self.assertEqual(result["paths"], [str(target)])
        self.assertEqual(result["export"].format, "pdf")
        contents = target.read_bytes()
        self.assertTrue(contents.startswith(b"%PDF"))
        self.assertGreater(len(contents), 1000)

    def test_pdf_with_review_builds(self):
        self.save_review(["阻断", "待核验", "通过"])
        request_id = self.preview(format="pdf")["request_id"]
        self.write(request_id, "审核.pdf")
        contents = (self.out / "审核.pdf").read_bytes()
        self.assertTrue(contents.startswith(b"%PDF"))
        self.assertGreater(len(contents), 1000)

    # ---------- both / 覆盖保护 / 一次性授权 / 原子替换 ----------

    def test_both_formats_write_two_files(self):
        request_id = self.preview()["request_id"]
        result = self.write(request_id, "志愿表")
        xlsx, pdf = self.out / "志愿表.xlsx", self.out / "志愿表.pdf"
        self.assertEqual(result["paths"], [str(xlsx), str(pdf)])
        self.assertTrue(xlsx.is_file() and pdf.is_file())
        self.assertEqual(result["export"].format, "xlsx")
        self.assertEqual(result["export"].path, str(xlsx))
        self.assertEqual(self.store.get_export(request_id + "-pdf").path, str(pdf))

    def test_existing_target_needs_overwrite(self):
        target = self.out / "已存在.xlsx"
        target.write_bytes(b"old-content")
        request_id = self.preview(format="xlsx")["request_id"]
        with self.assertRaises(WorkflowError) as caught:
            self.write(request_id, "已存在.xlsx")
        error = caught.exception
        self.assertEqual(error.status_code, 409)
        self.assertTrue(getattr(error, "needs_overwrite", False))
        self.assertIn("已存在", str(error))
        self.assertEqual(target.read_bytes(), b"old-content")
        self.assertEqual(self.store.get_export(request_id).path, "")
        # 确认覆盖后原子替换，内容正确且无临时文件残留。
        result = self.write(request_id, "已存在.xlsx", overwrite=True)
        self.assertEqual(result["export"].path, str(target))
        sheet = load_workbook(target)["志愿主表"]
        header = self.main_header_row(sheet)
        self.assertEqual(sheet.cell(row=header + 1, column=2).value, "0123")
        leftovers = [p.name for p in self.out.iterdir() if p.name.startswith(".hebei-export-")]
        self.assertEqual(leftovers, [])

    def test_authorization_is_one_time(self):
        request_id = self.preview(format="xlsx")["request_id"]
        self.write(request_id, "一次.xlsx")
        with self.assertRaises(WorkflowError) as caught:
            self.write(request_id, "一次.xlsx", overwrite=True)
        self.assertEqual(caught.exception.status_code, 409)
        self.assertIn("已使用", str(caught.exception))

    def test_both_authorization_is_one_time(self):
        request_id = self.preview()["request_id"]
        self.write(request_id, "双格式")
        with self.assertRaises(WorkflowError) as caught:
            self.write(request_id, "双格式", overwrite=True)
        self.assertEqual(caught.exception.status_code, 409)

    def test_unknown_request_is_404(self):
        with self.assertRaises(WorkflowError) as caught:
            self.write("no-such-request", "x.xlsx")
        self.assertEqual(caught.exception.status_code, 404)

    def test_missing_directory_is_422(self):
        request_id = self.preview(format="xlsx")["request_id"]
        with self.assertRaises(WorkflowError) as caught:
            export.write_export(self.store, self.catalog, request_id,
                                str(self.base / "不存在目录" / "x.xlsx"))
        self.assertEqual(caught.exception.status_code, 422)


if __name__ == "__main__":
    unittest.main()