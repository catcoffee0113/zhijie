"""Evidence-bound, read-only Qwen handoff. No authority to mutate a world.

Keep alternatives until arbitration. The focus of the proposition and the
frame supplied by the narrator are separate questions. Neither the earlier
answer nor agreement among calls to the same weights establishes either.
"""
from . import require
from .calibration199 import verify_format
from .evidence202 import EMPTY, SOURCES, evidence
from .handoff202 import inference, same_pair
from .reading198 import choices, obj, pack
from .split201 import LAYERS, VERDICTS


FOCUS = (
    "判断一条中文陈述的核心谓语表达什么，不判断真假。关注这句话本身，不猜它出自何种文体。"
    "普通动作、所处地点、持有关系、已知信息、当下感受和实际结果均选现实。"
    "回顾先前经历和旧习惯选往事。发言、承诺、发问、否认等言语行为本身选话语。"
    "想要、打算、目的和提出行动建议选意图。猜想、担忧的可能性、假设选推测。"
    "梦中情节选梦境。实际执行的动作不能因带有目的而改成意图。"
    "例：阿岚握住伞柄→现实；阿岚说她在家→话语；阿岚提议明天去赶集→意图；"
    "阿岚怕明天会下雨→推测；阿岚小时候常淋雨→往事。仅返回性质。"
)
FRAMES = ("吻合", "发生在梦里", "属于回顾", "仅为说法或设想", "原文相反", "无法确认")
FRAME = (
    "复核一条陈述在整个小说片段里的依据。先看关键行，再用上下文辨别指代、叙述范围和反证。"
    "关键行支持这句话的本义，选吻合。若情节后来被揭示为梦，选发生在梦里，醒来后的事不属于梦。"
    "若叙述的是过去一段经历而非当前场景，选属于回顾。"
    "若陈述断言事实或结果，但原文只有人物的说法、计划、猜测或尝试，选仅为说法或设想。"
    "若陈述本身只说某人发言、打算或猜测，证实发言、打算或猜测本身即可选吻合。"
    "旁白明确推翻陈述时选原文相反。无法找到支持依据时选无法确认。不要改换陈述的主语或含义。"
)


def select(data, key, entries, review):
    """A competing pair must itself be supported and explicitly selected."""
    require(len(entries) <= 3 and len({(v["entity"], v["line"]) for v in entries}) == len(entries),
            "duplicate_or_excess_candidates")
    accepted = []
    for v in entries:
        packet = evidence(data, key, v)
        require(v["span"] == list(packet["原文"]) and v["verdict"] in VERDICTS and
                v["mode"] in LAYERS and v["origins"] and set(v["origins"]) <= set(SOURCES),
                "invalid_evidence")
        if v["verdict"] == "支持":
            accepted.append(v)
    if not accepted:
        return None, "未获支持" if entries else "空候选"
    if len(accepted) == 1:
        return accepted[0], "唯一支持"
    choice = review.get(key, {}).get("final")
    selected = next((v for v in accepted if choice and same_pair(v, choice)), None)
    return (selected, "场景消歧") if selected else (None, "冲突待核")


def classify(cluster, rid, data, claim, line):
    """Also usable on a free-standing Reader claim without any fill-in question."""
    require(line in data["source"] and isinstance(claim, str) and claim.strip() and "□" not in claim,
            "bad_claim")
    def ask(stage, prompt, name, values):
        answer = cluster._ask("verifier", rid+"."+stage, prompt,
                              schema=obj(**{name: choices(*values)}), limit=64)
        require(isinstance(answer, dict) and set(answer) == {name} and answer[name] in values,
                "bad_scope_reply")
        return answer[name]
    focus = ask("focus", FOCUS+"\n陈述"+pack(claim), "性质", LAYERS)
    # No answer, prior label, candidate rationale or route names in this call.
    context = dict(称谓=data["context"], 编号原文=data["source"], 关键行=line, 陈述=claim)
    frame = ask("frame", FRAME+"\n"+pack(context), "核对", FRAMES)
    mode = None
    if frame == "吻合":
        mode = focus
    elif frame == "发生在梦里":
        mode = "梦境"
    elif frame == "属于回顾":
        mode = "往事" if focus == "现实" else focus
    return dict(claim=claim, line=line, focus=focus, frame=frame, mode=mode)


def resolve(cluster, rid, data, decisions, review, arms=("multi",)):
    require(decisions.keys() == data["questions"].keys() and set(arms) <= {"single","legacy","multi"},
            "bad_scope_slots")
    out = {arm:{} for arm in arms}
    checked = {}
    for key, decision in decisions.items():
        for arm in arms:
            entries = [v for v in decision["entries"] if arm == "multi" or arm in v["origins"]]
            picked, status = select(data, key, entries, review if arm == "multi" else {})
            record = dict(status=status, final=EMPTY.copy(), observation=None, scope=None)
            out[arm][key] = record
            if picked is None:
                continue
            line, entity = picked["line"], picked["entity"]
            pair = (key, entity, line)
            if pair not in checked:
                claim = data["questions"][key].replace("□", entity)
                index = decision["entries"].index(picked)
                checked[pair] = classify(cluster, f"{rid}.{key}.{index}", data, claim, line)
            result = checked[pair]
            record["scope"] = result
            if result["mode"] is None:
                record["status"] = result["frame"]
                continue
            final = {"实体":entity, "行":line, "性质":result["mode"]}
            record.update(final=final, observation=dict(**final, 陈述=result["claim"],
                          区间=picked["span"], 来源=picked["origins"], 场景核对=result["frame"]))
    for group in out.values():
        verify_format(data, {k:v["final"] for k,v in group.items()})
    return out


def observe(cluster, rid, data):
    """Live research interface. Return all raw proposals, including pending ones."""
    run = inference(cluster, rid, data)
    result = resolve(cluster, rid+".scope", data, run["decisions"], run["review"])
    return dict(**run, resolved=result["multi"])
