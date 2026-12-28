"""Deterministic aids for the production adapters. No model or database access."""
from collections.abc import Mapping
import re

from .contracts import EvidenceSpan


def locate(text, row):
    """Trust verified offsets or a unique literal substring, never a paraphrase."""
    quote = row.get("quote")
    if not isinstance(quote, str) or not quote.strip():
        return None
    start, end = row.get("start"), row.get("end")
    if (type(start) is int and type(end) is int and
            0 <= start < end <= len(text) and text[start:end] == quote):
        return EvidenceSpan(start, end, quote)
    quote = quote.strip()
    start = text.find(quote)
    if start < 0 or text.find(quote, start + 1) >= 0:
        return None
    return EvidenceSpan(start, start + len(quote), quote)


def volume_cast(route, *, mentioned_in=None):
    """Identity hints only. Never import projected actions or states into the ledger."""
    if not route or route.get("mode") != "volume_rolling":
        return ()
    foundation = route.get("book_foundation") or {}
    labels = {str(x["id"]): str(x["label"]).strip()
              for x in foundation.get("key_entities", ())
              if isinstance(x, Mapping) and x.get("id") and x.get("label")}
    people = {}
    for row in (route.get("chapter_target") or {}).get("cast", ()):
        if not isinstance(row, Mapping):
            continue
        ident = str(row.get("character_id") or "").strip()
        label = labels.get(ident) or str(row.get("label") or ident).strip()
        if (not ident or not label or re.search(r"\s|:event:|\*", ident + label)
                or len(ident) > 100 or len(label) > 100):
            continue
        people.setdefault(ident, dict(character_id=ident, label=label,
                                       reason="本章预定出场，行动待正文确认", priority="3"))
    if mentioned_in:
        # Actual prose can introduce a supporting character outside this outline.
        for row in foundation.get("key_entities", ()):
            if not isinstance(row, Mapping) or row.get("kind") not in {
                    "人物", "主角", "配角", "反派", "角色", "主要人物", "次要人物"}:
                continue
            ident = str(row.get("id") or "")
            label = labels.get(ident, "")
            if (ident and len(label) >= 2 and label in mentioned_in
                    and not re.search(r"\s|:event:|\*", ident + label)):
                people.setdefault(ident, dict(character_id=ident, label=label))
    return tuple(people.values())


def feedback_signatures(draft):
    # Reader-only comparisons. Do not put excerpts into compressed plot history.
    parts = re.split(r"[，。！？；、：…\s]+", draft.strip())
    first = next((s for s in parts if s), "")
    return {"opening": first[:12] if len(first) >= 4 else "",
            "motifs": [x for x in ("消毒水", "雨还在下", "阳光透过", "空气中弥漫")
                       if x in draft[:100]],
            "closing": [x for x in ("风暴", "游戏", "才刚刚开始", "拉开序幕", "夜色吞没")
                        if x in draft[-150:]]}


def repeated_phrasing(draft, past):
    current = feedback_signatures(draft)
    recent = [x for x in past if isinstance(x, Mapping)][-8:]
    notes = []
    for key, name in (("motifs", "开篇意象"), ("closing", "收尾措辞")):
        for term in current[key]:
            if any(term in row.get(key, ()) for row in recent):
                notes.append(f"{name}「{term}」近期已用，换一个具体行动或后果")
    opening = current["opening"]
    if opening and any(opening == row.get("opening") for row in recent):
        notes.append(f"首句「{opening}」重复，接上章未完的动作")
    return recent + [current], notes


def closing_observation(draft, limit=260):
    """Bounded extractive memory. Keep actual actions in order, no inferred cast list."""
    text = draft.strip()
    tail = text[-limit:]
    if len(text) > limit:
        cut = re.search(r"[。！？\n]", tail[:55])
        if cut:
            tail = tail[cut.end():]
    return re.sub(r"\s+", " ", tail).strip()


def handoff_state(packet, prose=""):
    """Project a factual endpoint, never a paragraph copied as a fallback."""
    value = str(packet.get("ending_state") or "").strip()
    verified = packet.get("ending_anchor_verified")
    body = re.sub(r"\s+", "", prose)

    def usable(text):
        compact = re.sub(r"\s+", "", text)
        return (0 < len(compact) <= 140 and "\n" not in text
                and not (len(compact) >= 14 and compact in body))

    if verified is not False and usable(value):
        return value
    # A summary may stop at the start of an interaction. Preserve an explicit
    # completed action in a short temporal clause, without copying the coda.
    if prose:
        actions = re.findall(
            r'(?:^|[。！？\n])\s*([^“”「」"\n。！？；，,]{2,22}?)(?:之后|以后|后)[，,]',
            prose[-300:])
        for action in reversed(actions):
            if (re.search(r"挂断|结束|关上|离开|走出|回到|放下|交还|收起|锁上|醒来", action)
                    and not re.search(r"如果|等到|要是|一旦|假如|准备|打算|可能|将要|想象", action)):
                return action.strip()
    for field in ("events", "state_changes", "causal_consequences"):
        items = packet.get(field) or ()
        if isinstance(items, (tuple, list)) and items:
            last = items[-1]
            if isinstance(last, str) and usable(last):
                return last.strip()
    return ""


def pending_reply(prose):
    """Only carry a short, final spoken question or interrupted utterance."""
    last = prose.rstrip().split("\n")[-1].strip()
    match = re.search(r'[“「"]([^“”「」"\n]{1,90}(?:[？?]|……|——))[”」"]?$', last)
    if not match or re.search("心里|心中|默念|暗想|自言自语", last[:match.start()]):
        return ""
    return match.group(0)


def source_identities(text):
    """Recall explicit, easily missed identity statements as observations only."""
    result = []
    for sentence in re.split(r"[。！？\n]", text):
        sentence = sentence.strip()
        if (not 6 <= len(sentence) <= 105 or
                re.search("听说|猜|可能|好像|似乎|不是|如果|假如|据说|怀疑|梦|也许|难道|[“”]", sentence)):
            continue
        if re.search(r"(?:是|担任|成为|任命为|创立了).{0,22}(?:创始人|创办人|董事长|股东|继承人|亲生父亲|亲生母亲)", sentence):
            result.append(sentence)
    return list(dict.fromkeys(result))[:4]
