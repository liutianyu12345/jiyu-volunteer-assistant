"""站点适配器注册：内置模拟（已启用）、圆梦志愿演练与河北正式（待验证）。

执行方案第六节：正式站启用前须完成当季适用范围确认与实站验收；
圆梦志愿第三方测验使用许可范围内测试账号，进入已确认模拟页后才启用适配器。
首期两者均不启用自动执行，保留验收项清单与人工指引。
"""
from backend.agent.hebei.models import Plan, PlanVersion

# 河北省教育考试院《2026 年河北省普通高考志愿填报须知》所列正式入口。
OFFICIAL_PLATFORM = {
    "name": "河北省普通高校招生考试信息管理与服务平台",
    "url": "https://gk.hebeea.edu.cn",
    "note": "正式填报唯一官方入口（www.hebeea.edu.cn 登录跳转）；以目标考季公告为准，2026 公开须知要求考生本人填报。",
}

YUANMENG_ENTRY = {
    "name": "圆梦志愿",
    "url": "https://www.ymzy.cn/",
    "path": "填志愿 → 模拟填志愿",
}


class SiteAdapter:
    site_id: str = ""
    label: str = ""
    data_env: str = ""
    enabled: bool = False
    pending: list[str] = []

    def status(self) -> dict:
        return {
            "site_id": self.site_id, "label": self.label, "data_env": self.data_env,
            "enabled": self.enabled, "pending_verification": self.pending,
        }


class BuiltinMockAdapter(SiteAdapter):
    site_id = "builtin-mock"
    label = "内置河北模拟站"
    data_env = "内置模拟"
    enabled = True
    pending = []


class YuanmengAdapter(SiteAdapter):
    site_id = "yuanmeng"
    label = "圆梦志愿网页端模拟填报"
    data_env = "第三方演练"
    enabled = False
    pending = [
        "登录后的河北省份、年份、批次选择范围核验",
        "可写字段与保存方式（输入即保存/显式保存）实测",
        "自动化可用范围与平台条款确认",
        "普通本科、专科模拟页分别验证添加、排序、页面显示、暂停恢复与逐条回读",
        "「已保存」以站点保存后的列表及准确顺序为证据",
        "站点最大容量与批次功能实测记录（96 条完整容量在自建模拟站独立验证）",
        "测试账号会话与正式考生档案隔离确认",
        "验收记录：站点、日期、测试账号类型、科类、批次、实测条数、网页回读及脱敏截图",
    ]


class HebeiOfficialAdapter(SiteAdapter):
    site_id = "hebei-official"
    label = "河北正式填报平台"
    data_env = "河北正式"
    enabled = False
    pending = [
        "目标考季平台条款、填报说明及官方答复确认本人使用软件辅助录入的适用范围",
        "登录后页面元素、验证码、窗口期、保存语义与回读方式实站验收",
        "输入、失焦与快捷键的保存行为验证（是否录入即保存）",
        "页面适配器经核验后才允许进入执行",
        "本人提交交接：应用停在保存并提交按钮之前，提交后读取官方反馈或所填志愿回显",
        "提交状态待核实流程：页面未知、网络中断或提示含糊时引导本人确认官网记录",
    ]


ADAPTERS: list[SiteAdapter] = [BuiltinMockAdapter(), YuanmengAdapter(), HebeiOfficialAdapter()]


def adapter_status() -> list[dict]:
    return [adapter.status() for adapter in ADAPTERS]


def official_guidance(plan: Plan, version: PlanVersion) -> dict:
    """正式站未启用自动执行时的人工填写指引与逐行对照表。"""
    rows = [
        {
            "order": index,
            "college_code": item.college_code,
            "major_code": item.major_code,
            "tier": item.tier,
        }
        for index, item in enumerate(version.items, 1)
    ]
    return {
        "platform": OFFICIAL_PLATFORM,
        "mode": "人工对照填写",
        "batch": plan.batch, "round": plan.round, "year": plan.year,
        "first_subject": plan.first_subject,
        "plan_name": plan.name, "plan_version": version.version,
        "rows": rows,
        "steps": [
            "在可见浏览器中打开正式平台，由考生本人登录并完成验证码、承诺书等本人操作。",
            "确认考季、科类、批次、轮次与方案一致；志愿顺序须连续。",
            "按对照表逐行录入院校代号（4 位）与专业代号（2 位），每行以网站实际显示值核对。",
            "避免本人同时打开多个填报页面；大范围覆盖前先比对页面现有值。",
            "全部录入并核对后，由考生本人点击「保存并提交」；应用不代为点击。",
            "提交后在「所填志愿」栏查看回显，核对版本与顺序；提示含糊时标为提交状态待核实。",
        ],
        "warnings": [
            "正式站自动执行未启用：完成当季适用范围确认与实站验收前，仅提供人工对照指引。",
            "密码、验证码、人脸识别和提交控件留给本人处理。",
        ],
    }
