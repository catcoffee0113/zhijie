"""Independent candidate proposals, source-bound windows and order-free resolution."""
from collections import defaultdict

from . import require
from .cases199 import UNKNOWN
from .reading198 import obj, choices, pack
from .split201 import LAYERS, VERDICTS

EMPTY = {"实体": UNKNOWN, "性质": "无据", "行": "无"}
# Priority controls the maximum verification budget only. It never resolves
# conflicting supported facts. Old Binder labels/reasons are not evidence.
SOURCES = ("single", "legacy", "list")


def proposals(data, sources):
    require(set(sources) == set(SOURCES), "proposal_sources")
    for origin in SOURCES:
        require(sources[origin].keys()==data["questions"].keys(), "proposal_slots")
    groups = {}
    for k in data["questions"]:
        pool = defaultdict(set)
        for origin in SOURCES:
            values = sources[origin][k] if origin=="list" else [sources[origin][k]]
            require(isinstance(values,list) and len(values)<=3, "proposal_limit")
            for v in values:
                name,line = v["实体"],v["行"]
                require(name in data["cards"] and (line=="无" or line in data["source"]), "invalid_proposal")
                if name != UNKNOWN and line!="无":
                    pool[name,line].add(origin)
        def priority(pair):
            provenance = pool[pair]
            return (min(SOURCES.index(x) for x in provenance), -len(provenance),
                    int(pair[1]), pair[0])
        ranked = sorted(pool,key=priority)
        groups[k] = [dict(entity=name, line=line, origins=sorted(pool[name,line]))
                     for name,line in ranked[:3]]
    return groups


def evidence(data, key, candidate):
    name, line = candidate["entity"],candidate["line"]
    ids = list(data["source"])
    require(line in ids and name in data["cards"] and name!=UNKNOWN, "unissued_evidence")
    q = data["questions"][key]
    require(q.count("□")==1, "malformed_claim")
    center = ids.index(line)
    span = ids[max(0,center-1):center+2]
    return {"称谓":data["context"],"原文":{j:data["source"][j] for j in span},
            "关键行":line,"陈述":q.replace("□",name)}


LAYER_TASK = (
    "请按待核陈述所表达的内容分类。只做分类，真假另行核对。"
    "默认选现实，包括当前叙述的动作、实际心理感受、当时知道的事及已经实现的结果。"
    "若重点是过去的经历或习惯，选往事。若专问说了什么，选话语。"
    "若重点是某人准备做什么、想要什么、目的或提议，选意图。"
    "若重点是某人的猜想、预计、假设，选推测。只在梦里发生的情节选梦境。"
    "先摘录陈述中决定性质的短语，再填性质。"
)
VERIFY_TASK = (
    "逐项对照原文与一条陈述。关键行应当涉及核心事件，邻行可以解释称谓、指代和时间。"
    "先简述关键行实际交代的内容，再给裁决。"
    "原文意思一致且人物方向和时态正确，判支持。原文明确相反，判反驳。"
    "只提及相关人物物品、缺少必要信息，判证据不足。"
    "陈述说的是计划、猜测或说法时，核对这项想法或说法本身。"
    "陈述说已经完成时，光有计划、尝试、传言或梦境不足以证明结果。"
)


def check(cluster, rid, data, key, candidate):
    packet = evidence(data,key,candidate)
    # Different calls. No other candidates, model rationale, or predicted layer
    # is disclosed to the entailment check.
    def ask(stage, instruction, field, options):
        schema = obj(依据=dict(type="string",minLength=1,maxLength=24), **{field:choices(*options)})
        raw = cluster._ask("verifier",rid+"."+stage,instruction+"\n"+pack(packet),schema=schema,limit=150)
        require(isinstance(raw,dict) and set(raw)=={"依据",field} and raw[field] in options
                and isinstance(raw["依据"],str) and raw["依据"].strip(), "invalid_decision")
        return raw
    mode = ask("layer",LAYER_TASK,"性质",LAYERS)
    verdict = ask("check",VERIFY_TASK,"裁决",VERDICTS)
    return dict(**candidate, span=list(packet["原文"]), mode=mode["性质"], verdict=verdict["裁决"],
                layer_note=mode["依据"], evidence_note=verdict["依据"])


def resolve(entries):
    """These slots have one answer. Never convert a conflict to a world fact."""
    require(all(v["mode"] in LAYERS and v["verdict"] in VERDICTS and
                v["entity"]!=UNKNOWN and v["line"] in v["span"] for v in entries), "invalid_candidate")
    accepted = [v for v in entries if v["verdict"]=="支持"]
    facts = {(v["entity"],v["mode"]) for v in accepted}
    if len(facts)!=1:
        status = "冲突待核" if facts else ("空候选" if not entries else "未获支持")
        return dict(status=status, final=EMPTY.copy())
    best = min(accepted,key=lambda v:(-len(set(v["origins"])), int(v["line"])))
    return dict(status="单一结论", final={"实体":best["entity"],"性质":best["mode"],"行":best["line"]})


def assess(cluster, index, data, groups):
    require(groups.keys()==data["questions"].keys(), "slot_mismatch")
    results = {}
    for key, candidates in groups.items():
        entries = [check(cluster,f"ev202.{index}.{key}.{j}",data,key,c)
                   for j,c in enumerate(candidates)]
        # Both arms use the identical, cached decision for each shared candidate.
        results[key] = dict(entries=entries, multi=resolve(entries),
                            single=resolve([x for x in entries if "single" in x["origins"]]),
                            legacy=resolve([x for x in entries if "legacy" in x["origins"]]))
    return results
