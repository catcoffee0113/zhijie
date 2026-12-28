"""Candidate-preserving Binder and per-candidate evidence verification."""
from __future__ import annotations

from . import require
from .calibration199 import TASK, verify_format, answer
from .calibration201 import LAYER_RULES, bind201
from .cases199 import MODES, UNKNOWN
from .evidence202 import assess, proposals
from .reading198 import choices, obj, pack

VERDICTS = ("支持", "反驳", "证据不足")


def candidate_schema(data):
    item = obj(实体=choices(*data["cards"]), 行=choices(*data["source"]),
               理由={"type": "string", "minLength": 1, "maxLength": 55})
    return obj(**{key: {"type": "array", "minItems": 0, "maxItems": 3, "items": item}
                  for key in data["questions"]})


def bind_candidates202(cluster, rid, data, notes):
    body = (
        "你是候选绑定器。只负责为每个问题提出实体和证据行候选，不判断现实、话语、意图、往事、梦境或结果。"
        "一个问题可以有零到三个候选，保留不同的代词解释或证据行，不要为了填满数量而猜测。"
        "候选必须来自对象表和当前编号原文。可以用第一人称映射、句法和对象卡消歧。"
        "人物、身体、物品整体和物品部件要分别保留。理由只说明实体或证据绑定依据，不下叙述层结论。"
        "阅读观察只是线索，可能错漏，必须回看原文。\n消歧信息" + data["context"]+
        "\n编号原文" + pack(data["source"]) + "\n对象表" + pack(data["cards"])+
        "\n题目" + pack(data["questions"]) + "\n阅读观察" + pack(notes)+
        "\n每题输出候选数组，完全没有可绑定对象时输出空数组。")
    result = cluster._ask("binder", rid, body, schema=candidate_schema(data), limit=1100)
    if set(result) != set(data["questions"]):
        raise ValueError("candidate_slots")
    clean = {}
    for key, values in result.items():
        if not isinstance(values, list) or len(values) > 3:
            raise ValueError("candidate_list")
        seen = set()
        out = []
        for value in values:
            if not isinstance(value, dict) or set(value) != {"实体", "行", "理由"}:
                raise ValueError("candidate_item")
            if value["实体"] not in data["cards"] or value["行"] not in data["source"]:
                raise ValueError("candidate_reference")
            pair = (value["实体"], value["行"])
            if pair not in seen:
                seen.add(pair)
                out.append(value)
        clean[key] = out
    return clean


def verify_candidate202(cluster, rid, data, question, candidate, *, full=False):
    claim = question.replace("□", candidate["实体"])
    line, quote = candidate["行"], data["source"][candidate["行"]]
    schema = obj(裁决=choices(*VERDICTS), 性质=choices("现实", "往事", "话语", "意图", "推测", "梦境", "无据"))
    body = (
        "只判断这一条候选命题，不处理其他问题。候选不是事实，必须逐字回看证据。\n"+
        LAYER_RULES + TASK + "\n消歧信息" + data["context"]+
        "\n题目" + question + "\n替换空格后的候选命题" + claim+
        "\n候选证据行" + line + "\n候选证据原文" + quote+
        (("\n完整场景编号原文" + pack(data["source"])+
          "\n候选绑定理由" + candidate.get("理由", "")) if full else "")+
        "\n若候选实体、事件内容、时态或叙述层没有直接支持，填证据不足并将性质填无据。"+
        "允许用第一人称消歧，但不能用常识补写没有发生的结果。")
    result = cluster._ask("verifier", rid, body, schema=schema, limit=180)
    if set(result) != {"裁决", "性质"} or result["裁决"] not in VERDICTS:
        raise ValueError("candidate_verdict")
    return result


def project_candidates202(data, candidates, verdicts):
    require(candidates.keys()==verdicts.keys()==data["questions"].keys(), "candidate_slots")
    supported = {}
    final = {}
    for key, values in candidates.items():
        require(len(values)<=3 and set(verdicts[key])=={str(j) for j in range(len(values))},
                "unmatched_verdict")
        accepted = []
        for index, value in enumerate(values):
            verdict = verdicts[key][str(index)]
            require(value["实体"] in data["cards"] and value["行"] in data["source"], "candidate_reference")
            require(verdict["性质"] in MODES and verdict["裁决"] in VERDICTS, "candidate_verdict")
            if verdict["裁决"] == "支持" and value["实体"]!=UNKNOWN and verdict["性质"]!="无据":
                accepted.append(dict(**value, 性质=verdict["性质"]))
        supported[key] = sorted(accepted,key=lambda x:(int(x["行"]),x["实体"],x["性质"]))
        if len({(x["实体"],x["性质"]) for x in accepted})==1:
            value = supported[key][0]
            final[key] = {"实体": value["实体"], "性质": value["性质"], "行": value["行"]}
        else:
            final[key] = {"实体": "未知", "性质": "无据", "行": "无"}
    verify_format(data, final)
    return final, supported


def candidate_first202(cluster, rid, data, notes):
    """Original list-only diagnostic. For a live three-proposal run use handoff."""
    candidates = bind_candidates202(cluster, rid+".b", data, notes)
    verdicts = {}
    for key, values in candidates.items():
        verdicts[key] = {str(i): verify_candidate202(cluster, rid+f".v.{key}.{i}", data,
                                                       data["questions"][key], value)
                          for i, value in enumerate(values)}
    final, supported = project_candidates202(data, candidates, verdicts)
    return dict(notes=notes, candidates=candidates, verdicts=verdicts,
                supported=supported, bound={key: (values[0] if values else {"实体":"未知","行":"无"})
                                             for key, values in candidates.items()},
                final=final)


def handoff(cluster, rid, data, notes):
    """Use three proposal views on the same Reader notes, without access to labels."""
    sources = dict(single=bind201(cluster,rid+".single",data,notes),
                   legacy=answer(cluster,"binder",rid+".legacy",data,notes,False),
                   list=bind_candidates202(cluster,rid+".list",data,notes))
    return assess(cluster,rid,data,proposals(data,sources))
