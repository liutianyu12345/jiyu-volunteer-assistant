"""河北方案导出：预览授权（一次性 secrets id）、Excel/PDF 生成与原子落盘。

供 api.py 接线：
- preview_export(store, catalog, plan, version_number=None, format="both", anonymized=True) -> dict
  返回契约 preview 字段 {request_id, plan_name, version, formats, discussion_draft, rows, anonymized}。
- write_export(store, catalog, export_id, path, overwrite=False) -> {"export": ExportRecord, "paths": [str, ...]}
  format=both 时生成 .xlsx/.pdf 两个文件，ExportRecord.path 记录主文件（xlsx）。
  目标已存在且 overwrite=False 时抛 WorkflowError(409)，异常附 needs_overwrite=True，
  api 层转成 {detail, needs_overwrite: true}。一次授权只允许写入一次。

隐私：匿名导出用「考生」+档案 id 前 4 位标签；不读取模型设置，文件不含 API Key、
身份证、考生号等个人身份信息。代号一律文本，保留前导零。
"""
import io
import os
import secrets
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen import canvas as pdfcanvas
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from backend.agent.hebei.data import HebeiCatalog
from backend.agent.hebei.models import ExportRecord, Plan, WorkflowError
from backend.agent.hebei.store import HebeiStore

FORMATS = ("xlsx", "pdf", "both")
MAIN_COLUMNS = ["序号", "院校代号", "专业代号", "院校名称", "专业名称", "档位", "入选理由", "锁定"]
REVIEW_COLUMNS = ["检查项", "志愿序号", "级别", "证据", "建议", "规则来源"]
SOURCE_COLUMNS = ["来源ID", "发布机构", "标题", "链接", "发布时间", "定位"]
DRAFT_BANNER = "讨论稿（仅供讨论，填报前须核对）"
PDF_FONT = "STSong-Light"

# CID 字体无需随包携带字体文件即可显示中文。
pdfmetrics.registerFont(UnicodeCIDFont(PDF_FONT))


def _formats_of(format: str) -> list[str]:
    if format not in FORMATS:
        raise WorkflowError("导出格式须为 xlsx / pdf / both。", 422)
    return ["xlsx", "pdf"] if format == "both" else [format]


# ---------- 预览与授权 ----------

def export_binding(store, catalog, plan, version):
    from .review import review_status, RULES_VERSION
    profile = store.get_profile(plan.profile_id)
    report = store.latest_review(plan.id, version.version)
    if not version.items:
        raise WorkflowError("请先补充志愿，空方案无法导出。", 422)
    return dict(current_version=plan.current_version, profile_version=profile.version,
                snapshot_id=catalog.digest, rules_version=RULES_VERSION,
                review_id=report.review_id if report else None,
                status=review_status(plan, profile, catalog, report))


def validate_preview(store, catalog, record):
    plan = store.get_plan(record.plan_id)
    if record.binding != export_binding(store, catalog, plan, plan.version(record.plan_version)):
        raise WorkflowError("审核或数据已变化，请重新预览导出。", 409)


def preview_export(store: HebeiStore, catalog: HebeiCatalog, plan: Plan,
                   version_number: int | None = None, format: str = "both",
                   anonymized: bool = True, hide_scores: bool = True, draft: bool = False) -> dict:
    """生成导出请求并保存 ExportRecord（path 为空），返回契约 preview 字段。

    discussion_draft：该版本无绑定审核，或审核含「待核验」项。
    format=both 时保存两条记录，id 为 request_id-xlsx / request_id-pdf；
    单格式时记录 id 即 request_id。
    """
    version = plan.version(version_number)
    review = store.latest_review(plan.id, version.version)
    binding = export_binding(store, catalog, plan, version)
    discussion_draft = draft or binding["status"] != "已审核"
    formats = _formats_of(format)
    request_id = secrets.token_urlsafe(16)
    for fmt in formats:
        record_id = request_id if len(formats) == 1 else f"{request_id}-{fmt}"
        store.save_export(ExportRecord(
            id=record_id, plan_id=plan.id, plan_version=version.version,
            binding=binding, hide_scores=hide_scores, format=fmt, anonymized=bool(anonymized), discussion_draft=discussion_draft,
        ))
    return {
        "request_id": request_id,
        "plan_name": "志愿方案" if anonymized else plan.name,
        "status": binding["status"],
        "version": version.version,
        "formats": formats,
        "discussion_draft": discussion_draft,
        "rows": len(version.items),
        "hide_scores": hide_scores,
        "anonymized": bool(anonymized),
    }


