"""Local evidence for role fit. A language alone never proves backend work."""

import re
from dataclasses import dataclass
from typing import Literal

from .contracts import Job, JobslugError, normalize
from .profile import RoleNote, contains

Fit = Literal["direct", "adjacent", "uncertain", "unrelated"]
Family = Literal[
    "backend",
    "full_stack",
    "development",
    "frontend",
    "chip_design",
    "other_specialty",
    "unspecified",
    "exact",
    "agent",
]

_BACKEND = {
    "后端",
    "后端开发",
    "软件后端",
    "后端工程师",
    "服务端",
    "服务端开发",
    "服务端工程师",
    "后端开发工程师",
    "后端研发",
    "服务端研发",
    "服务端开发工程师",
    "后端研发工程师",
    "后台开发",
    "后台开发工程师",
    "backend",
    "backend developer",
    "backend engineer",
    "back-end developer",
    "back-end engineer",
    "back end developer",
    "back end engineer",
    "server-side developer",
    "server-side engineer",
}
_SERVER = re.compile(
    r"后端|服务端|后台(?:开发|研发|程序员)|(?:微服务|服务器端)(?:开发|研发|工程师)|"
    r"(?<![a-z])(?:back[ -]?end|server[ -]side)(?![a-z])"
)
_CHIP = re.compile(
    r"数字(?:ic|芯片)?\s*后端|物理设计|芯片后端|(?:asic|ic)\s*后端|后端版图|rtl设计|"
    r"physical design|(?:asic|vlsi|ic)\s+back[ -]?end"
)
_FULL = re.compile(r"全栈|full[ -]?stack|前后端|前后端一体")
_FRONT = re.compile(r"前端|front[ -]?end")
# A role whose work product is something else, even if the product name
# includes 'backend'. Mixed evidence is deferred instead of overridden.
_OTHER = re.compile(
    r"产品经理|产品运营|技术销售|招聘专员|技术文档工程师|文档开发工程师|技术写作|"
    r"slam\s*(?:算法|研发|开发)?工程师|(?:安卓|客户端|移动端|ios|android)\s*(?:开发|研发|工程师)|"
    r"(?:软件|自动化|后端)?测试(?:开发)?工程师|数据分析师|平面设计师|"
    r"\b(?:product manager|technical writer|sales engineer|qa engineer|data analyst)\b"
)
_DEVELOPER = re.compile(
    r"软件开发|软件工程师|(?:平台|应用|系统|中台)(?:开发|研发|工程师)|"
    r"(?<![a-z])(?:java(?!script)|golang|go|python|php|rust|c\+\+|c#|\.net)(?![a-z])"
    r"\s*(?:软件|应用|程序|高级|资深)?\s*(?:工程师|开发|研发|程序员|developer|engineer)|"
    r"\b(?:software|platform|application) (?:developer|engineer)\b"
)
_NEGATED = re.compile(
    r"(?:无需|不做|不含|不负责|不涉及|非|不招).{0,10}(?:后端|服务端|后台|微服务|接口)|\b(?:not|no|without)\b"
)
_DENIED = re.compile(
    r"(?:不做|不负责|不涉及|无需承担|不含).{0,10}(?:后端|服务端|微服务|后台开发)|"
    r"\b(?:no|not|without)\b.{0,25}\b(?:back[ -]?end|server[ -]side)\b"
)
_CONTEXT = re.compile(
    r"配合|协[作助]|对接|联调|调用|优先|加分|熟悉|了解|经验|培训|支持团队|协同|"
    r"\b(?:integrate with|consume|collaborate|familiar|preferred|experience)\b"
)
_ACTION = r"(?:负责|搭建|构建|开发|研发|实现|设计|维护|优化|编写)"
_CLAUSE = re.compile(r"[。；;\n！？!?，,]+|(?<=[a-zA-Z])\.(?=\s|$)")
_SERVICE = (
    r"(?:服务端|后端)(?:开发|研发|应用|服务|系统|接口|程序|架构|\s*api)|(?:微服务|"
    r"业务服务|核心服务|分布式服务|(?:restful|rest|grpc|rpc)\s*(?:api|服务|接口))"
)
_FRONT_PRODUCT = (
    r"(?:前端(?:架构|性能|组件|页面|交互|界面|应用|开发|研发)|网页界面|浏览器渲染|交互组件)"
)
_FRONT_TASK = re.compile(
    rf"{_ACTION}.{{0,16}}{_FRONT_PRODUCT}|{_FRONT_PRODUCT}.{{0,10}}(?:设计|研发|开发|优化|调优|实现)|"
    r"\b(?:build|develop|design|implement|maintain|optimize)(?:s|ing)?\b.{0,32}"
    r"\b(?:front[ -]?end|user interfaces?|ui components?|web pages?)\b"
)
_FRONT_NEGATION = re.compile(r"(?:不负责|不做|无需|不涉及|不含|非).{0,10}(?:前端|页面|界面|组件)")
_TASK = re.compile(
    rf"{_ACTION}.{{0,16}}(?:{_SERVICE})|(?:{_SERVICE}).{{0,12}}{_ACTION}|"
    r"\b(?:build|develop|design|implement|maintain)(?:s|ing)?\b.{0,35}"
    r"\b(?:microservices?|server[ -]side (?:services?|apis?)|backend services?|(?:rest(?:ful)?|grpc) apis?)\b"
)


