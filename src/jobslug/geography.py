"""Bounded offline city resolution. Evidence comes only from the listing location.

Keep the raw source label on the job. See docs/architecture/ranking-evidence.md
for coverage, shared district names and sources. No geocoder or user location.
"""

import re
from collections import defaultdict
from dataclasses import dataclass
from typing import Literal

from .contracts import normalize

# Include collisions outside the four covered cities. Never resolve a shared
# name by assuming Liepin obeyed the requested city filter.
_DISTRICTS = {
    "上海": "黄浦区 徐汇区 长宁区 静安区 普陀区 虹口区 杨浦区 闵行区 宝山区 嘉定区 浦东新区 金山区 松江区 青浦区 奉贤区 崇明区",
    "北京": "东城区 西城区 朝阳区 丰台区 石景山区 海淀区 门头沟区 房山区 通州区 顺义区 昌平区 大兴区 怀柔区 平谷区 密云区 延庆区",
    "深圳": "福田区 罗湖区 盐田区 南山区 宝安区 龙岗区 龙华区 坪山区 光明区 大鹏新区",
    "杭州": "上城区 拱墅区 西湖区 滨江区 萧山区 余杭区 临平区 钱塘区 富阳区 临安区",
    "舟山": "普陀区",
    "双鸭山": "宝山区",
    "长春": "朝阳区",
    "南通": "通州区",
    "鹤岗": "南山区",
    "海口": "龙华区",
    "南昌": "西湖区",
}
_PARENTS: dict[str, list[str]] = defaultdict(list)
for _parent, _districts in _DISTRICTS.items():
    for _district in _districts.split():
        _PARENTS[_district].append(_parent)

_CITIES = set(_DISTRICTS) | set(
    "广州 苏州 武汉 成都 南京 天津 重庆 西安 珠海 东莞 厦门 福州 长沙 青岛 合肥 宁波 济南 佛山 大连 郑州 沈阳 昆明 香港 澳门 台北".split()
)
_ALIASES = {"shanghai": "上海", "beijing": "北京", "shenzhen": "深圳", "hangzhou": "杭州"}
_PROVINCES = {
    "浙江省": {"杭州", "舟山"},
    "广东省": {"深圳", "广州", "东莞", "佛山", "珠海"},
    "江苏省": {"南通", "南京", "苏州"},
    "吉林省": {"长春"},
    "黑龙江省": {"鹤岗", "双鸭山"},
    "海南省": {"海口"},
    "江西省": {"南昌"},
}
_SEPARATOR = re.compile(r"[\s·•()|—–-]+")
_LIST = re.compile(r"[,、;或及&+]|多地|全国|外派|异地|远程|remote|不限")
Basis = Literal["explicit_city", "district", "ambiguous", "conflicting", "unknown"]


@dataclass(frozen=True)
class Place:
    basis: Basis
    city: str | None = None
    district: str | None = None
    candidates: tuple[str, ...] = ()

    def public(self) -> dict[str, object]:
        return {
            "city": self.city,
            "district": self.district,
            "basis": self.basis,
            "candidates": list(self.candidates),
        }


def city_name(raw: str) -> str:
    text = normalize(raw)
    return _ALIASES.get(text, text.removesuffix("市"))


def _split_part(piece: str, wanted: str) -> tuple[str | None, str | None]:
    """Recognize exact administrative names, including 上海市徐汇区.

    Do not turn 上海路 or a location with just a landmark into a city.
    """
    if piece in _PARENTS:
        return None, piece
    city = city_name(piece)
    if city and (
        city in _CITIES or (city == wanted and not city.endswith(("区", "县", "路", "镇")))
    ):
        return city, None
    for name in _CITIES:
        if piece.startswith(name):
            tail = piece[len(name) :].removeprefix("市")
            if tail in _PARENTS:
                return name, tail
    return None, None


def resolve_location(raw: str | None, requested: str) -> Place:
    text = normalize(raw or "")
    if not text or _LIST.search(text):
        return Place("unknown")
    prefix = next((p for p in _PROVINCES if text.startswith(p)), None)
    if prefix:
        text = text.removeprefix(prefix)
    wanted = city_name(requested)
    parts = [s for s in _SEPARATOR.split(text.replace("/", "-")) if s]
    if parts and parts[0] in {"中国", "china"}:
        parts.pop(0)
    if not parts:
        return Place("unknown")
    pairs = [_split_part(part, wanted) for part in parts]
    cities = {c for c, _ in pairs if c}
    districts = {d for _, d in pairs if d}
    if len(cities) > 1 or len(districts) > 1:
        return Place("conflicting")
    city = next(iter(cities), None)
    district = next(iter(districts), None)
    if "/" in text and not (city and district and len(parts) == 2):
        return Place("unknown")
    if pairs[0] == (None, None):
        return Place("unknown")
    if any(
        p == (None, None) and (part.endswith("市") or re.match(r".+市.+区$", part))
        for part, p in zip(parts, pairs, strict=True)
    ):
        return Place("conflicting")
    candidates = tuple(_PARENTS.get(district or "", ()))
    if prefix and (city or candidates):
        if city and city not in _PROVINCES[prefix]:
            return Place("conflicting")
        if candidates and not set(candidates).intersection(_PROVINCES[prefix]):
            return Place("conflicting")
    if city:
        if candidates and city not in candidates:
            return Place("conflicting", district=district, candidates=candidates)
        return Place("explicit_city", city, district)
    if district and len(candidates) == 1:
        return Place("district", candidates[0], district)
    if district:
        return Place("ambiguous", district=district, candidates=candidates)
    return Place("unknown")