def _resolve_records(store: HebeiStore, export_id: str) -> list[ExportRecord]:
    """接受单格式记录 id，或 both 请求的 request_id（展开为 xlsx、pdf 两条）。"""
    try:
        return [store.get_export(export_id)]
    except WorkflowError as error:
        if error.status_code != 404:
            raise
    records: list[ExportRecord] = []
    for fmt in ("xlsx", "pdf"):
        try:
            records.append(store.get_export(f"{export_id}-{fmt}"))
        except WorkflowError as error:
            if error.status_code != 404:
                raise
    if not records:
        raise WorkflowError("找不到这个导出请求。", 404)
    return records


def _context(store: HebeiStore, catalog: HebeiCatalog, record: ExportRecord) -> dict:
    plan = store.get_plan(record.plan_id)
    version = plan.version(record.plan_version)
    profile = store.get_profile(plan.profile_id)
    review = store.latest_review(plan.id, version.version)
    bundle = catalog.require_bundle()
    student_label = "匿名考生" if record.anonymized else profile.label
    if not record.hide_scores:
        facts = [f"{label} {fact.value}" for label, fact in
                 (("总分", profile.score), ("位次", profile.rank)) if fact and fact.confirmed]
        student_label = "　".join([student_label, *facts])
    rows = []
    for index, item in enumerate(version.items, 1):
        data = catalog.get_plan(item.plan_id)
        rows.append({
            "order": index,
            "college_code": item.college_code,
            "major_code": item.major_code,
            "college": data.college if data else "",
            "major": data.major if data else "",
            "tier": item.tier or "",
            "reason": "请查阅审核清单" if record.anonymized or record.hide_scores else item.reason,
            "locked": "是" if item.locked else "否",
        })
    if (record.anonymized or record.hide_scores) and review:
        review = review.model_copy(update={"review_id": "匿名", "items": [
            i.model_copy(update={"evidence": "已隐藏个人信息", "suggestion": "请本人对照原方案核查"})
            for i in review.items
        ]})
    if review is None:
        review_status = "未审核"
    elif review.blocked:
        review_status = "已审核（含阻断）"
    elif review.pending:
        review_status = "已审核（含待核验）"
    else:
        review_status = "已审核"
    return {
        "plan": plan,
        "version": version,
        "review": review,
        "bundle": bundle,
        "rows": rows,
        "meta": {
            "plan_name": "志愿方案" if record.anonymized else plan.name,
            "version": version.version,
            "batch_line": f"{plan.batch} · {plan.round} · {plan.year}年 · {plan.first_subject}",
            "digest_short": (catalog.digest or version.snapshot_id)[:8],
            "review_status": record.binding["status"] if record.binding else review_status,
            "data_time": catalog.last_checked or version.created_at,
            "student_label": student_label,
            "discussion_draft": record.discussion_draft,
        },
    }


# ---------- Excel ----------

def _build_xlsx(context: dict) -> bytes:
    meta, rows, review, bundle = (context[k] for k in ("meta", "rows", "review", "bundle"))
    workbook = Workbook()
    main = workbook.active
    main.title = "志愿主表"
    bold = Font(bold=True)

    cursor = 1
    if meta["discussion_draft"]:
        banner = main.cell(row=cursor, column=1, value=DRAFT_BANNER)
        banner.font = Font(bold=True, size=14, color="9C0006")
        banner.fill = PatternFill("solid", fgColor="FFC7CE")
        main.merge_cells(start_row=cursor, start_column=1, end_row=cursor, end_column=len(MAIN_COLUMNS))
        cursor += 1
    title = main.cell(row=cursor, column=1, value=f"{meta['plan_name']}（版本 {meta['version']}）")
    title.font = Font(bold=True, size=13)
    cursor += 1
    for label, value in (
        ("批次/轮次/年份/科类", meta["batch_line"]),
        ("考生", meta["student_label"]),
        ("快照 digest", meta["digest_short"]),
        ("审核状态", meta["review_status"]),
        ("数据时间", meta["data_time"]),
    ):
        main.cell(row=cursor, column=1, value=label).font = bold
        main.cell(row=cursor, column=2, value=value)
        cursor += 1
    cursor += 1  # 空行

    header_row = cursor
    for column, name in enumerate(MAIN_COLUMNS, 1):
        main.cell(row=header_row, column=column, value=name).font = bold
    for offset, row in enumerate(rows, 1):
        values = [row["order"], row["college_code"], row["major_code"], row["college"],
                  row["major"], row["tier"], row["reason"], row["locked"]]
        for column, value in enumerate(values, 1):
            cell = main.cell(row=header_row + offset, column=column, value=value)
            if column in (2, 3):  # 代号列：文本格式，保留前导零
                cell.value = str(value)
                cell.number_format = "@"
    for column, width in enumerate([22, 12, 12, 30, 34, 8, 50, 8], 1):
        main.column_dimensions[get_column_letter(column)].width = width

    detail = workbook.create_sheet("审核明细")
    if review is None:
        detail.cell(row=1, column=1, value="未审核")
    else:
        detail.cell(row=1, column=1, value=(
            f"审核ID：{review.review_id}（方案版本 {review.plan_version}，"
            f"档案版本 {review.profile_version}，规则 {review.rules_version}，{review.created_at}）"
        )).font = bold
        for column, name in enumerate(REVIEW_COLUMNS, 1):
            detail.cell(row=2, column=column, value=name).font = bold
        for offset, item in enumerate(review.items, 3):
            for column, value in enumerate(
                [item.check, item.row if item.row is not None else "", item.severity,
                 item.evidence, item.suggestion, item.rule_source], 1,
            ):
                detail.cell(row=offset, column=column, value=value)
    for column, width in enumerate([24, 10, 10, 60, 44, 28], 1):
        detail.column_dimensions[get_column_letter(column)].width = width

    sources = workbook.create_sheet("资料来源")
    for column, name in enumerate(SOURCE_COLUMNS, 1):
        sources.cell(row=1, column=column, value=name).font = bold
    for offset, source in enumerate(bundle.sources.values(), 2):
        for column, value in enumerate(
            [source.id, source.publisher, source.title, source.url,
             source.published or "", source.locator or ""], 1,
        ):
            sources.cell(row=offset, column=column, value=value)
    for column, width in enumerate([16, 28, 44, 52, 14, 30], 1):
        sources.column_dimensions[get_column_letter(column)].width = width

    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


