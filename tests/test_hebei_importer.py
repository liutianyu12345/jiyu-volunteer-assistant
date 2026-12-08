# -*- coding: utf-8 -*-
"""导入器测试：CSV/Excel 解析、前导零、待核验、差异与合并。"""
import io
import tempfile
import unittest
from pathlib import Path

from openpyxl import Workbook

from backend.agent.hebei import importer
from backend.agent.hebei.data import HebeiCatalog
from backend.agent.hebei.models import SourceRef, WorkflowError
from backend.agent.hebei.store import HebeiStore

SOURCE = SourceRef(id="src-imp", publisher="测试考试院", title="测试计划册",
                   url="https://example.com/plan")

CSV_TEXT = (
    "院校代号,专业代号,院校名称,专业名称,批次,科类,计划数,学费,选科要求,备注\n"
    "0123,05,测试大学,计算机科学与技术,本科批,物理,5,5000,化学,含前导零\n"
    "123,6,测试大学,软件工程,本科批,物理,3,6000,不限,\n"
    "0123,07,测试大学,护理学,本科批,物理,,5000,化学或生物,计划数缺失\n"
)


class ImporterTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.store = HebeiStore(str(Path(self.directory.name) / "test.sqlite"))
        self.store.setup()
        self.catalog = HebeiCatalog(self.store)

    def test_csv_leading_zeros_and_pending(self):
        rows, fmt = importer.parse_upload("plans.csv", CSV_TEXT.encode("utf-8"))
        self.assertEqual(fmt, "CSV")
        plans, problems = importer.parse_plan_rows(rows, SOURCE.id)
        self.assertEqual(len(plans), 3)
        self.assertEqual(plans[0].college_code, "0123")
        self.assertEqual(plans[0].major_code, "05")
        self.assertEqual(plans[1].college_code, "0123")  # 数字自动补零
        self.assertEqual(plans[1].major_code, "06")
        self.assertEqual(plans[0].elective_rule.type, "单科")
        self.assertEqual(plans[2].elective_rule.type, "满足任一")
        self.assertEqual(plans[2].status, "pending")  # 计划数缺失
        self.assertEqual(problems, [])

    def test_excel_roundtrip(self):
        workbook = Workbook()
        sheet = workbook.active
        sheet.append(["院校代号", "专业代号", "院校名称", "专业名称", "批次", "科类", "计划数"])
        sheet.append(["0021", "01", "测试大学", "汉语言文学", "本科批", "历史", 4])
        buffer = io.BytesIO()
        workbook.save(buffer)
        rows, fmt = importer.parse_upload("plans.xlsx", buffer.getvalue())
        self.assertEqual(fmt, "Excel")
        plans, _ = importer.parse_plan_rows(rows, SOURCE.id)
        self.assertEqual(plans[0].college_code, "0021")
        self.assertEqual(plans[0].major_code, "01")
        self.assertEqual(plans[0].first_subject, "历史")
        self.assertEqual(plans[0].status, "active")

    def test_pdf_rejected(self):
        with self.assertRaises(WorkflowError):
            importer.parse_upload("plans.pdf", b"%PDF-1.4")

    def test_merge_and_diff(self):
        rows, _ = importer.parse_upload("plans.csv", CSV_TEXT.encode("utf-8"))
        plans, _ = importer.parse_plan_rows(rows, SOURCE.id)
        merged = importer.merge_plans(None, plans, SOURCE)
        self.assertEqual(len(merged.plans), 3)
        diff = importer.diff_bundles(None, merged)
        self.assertEqual(diff["added"], 3)
        self.assertEqual(diff["counts"]["本科批-物理"], 3)
        # 再导入同键不同计划数 → changed
        rows2, _ = importer.parse_upload(
            "plans.csv",
            CSV_TEXT.replace("计算机科学与技术,本科批,物理,5", "计算机科学与技术,本科批,物理,8").encode("utf-8"),
        )
        plans2, _ = importer.parse_plan_rows(rows2, SOURCE.id)
        merged2 = importer.merge_plans(merged, plans2, SOURCE)
        diff2 = importer.diff_bundles(merged, merged2)
        self.assertEqual(diff2["changed"], 1)
        self.assertEqual(diff2["added"], 0)

    def test_invalid_json_bundle(self):
        with self.assertRaises(WorkflowError):
            importer.parse_bundle(b'{"year": 2026}')


if __name__ == "__main__":
    unittest.main()
