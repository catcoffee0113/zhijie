"""Evidence-first handoff used for the next bottleneck experiment."""
from __future__ import annotations

from .calibration199 import TASK, packet, verify_format
from .reading198 import choices, obj, pack

MODES = ("现实", "往事", "话语", "意图", "推测", "梦境", "无据")

LAYER_RULES = (
    "先判断引文是否直接支持命题，再判断叙述层。"
    "只有引文明确出现说、道、问、回答、表示、声称或引号内发言时，才标记话语。"
    "只有引文明确出现以前、过去、曾经、回想、想起等回顾标志时，才标记往事。"
    "只有引文明确出现想、打算、计划、准备、提议、希望等未完成标志时，才标记意图。"
    "只有引文明确进入梦中、梦见或醒来确认是梦时，才标记梦境。"
    "普通旁白直接叙述当前动作或状态时标记现实。结果没有发生或证据不足时标记无据。"
    "这些是证据优先的判断线索，不得替代引文。不能用常识补写没有发生的结果。"
)


def bind201(cluster, rid, data, notes):
    schema = obj(**{k: obj(实体=choices(*data["cards"]), 行=choices(*data["source"], "无"))
                    for k in data["questions"]})
    body = ("只做实体绑定，不判断现实、话语、意图、往事、梦境或结果。"
            "逐题回到编号原文，为题目选择直接涉及的实体和最有力证据行。"
            "可以利用第一人称映射、句法和当前对象卡绑定主体或对象。即使叙述层还不确定，也先绑定实体。"
            "只有在原文和对象卡都无法区分候选时，才填未知、无。"
            "人物、身体、物品整体和物品部件必须分别处理。\n编号原文"+
            pack(data["source"])+"\n对象表"+pack(data["cards"])+
            "\n叙述者和消歧信息"+data["context"]+"\n题目"+pack(data["questions"])+"\n阅读观察"+pack(notes)+
            "\n每题只填实体、行。")
    result = cluster._ask("binder", rid, body, schema=schema, limit=600)
    for item in result.values():
        if not isinstance(item, dict) or set(item) != {"实体", "行"}:
            raise ValueError("invalid_binding")
    return result


def judge201(cluster, rid, data, question, candidate):
    schema = obj(裁决=choices("支持", "反驳", "证据不足"), 性质=choices(*MODES))
    line = candidate["行"]
    quote = data["source"].get(line, "无对应引文")
    claim = question.replace("□", candidate["实体"])
    body = ("只判断这一条命题。不得处理其他题目，不得根据候选实体名单猜测。\n"+
            LAYER_RULES + TASK + "\n消歧信息"+data["context"]+"\n题目"+question+"\n候选"+pack(candidate)+
            "\n替换空格后的候选命题"+claim+"\n候选证据行"+line+"\n候选证据原文"+quote+
            "\n允许使用叙述者和第一人称消歧。引文不必重复人物姓名，只要在当前消歧信息下直接蕴含候选命题即可支持。"+
            "\n若候选实体或证据不能直接支持题目，裁决填证据不足，性质填无据。")
    result = cluster._ask("verifier", rid, body, schema=schema, limit=180)
    if set(result) != {"裁决", "性质"} or result["裁决"] not in ("支持", "反驳", "证据不足"):
        raise ValueError("invalid_judgment")
    return result


def finalize(data, bound, judgments):
    final = {}
    for key, candidate in bound.items():
        judgment = judgments[key]
        if judgment["裁决"] != "支持" or candidate["实体"] == "未知" or candidate["行"] == "无":
            final[key] = {"实体": "未知", "性质": "无据", "行": "无"}
        else:
            final[key] = {"实体": candidate["实体"], "性质": judgment["性质"], "行": candidate["行"]}
    verify_format(data, final)
    return final


def evidence_first(cluster, rid, data, notes):
    bound = bind201(cluster, rid+".b", data, notes)
    judgments = {key: judge201(cluster, rid+".v."+key, data, data["questions"][key], candidate)
                 for key, candidate in bound.items()}
    return dict(notes=notes, bound=bound,
                judgments=judgments, final=finalize(data, bound, judgments))
