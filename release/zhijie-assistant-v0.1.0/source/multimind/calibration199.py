"""Isolated local experiment. Only the scoring and diagnostic control see labels."""
from __future__ import annotations

from dataclasses import asdict
from hashlib import sha256
import random
import re

from . import digest, require
from .cases199 import MODES, UNKNOWN
from .reading198 import choices, obj, pack

TEACHER = (
    ("叶舟扬言要把钥匙留给门卫，转身却把钥匙装回衣兜。", "叶舟打算把钥匙交给□", "门卫", "意图"),
    ("桑榆说自己不冷，实际上她已冻得发抖。", "□声称不冷", "桑榆", "话语"),
    ("纸鸢的尾穗挂上树枝掉了下来。", "折断的竹骨属于□", UNKNOWN, "无据"),
    ("孟秋想起去年阿鹭替她寄过包裹。", "当时寄包裹的人是□", "阿鹭", "往事"),
)
GUIDE = (
    "先看结尾如何兑现或推翻前面的说法。按原文区分说话者、知情者和受影响者。"
    "区分人格和身体、物件和部件、动作尝试和实际得手、旧关系终止和新关系成立。"
    "找不到已发生的后果就保留未知，不用猜测补齐。只改有直接依据的字段。"
)
TASK = (
    "逐项用对象表中的一个名称填□，并标注整项性质和一条最关键的原文行号。"
    "现实含当前事实和实际心理反应；往事指回顾；话语指说法本身；意图指愿望或提议；"
    "推测指猜想或假设；梦中发生的都归梦境。题目问实际结果时，光有打算、对白或猜测不算发生。"
    "若填不出有据的对象，统一填实体=未知、性质=无据、行=无。表中有某对象不代表事件发生。"
)
ARMS = ("baseline", "calibrated")
CONTROL = "reviewed"


def clean(t):
    return re.sub(r"[\W_]+", "", t)


def check_examples(windows, examples=TEACHER):
    fragments = set()
    for lines in windows.values():
        raw = clean("".join(e.quote for e in lines.values()))
        fragments.update(raw[i:i+8] for i in range(len(raw)-7))
    for example in examples:
        raw = clean(example[0])
        require(len(raw) >= 8 and not any(raw[i:i+8] in fragments for i in range(len(raw)-7)),
                "example_overlap")


def packet(sc, lines):
    """Send only source, prior aliases, neutral questions and a shuffled catalog."""
    rng = random.Random(digest(sc.uid))
    cards = sc.cards.split()+[UNKNOWN]
    rng.shuffle(cards)
    queries = [p.question for p in sc.probes]
    rng.shuffle(queries)
    source = {str(i): e.quote for i, e in enumerate(lines.values(), 1)}
    return dict(context=sc.context, source=source, cards=cards,
                questions={f"q{i}": q for i,q in enumerate(queries, 1)})


def labels(sc, lines, data):
    lookup = {q.question: q for q in sc.probes}
    ids = {k: str(i) for i,k in enumerate(lines, 1)}
    return {k:dict(kind=lookup[q].kind, entity=lookup[q].entity, mode=lookup[q].mode,
                   anchors=[ids[j] for j in lookup[q].anchors]) for k,q in data["questions"].items()}


def manifest(sc, lines, data, gold):
    refs = {}
    for i, (para, e) in enumerate(lines.items(), 1):
        refs[str(i)] = dict(paragraph=para, start=e.start, end=e.end, chapter_sha=e.digest,
                            quote_sha=sha256(e.quote.encode()).hexdigest())
    return dict(id=sc.uid, group=sc.group, book=sc.book, chapter=sc.chapter, refs=refs,
                packet_sha=digest(data), questions=data["questions"], cards=data["cards"],
                context=sc.context, gold=gold)


def instructions(calibrated):
    return (GUIDE + "\n独立例句（原句、题、对象、性质，不可引用）" + pack(TEACHER) if calibrated else "")


def verify_format(data, answers):
    require(isinstance(answers, dict) and answers.keys() == data["questions"].keys(), "missing_slot")
    for item in answers.values():
        require(isinstance(item,dict) and set(item) == {"实体","性质","行"} and
                item["实体"] in data["cards"] and item["性质"] in MODES and
                (item["行"] in data["source"] or item["行"] == "无"), "invalid_slot")


def answer(cluster, role, rid, data, upstream, calibrated):
    schema = obj(**{k:obj(实体=choices(*data["cards"]), 性质=choices(*MODES),
                           行=choices(*data["source"], "无")) for k in data["questions"]})
    instruction = ("独立检查每个候选，逐项回看原文。若有错则改正，正确则保留。输出核验后的所有答案。"
                   if role == "verifier" else "参照阅读笔记，回到原文绑定每个空缺，笔记可能错漏。")
    body = (instruction + TASK + instructions(calibrated) +
            "\n前置信息" + data["context"] + "\n编号原文" + pack(data["source"]) +
            "\n对象表" + pack(data["cards"]) + "\n题目" + pack(data["questions"]) +
            "\n待检查的候选材料" + pack(upstream) + "\n每题填实体、性质、行。")
    result = cluster._ask(role, rid, body, schema=schema, limit=640)
    verify_format(data, result)
    return result


def automatic(cluster, rid, data, calibrated):
    # Reader is blind even to the questions and to the set of candidate names.
    note = obj(行=choices(*data["source"]), 观察=dict(type="string", minLength=1, maxLength=46))
    schema = obj(观察列表=dict(type="array", items=note, minItems=1, maxItems=5))
    body = ("提取一至五条影响后续的事件或状态，每条写一句观察并附决定性原文行号。"
            + (GUIDE if calibrated else "") + "\n前置信息" + data["context"] +
            "\n编号原文" + pack(data["source"]))
    notes = cluster._ask("reader", rid+".r", body, schema=schema, limit=700)["观察列表"]
    require(1 <= len(notes) <= 5 and all(row["行"] in data["source"] and row["观察"].strip()
                                        for row in notes), "invalid_notes")
    bound = answer(cluster, "binder", rid+".b", data, notes, calibrated)
    final = answer(cluster, "verifier", rid+".v", data, bound, calibrated)
    return dict(notes=notes, bound=bound, final=final)


def reviewed(cluster, rid, data, gold):
    # Separate run AFTER both automatic arms. How often is a checked binding lost?
    checked = {k:{"实体":v["entity"], "性质":v["mode"], "行":(v["anchors"] or ["无"])[0]}
               for k,v in gold.items()}
    return dict(bound=checked, final=answer(cluster, "verifier", rid+".v", data, checked, True))
