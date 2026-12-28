"""Compact, reusable prose-style profiles for WriterMind.

The profile stores observable writing tendencies and a few short exemplars. It
does not store world facts, plot events, or instructions that can override the
chapter plan. This keeps style conditioning separate from the canonical world
ledger.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
import json
import re
from pathlib import Path
from typing import Any, Mapping


@dataclass(frozen=True)
class StyleProfile:
    name: str
    source: str = ""
    narration: str = ""
    traits: tuple[str, ...] = ()
    pacing: tuple[str, ...] = ()
    dialogue_ratio: float = 0.0
    paragraph_mean_chars: int = 0
    sentence_mean_chars: int = 0
    exemplars: tuple[str, ...] = ()
    avoid: tuple[str, ...] = ()
    version: str = "1"

    def __post_init__(self):
        if not str(self.name).strip():
            raise ValueError("style_name")
        for field in ("traits", "pacing", "exemplars", "avoid"):
            value = getattr(self, field)
            if isinstance(value, (str, bytes)):
                raise TypeError("style_" + field)
            object.__setattr__(self, field, tuple(str(x) for x in value if str(x).strip()))
        object.__setattr__(self, "dialogue_ratio", max(0.0, min(1.0, float(self.dialogue_ratio))))

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> "StyleProfile":
        if not isinstance(value, Mapping):
            raise TypeError("style_profile")
        return cls(
            name=str(value.get("name", "未命名文风")),
            source=str(value.get("source", "")),
            narration=str(value.get("narration", "")),
            traits=tuple(value.get("traits", ())),
            pacing=tuple(value.get("pacing", ())),
            dialogue_ratio=float(value.get("dialogue_ratio", 0.0)),
            paragraph_mean_chars=int(value.get("paragraph_mean_chars", 0) or 0),
            sentence_mean_chars=int(value.get("sentence_mean_chars", 0) or 0),
            exemplars=tuple(value.get("exemplars", ())),
            avoid=tuple(value.get("avoid", ())),
            version=str(value.get("version", "1")),
        )

    def prompt_packet(self) -> dict[str, Any]:
        """Return the bounded packet suitable for a Writer prompt."""
        return {
            "name": self.name,
            "narration": self.narration,
            "traits": list(self.traits),
            "pacing": list(self.pacing),
            "dialogue_ratio": round(self.dialogue_ratio, 3),
            "paragraph_mean_chars": self.paragraph_mean_chars,
            "sentence_mean_chars": self.sentence_mean_chars,
            "exemplars": list(self.exemplars[:4]),
            "avoid": list(self.avoid),
            "instruction": (
                "只学习叙述节奏、句式密度、对白自然度和场景展开方式，不复制原句，"
                "不继承样例中的人物、剧情、事实或敏感设定。"
            ),
        }


def extract_style_profile(source_text: str, *, name: str, source: str = "",
                          exemplar_count: int = 4, exemplar_chars: int = 700) -> StyleProfile:
    """Create a deterministic first profile from an existing novel.

    This is intentionally conservative. Human or an external language model
    can later refine the prose labels, while the measured statistics and
    exemplars remain reproducible.
    """
    if not isinstance(source_text, str) or not source_text.strip():
        raise ValueError("source_text")
    paragraphs = [re.sub(r"\s+", "", x) for x in re.split(r"\n\s*\n+", source_text)]
    paragraphs = [x for x in paragraphs if len(x) >= 25]
    sentences = [x for x in re.split(r"[。！？!?]+", source_text) if x.strip()]
    dialogue_chars = sum(len(x) for x in re.findall(r"[“\"「『].{0,240}?[”\"」』]", source_text))
    body_chars = max(1, len(re.sub(r"\s+", "", source_text)))
    pmean = round(sum(map(len, paragraphs)) / len(paragraphs)) if paragraphs else 0
    smean = round(sum(map(len, sentences)) / len(sentences)) if sentences else 0
    quote_ratio = dialogue_chars / body_chars

    # Prefer chapter openings and endings so the samples cover scene setup,
    # interaction and chapter closure instead of four adjacent paragraphs.
    candidates = []
    for marker in re.finditer(r"(?:NO\.?\s*\d+|第[一二三四五六七八九十百千万零〇\d]+章)", source_text):
        start = marker.end()
        block = source_text[start:start + exemplar_chars * 2]
        block = re.sub(r"\s+", "", block)
        if len(block) >= 180:
            candidates.append(block[:exemplar_chars])
    if not candidates:
        candidates = [re.sub(r"\s+", "", x)[:exemplar_chars] for x in paragraphs]
    indices = [round(i * (len(candidates) - 1) / max(1, exemplar_count - 1))
               for i in range(min(exemplar_count, len(candidates)))]
    samples = tuple(candidates[i] for i in indices)
    traits = (
        "以具体场景和人物当下感受推进，不把整章写成剧情摘要",
        "叙述与对话交替，动作后紧跟人物反应和即时后果",
        "保留生活化过渡和适度重复，让冲突逐步升温",
        "重大信息通过人物对话、误解和行为逐步显露",
    )
    pacing = (
        "开场承接上一章的具体动作或状态",
        "中段通过人物选择推动新的冲突",
        "结尾留下明确但不夸张的下一章问题",
    )
    avoid = (
        "避免报告式总结和连续的‘他意识到’‘随后’‘他决定’",
        "避免所有人物使用同一种整齐、解释性过强的说话方式",
        "避免为了字数重复同一动作或直接复述章纲",
    )
    return StyleProfile(
        name=name, source=source,
        narration="近距离人物视角，叙述克制，重点落在当下场景、关系和心理反应。",
        traits=traits, pacing=pacing, dialogue_ratio=quote_ratio,
        paragraph_mean_chars=pmean, sentence_mean_chars=smean,
        exemplars=samples, avoid=avoid,
    )


def load_style_profile(path: str | Path) -> StyleProfile:
    return StyleProfile.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


def save_style_profile(profile: StyleProfile, path: str | Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(profile.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    return target


def default_style_profile() -> StyleProfile | None:
    """Load the configured default prose style when the profile is present."""
    path = Path(__file__).resolve().parents[1] / "profiles" / "sister_swap_writer_v1.json"
    if not path.exists():
        return None
    return load_style_profile(path)


def continuation_style_profile() -> dict[str, Any]:
    """Read a fresh chapter snapshot. Leave the generic/original preset alone."""
    path = Path(__file__).resolve().parents[1] / "profiles" / "sister_swap_writer_v2.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    profile = StyleProfile.from_dict(data).to_dict()
    for field in ("dialogue_ratio", "paragraph_mean_chars", "sentence_mean_chars"):
        if field not in data:
            profile.pop(field, None)
    return dict(profile, closing=data["closing"], flirtation=data["flirtation"],
                scene_examples=data.get("scene_examples", {}))


def continuation_author_profile():
    path = Path(__file__).resolve().parents[1] / "profiles" / "sister_swap_author_v1.json"
    return json.loads(path.read_text(encoding="utf8"))


def planning_preference(client):
    profile = getattr(client, "author_style", None)
    return ("\n作者创作偏好（可选，服从原作与本卷目标）：" + profile["planning"] + "\n"
            if profile else "")


_DANGER = re.compile("胁迫|强迫|剥削|虐待|未成年|绑架|性侵|被迫|强制|威胁|勒索|惊恐|恐惧|挟持|下药|暴力")
_INTIMATE = re.compile("恋爱|暧昧|心动|表白|约会|调情|爱慕|双关|吃醋|倾心|好感|暗恋|示爱|恋人|情侣|调笑|互撩|情愫")
_FAMILY = re.compile("亲属|父女|父子|母子|母女|兄妹|姐弟|兄弟|姐妹|乱伦|拒绝调情|不同意|非自愿")
_GENRES = (
    ("险境", "追击|逃脱|逃跑|逃生|追捕|追杀|袭击|搏斗|脱身|躲避|撤离|抢救|倒计时|突袭"),
    ("追查", "追查|排查|暗访|调查|查证|核实|锁定|查明|追踪|搜查|搜寻|线索|搜集|证据|查找|渠道|供药|摸清|中间人|潜入"),
    ("交锋", "交涉|争执|试探|对峙|谎言|争辩|谈判|谈条件|还价|盘问|对质|套话|说服|质问"),
    ("揭密", "机制|法则|异常|规则|原理|真相|揭示|揭开|验证|破解|奥秘"),
    ("心事", "犹豫|反思|独处|回忆|释怀|悔意|内疚|愧疚|怀念|自责|心事|担心|和解"),
)


def scene_kind(scene):
    if _INTIMATE.search(scene) and not (_DANGER.search(scene) or _FAMILY.search(scene)):
        return "亲近"
    for name, pattern in _GENRES:
        if re.search(pattern, scene):
            return name
    return "险境" if _DANGER.search(scene) else "日常"


def author_scene_style(profile, target):
    if not profile:
        return {}
    scene = str([target.get(k) for k in ("objective", "required_events", "scene_anchor", "route_constraints")])
    kind = scene_kind(scene)
    return {"name":profile["name"], "version":profile["version"], "scene":kind,
            "preferences":profile["chapter"], "focus":profile["scenes"][kind]}


__all__ = ["StyleProfile", "extract_style_profile", "load_style_profile",
           "save_style_profile", "default_style_profile", "continuation_style_profile"]

def scene_style(profile, scene, *, chapter=0):
    """Route craft only. Keep source metadata and sample-world lore local."""
    style = {k: v for k, v in profile.items() if k not in ("source", "scene_examples")}
    # Rank by this chapter's task, never by the source title or old scenes.
    intimate = _INTIMATE.search(scene)
    danger = _DANGER.search(scene)
    if style.get("closing"):
        # Only send the optional examples when they fit this chapter, never on
        # the strength of a romance in the source, world book or previous text.
        if not intimate or danger or _FAMILY.search(scene):
            style.pop("flirtation", None)
        examples = list(style.get("exemplars") or ())
        kind = scene_kind(scene)
        bank = (profile.get("scene_examples") or {}).get(kind)
        if bank:
            # Pick a scene first. Alternate within its own examples only.
            style["scene"] = kind
            style["exemplars"] = [bank[chapter % len(bank)]]
        elif examples:
            start = chapter % len(examples)
            style["exemplars"] = [examples[start], examples[(start + 3) % len(examples)]]
    focus = ("称呼|双关|停顿|留白|试探|亲密" if intimate and not danger else
             "动作|后果|选择|行动|危险" if danger or re.search("追击|追逐|逃脱|追捕", scene)
             else "反应|玩笑|日常|试探|称呼|细节")
    for key, limit in (("traits", 12), ("pacing", 6), ("exemplars", 4)):
        rows = list(style.get(key) or ())
        if danger:
            rows = [x for x in rows if not re.search("暧昧|亲密|心动|触碰|脸红|调情", str(x))]
        style[key] = sorted(rows, key=lambda x: not re.search(focus, str(x)))[:limit]
    style["avoid"] = list(style.get("avoid") or ())
    return style