@dataclass(frozen=True)
class Role:
    fit: Fit
    family: Family
    field: str
    quote: str
    reason: str
    corroborated: bool = False


def backend_query(query: str) -> bool:
    return normalize(query) in _BACKEND


def _duty(job: Job, pattern: re.Pattern[str] = _TASK) -> str | None:
    # Look for a responsibility linked to a specific work product. Neither
    # consuming an API nor a skill list is evidence of building backend services.
    for clause in _CLAUSE.split(job.description or ""):
        value = normalize(clause)
        if _NEGATED.search(value) or _CONTEXT.search(value):
            continue
        if pattern is _FRONT_TASK and _FRONT_NEGATION.search(value):
            continue
        if pattern.search(value):
            return clause.strip()
    return None


def _infer(job: Job, query: str) -> Role:
    title = normalize(job.jobName)
    industry = normalize(job.industry or "")

    def by_title(fit: Fit, family: Family, reason: str) -> Role:
        return Role(fit, family, "jobName", job.jobName, reason)

    if not backend_query(query) and not (
        _SERVER.search(normalize(query))
        and not _CHIP.search(title)
        and contains(title, query)
        and _duty(job, _FRONT_TASK)
    ):
        if contains(title, query):
            return by_title("direct", "exact", "The title contains the requested role.")
        return by_title("uncertain", "unspecified", "Confirm the role from its duties.")

    duty = _duty(job)
    server = bool(_SERVER.search(title))
    front = bool(_FRONT.search(title))
    full = bool(_FULL.search(title))
    if _CHIP.search(title):
        return by_title("unrelated", "chip_design", "The role is in chip design.")
    if _NEGATED.search(title):
        return by_title("uncertain", "unspecified", "The title qualifies or negates a role.")
    denial = next(
        (
            clause.strip()
            for clause in _CLAUSE.split(job.description or "")
            if _DENIED.search(normalize(clause))
        ),
        None,
    )
    if denial and (server or duty or full):
        return Role(
            "uncertain",
            "unspecified",
            "description",
            denial,
            "The posting gives conflicting backend responsibilities.",
        )
    if _OTHER.search(title):
        if duty or full:
            return by_title(
                "uncertain",
                "other_specialty",
                "The title and engineering duties need reconciliation.",
            )
        return by_title(
            "unrelated", "other_specialty", "The title names a different professional specialty."
        )
    if full or (front and server):
        return by_title(
            "adjacent", "full_stack", "The role includes both frontend and backend scope."
        )
    if front:
        if duty:
            return by_title(
                "uncertain", "frontend", "Frontend title and backend responsibilities disagree."
            )
        return by_title(
            "unrelated", "frontend", "Frontend-only work is outside the requested role."
        )
    if server and (frontend := _duty(job, _FRONT_TASK)):
        if duty:
            return Role(
                "adjacent",
                "full_stack",
                "description",
                frontend,
                "The duties include both frontend ownership and backend services.",
            )
        return Role(
            "uncertain",
            "frontend",
            "description",
            frontend,
            "The backend title conflicts with frontend duties. Confirm the actual role.",
        )
    if (
        server
        and re.search(r"芯片|半导体|集成电路|semiconductor", industry)
        and not (duty or re.search(r"软件|java|python|golang|服务端|software|微服务", title))
    ):
        return Role(
            "uncertain",
            "unspecified",
            "industry",
            job.industry or "",
            "In this industry, check whether the role involves software or chip design.",
        )
    if duty:
        return Role(
            "direct",
            "backend",
            "description",
            duty,
            "The posting describes building or maintaining backend services.",
            server,
        )
    if server:
        return by_title("direct", "backend", "The title identifies backend engineering.")
    if _DEVELOPER.search(title):
        return by_title(
            "uncertain",
            "development",
            "Check whether this engineering role builds server-side services. A language alone is insufficient.",
        )
    return by_title(
        "uncertain", "unspecified", "The available facts do not establish backend responsibilities."
    )


def classify_role(job: Job, query: str, note: RoleNote | None = None) -> Role:
    inferred = _infer(job, query)
    if not note:
        return inferred
    if note.field not in {"jobName", "industry", "description", "requirements"} or (
        note.quote not in (getattr(job, note.field) or "")
    ):
        raise JobslugError("invalid_evidence")
    if (
        (inferred.fit == "unrelated" and note.fit != "unrelated")
        or (inferred.fit == "adjacent" and note.fit == "direct")
        or (
            inferred.fit == "uncertain"
            and inferred.family == "frontend"
            and note.fit in ("direct", "adjacent")
        )
    ):
        raise JobslugError("conflicting_evidence")
    if backend_query(query) and inferred.fit == "uncertain" and note.fit == "direct":
        if (
            note.field == "industry"
            or _NEGATED.search(normalize(note.quote))
            or _DENIED.search(normalize(job.description or ""))
            or _CONTEXT.search(normalize(note.quote))
            or (
                note.field != "jobName"
                and not re.search(
                    r"后端|服务端|服务器端|微服务|服务|接口|api\b|backend|back[ -]end|server[ -]side|microservices?|rpc\b",
                    normalize(note.quote),
                )
            )
            or (note.field == "jobName" and not _SERVER.search(normalize(note.quote)))
        ):
            raise JobslugError("invalid_evidence")
    return Role(note.fit, "agent", note.field, note.quote, note.reason)
