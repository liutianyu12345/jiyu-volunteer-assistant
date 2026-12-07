from dataclasses import asdict, dataclass

from backend.agent.state import MAX_CHOICES, Choice, WorkflowError


@dataclass(frozen=True)
class Major:
    name: str
    aliases: tuple[str, ...]
    tags: tuple[str, ...]
    study: str
    careers: str


@dataclass(frozen=True)
class College:
    name: str
    alias: str
    city: str
    majors: tuple[str, ...]


MAJORS = {
    "M01": Major("计算机科学与技术", ("计算机", "计科", "编程", "软件开发"),
                 ("计算机", "数学"), "程序设计、数据结构和计算机系统", "应用开发、测试和系统运维"),
    "M02": Major("数据科学与大数据技术", ("数据科学", "大数据", "数据分析"),
                 ("计算机", "数学"), "统计、数据库和数据工程", "数据分析、数据工程和商业分析"),
    "M03": Major("机械设计制造及其自动化", ("机械设计", "机械", "制造"),
                 ("工程",), "机械原理、设计制图和制造工艺", "设备设计、生产工艺和自动化集成"),
    "M04": Major("护理学", ("护理",),
                 ("健康", "沟通"), "基础医学、临床护理和健康管理", "临床护理、社区健康和老年照护"),
    "M05": Major("视觉传达设计", ("视觉传达", "视觉设计", "平面设计"),
                 ("设计", "沟通"), "图形设计、信息表达和数字媒介", "品牌设计、数字内容和视觉设计"),
    "M06": Major("汉语言文学", ("汉语言", "文学", "中文"),
                 ("写作", "沟通"), "文学、语言学和写作", "内容编辑、传播和文化服务"),
    "M07": Major("电子信息工程", ("电子信息", "电子工程"),
                 ("工程", "计算机"), "电路、信号和嵌入式系统", "电子研发、嵌入式和技术支持"),
    "M08": Major("公共事业管理", ("公共管理", "公共服务"),
                 ("沟通", "写作"), "公共政策、组织管理和社会调查", "公共服务、项目运营和行政管理"),
}

COLLEGES = {
    "C01": College("星澜理工学院", "星澜理工", "星澜市", ("M01", "M02", "M03", "M07")),
    "C02": College("云岫综合大学", "云岫大学", "云岫市", ("M01", "M04", "M06", "M08")),
    "C03": College("澄湾艺术与科技学院", "澄湾学院", "澄湾市", ("M02", "M05", "M06", "M07")),
}

INTEREST_WORDS = {
    "计算机": ("计算机", "编程", "代码", "软件", "人工智能", "数据分析", "电脑", "游戏"),
    "数学": ("数学", "统计", "逻辑", "分析数据", "数据"),
    "工程": ("物理", "机械", "制造", "工程", "动手", "电路", "机器人"),
    "健康": ("医学", "健康", "照护", "护理", "生物", "医院"),
    "设计": ("美术", "设计", "画画", "摄影", "创意", "艺术"),
    "写作": ("文学", "语文", "中文", "历史", "写作", "阅读", "编辑"),
    "沟通": ("沟通", "交流", "服务", "帮助别人", "管理", "人打交道"),
}

CAREER_PREFERENCES = {
    "数据与软件": ("数据分析", "开发", "互联网", "软件", "技术", "程序员"),
    "工程研发": ("研发", "制造", "硬件", "工程"),
    "医疗健康": ("医院", "医护", "护理", "医疗"),
    "创意表达": ("创意", "设计", "视觉", "内容"),
    "公共服务": ("公共服务", "行政", "社区", "管理", "教育"),
}

CAREER_TAGS = {
    "数据与软件": {"计算机", "数学"},
    "工程研发": {"工程"},
    "医疗健康": {"健康"},
    "创意表达": {"设计", "写作"},
    "公共服务": {"沟通", "写作"},
}


def public_catalog() -> dict:
    return {
        "simulated": True,
        "max_choices": MAX_CHOICES,
        "colleges": [{"id": key, **asdict(value)} for key, value in COLLEGES.items()],
        "majors": [{"id": key, **asdict(value)} for key, value in MAJORS.items()],
    }


def validate_choices(choices: list[Choice], *, require_choice: bool = True) -> None:
    if require_choice and not choices:
        raise WorkflowError("请先添加至少一条志愿。", 422)
    if len(choices) > MAX_CHOICES:
        raise WorkflowError(f"模拟规则最多允许 {MAX_CHOICES} 条志愿。", 422)
    seen = set()
    for order, choice in enumerate(choices, 1):
        college = COLLEGES.get(choice.college_id)
        if college is None or choice.major_id not in college.majors:
            raise WorkflowError(f"第 {order} 条志愿的院校与专业无法匹配。", 422)
        if choice in seen:
            raise WorkflowError(f"第 {order} 条志愿与前面的志愿重复。", 422)
        seen.add(choice)