# ---------- PDF ----------

class _NumberedCanvas(pdfcanvas.Canvas):
    """保存每页状态，收尾时统一画「第 X 页 / 共 Y 页」，一次构建得到总页数。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._saved_states: list[dict] = []

    def showPage(self):
        self._saved_states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self._saved_states)
        for state in self._saved_states:
            self.__dict__.update(state)
            self.setFont(PDF_FONT, 9)
            self.drawCentredString(A4[0] / 2, 1.0 * cm, f"第 {self._pageNumber} 页 / 共 {total} 页")
            super().showPage()
        super().save()


def _build_pdf(context: dict) -> bytes:
    meta, rows, review, bundle = (context[k] for k in ("meta", "rows", "review", "bundle"))
    base = ParagraphStyle("hebei-base", fontName=PDF_FONT, fontSize=9, leading=13)
    cell = ParagraphStyle("hebei-cell", parent=base, fontSize=8.5, leading=11)
    title_style = ParagraphStyle("hebei-title", parent=base, fontSize=14, leading=18, spaceAfter=6)
    draft_style = ParagraphStyle("hebei-draft", parent=base, fontSize=11, leading=15,
                                 textColor=colors.HexColor("#9C0006"), spaceAfter=4)
    heading = ParagraphStyle("hebei-heading", parent=base, fontSize=11, leading=15,
                             spaceBefore=10, spaceAfter=4)

    def header(canvas, _doc):
        canvas.saveState()
        canvas.setFont(PDF_FONT, 8.5)
        canvas.drawString(1.5 * cm, A4[1] - 1.0 * cm,
                          f"{meta['plan_name']} · {meta['batch_line']}")
        canvas.drawRightString(A4[0] - 1.5 * cm, A4[1] - 1.0 * cm,
                               f"审核状态：{meta['review_status']}")
        canvas.drawString(1.5 * cm, A4[1] - 1.4 * cm, f"数据时间：{meta['data_time']}")
        if meta["discussion_draft"]:
            canvas.setFillColor(colors.HexColor("#9C0006"))
            canvas.drawRightString(A4[0] - 1.5 * cm, A4[1] - 1.4 * cm, DRAFT_BANNER)
        canvas.restoreState()

    story: list = [
        Paragraph(f"{escape(meta['plan_name'])}（版本 {meta['version']}）", title_style),
    ]
    if meta["discussion_draft"]:
        story.append(Paragraph(DRAFT_BANNER, draft_style))
    story.append(Paragraph(
        f"考生：{escape(meta['student_label'])}　快照 digest：{escape(meta['digest_short'])}<br/>"
        f"批次/轮次/年份/科类：{escape(meta['batch_line'])}　审核状态：{escape(meta['review_status'])}<br/>"
        f"数据时间：{escape(meta['data_time'])}", base))
    story.append(Spacer(1, 6))
    story.append(Paragraph("志愿主表", heading))

    table_data = [MAIN_COLUMNS]
    for row in rows:
        table_data.append([
            str(row["order"]), row["college_code"], row["major_code"],
            Paragraph(escape(row["college"]), cell), Paragraph(escape(row["major"]), cell),
            row["tier"], Paragraph(escape(row["reason"]), cell), row["locked"],
        ])
    table = Table(table_data, colWidths=[1.0 * cm, 1.7 * cm, 1.7 * cm, 3.3 * cm,
                                         4.0 * cm, 1.2 * cm, 3.7 * cm, 1.2 * cm],
                  repeatRows=1)
    table.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, -1), PDF_FONT),
        ("FONTSIZE", (0, 0), (-1, -1), 8.5),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E8E4F5")),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#9A93B8")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    story.append(table)

    story.append(Paragraph("审核明细摘要", heading))
    if review is None:
        story.append(Paragraph("未审核", base))
    else:
        counts = " · ".join(f"{severity} {review.count(severity)}"
                            for severity in ("阻断", "待核验", "风险", "通过"))
        story.append(Paragraph(escape(counts), base))
        review_data = [["检查项", "序号", "级别", "证据与建议"]]
        for item in review.items:
            evidence = escape(item.evidence)
            if item.suggestion:
                evidence += f"<br/>建议：{escape(item.suggestion)}"
            if item.rule_source:
                evidence += f"<br/>规则来源：{escape(item.rule_source)}"
            review_data.append([
                Paragraph(escape(item.check), cell),
                str(item.row) if item.row is not None else "",
                item.severity, Paragraph(evidence, cell),
            ])
        review_table = Table(review_data, colWidths=[3.2 * cm, 1.2 * cm, 1.8 * cm, 11.6 * cm],
                             repeatRows=1)
        review_table.setStyle(TableStyle([
            ("FONTNAME", (0, 0), (-1, -1), PDF_FONT),
            ("FONTSIZE", (0, 0), (-1, -1), 8.5),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E8E4F5")),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#9A93B8")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ]))
        story.append(review_table)

    story.append(Paragraph("资料来源", heading))
    for source in bundle.sources.values():
        published = source.published or "未知"
        locator = source.locator or "—"
        story.append(Paragraph(
            f"{escape(source.publisher)}：《{escape(source.title)}》<br/>"
            f"{escape(source.url)}（发布：{escape(published)}；定位：{escape(locator)}）", base))
        story.append(Spacer(1, 3))

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=A4, leftMargin=1.5 * cm, rightMargin=1.5 * cm,
        topMargin=2.0 * cm, bottomMargin=1.6 * cm,
        title=meta["plan_name"], author="河北高考志愿助手",
    )
    doc.build(story, onFirstPage=header, onLaterPages=header, canvasmaker=_NumberedCanvas)
    return buffer.getvalue()


# ---------- 写入（原子替换 + 一次性授权） ----------

def write_export(store: HebeiStore, catalog: HebeiCatalog, export_id: str,
                 path: str, overwrite: bool = False) -> dict:
    """按导出请求生成文件：同目录临时文件 + os.replace 原子替换。

    返回 {"export": ExportRecord（both 时为 xlsx 主记录）, "paths": [写入的文件路径]}。
    - 目标已存在且 overwrite=False：WorkflowError 409，附 needs_overwrite=True。
    - 授权一次性：记录 path 已非空时拒绝重复写入（409）。
    """
    records = _resolve_records(store, export_id)
    for record in records:
        validate_preview(store, catalog, record)
    if any(record.path for record in records):
        raise WorkflowError("该导出授权已使用，不能重复写入；请重新发起导出预览。", 409)
    if not isinstance(path, str) or not path.strip():
        raise WorkflowError("请提供输出文件路径。", 422)

    base = Path(path)
    targets: dict[str, Path] = {}
    for record in records:
        targets[record.format] = base if len(records) == 1 else base.with_suffix("." + record.format)
    for file in targets.values():
        if file.is_dir():
            raise WorkflowError(f"目标路径是目录，请指定文件名：{file}", 422)
        if file.exists() and not overwrite:
            error = WorkflowError(
                f"目标文件已存在：{file}。确认覆盖后请携带 overwrite=true 重试。", 409)
            error.needs_overwrite = True
            raise error
        if not file.parent.is_dir():
            raise WorkflowError(f"输出目录不存在：{file.parent}", 422)

    # 先在内存生成全部内容，再落盘，避免半套文件。
    contents: dict[str, bytes] = {}
    for record in records:
        context = _context(store, catalog, record)
        validate_preview(store, catalog, record)
        contents[record.format] = (_build_xlsx(context) if record.format == "xlsx"
                                   else _build_pdf(context))

    for record in records:
        validate_preview(store, catalog, record)
    paths: list[str] = []
    for record in records:
        file = targets[record.format]
        handle_fd, temp_name = tempfile.mkstemp(prefix=".hebei-export-", suffix=".tmp",
                                                dir=str(file.parent))
        try:
            with os.fdopen(handle_fd, "wb") as handle:
                handle.write(contents[record.format])
            os.replace(temp_name, file)
        except BaseException:
            try:
                os.unlink(temp_name)
            except OSError:
                pass
            raise
        record.path = str(file)
        store.save_export(record)
        paths.append(str(file))

    primary = records[0]
    return {"export": primary, "paths": paths}