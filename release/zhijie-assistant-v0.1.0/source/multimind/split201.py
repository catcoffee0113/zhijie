"""Split narrative scope from three-way verification, on frozen candidates only."""
from . import require
from .cases199 import MODES, UNKNOWN
from .reading198 import choices, obj, pack

LAYERS = tuple(x for x in MODES if x != "无据")
VERDICTS = ("支持", "反驳", "证据不足")
LAYER = (
    "只给一条待核陈述选叙述层，暂不判断真假。看它问的是哪一部分。"
    "梦中内容选梦境，醒来和正在睡觉属于现实。"
    "回顾早先经历选往事；询问某人的说法选话语；目的、愿望、提议选意图；"
    "猜想、预计、假设选推测。其余当前动作、状态、已知信息及声称已实现的结果选现实。"
    "一件事被说过或被计划过，也不能把一条声称结果已实现的陈述改成话语或意图。"
    "只填性质。"
)
CHECK = (
    "依据材料核验一条已标注叙述层的陈述。只填裁决。"
    "支持表示引文与陈述的主体、对象、动作、时间和叙述层吻合，允许同义转述。"
    "反驳表示原文明示相反情况。证据不足表示不能确定或只提到相关的人和事。"
    "计划不证明结果，角色的说法不证明说法属实。"
    "消歧信息和上下文只用于解释引文中的称谓、代词、时序与叙述层。"
    "引文本身必须涉及陈述中的关键事件。"
)


def one_field(cluster, rid, body, field, options):
    value = cluster._ask("verifier", rid, body, schema=obj(**{field:choices(*options)}), limit=64)
    require(isinstance(value,dict) and set(value) == {field} and value[field] in options, "invalid_field")
    return value[field]


def proposal(data, key, binding):
    require(isinstance(binding,dict) and set(binding)=={"实体","行"}, "invalid_binding")
    name, line = binding["实体"], binding["行"]
    require(name in data["cards"] and (line in data["source"] or line=="无"), "unissued_binding")
    if name == UNKNOWN or line == "无":
        return None
    q = data["questions"][key]
    require(q.count("□")==1, "malformed_claim")
    return dict(消歧信息=data["context"], 引文=data["source"][line], 陈述=q.replace("□",name))


def decide(cluster, rid, data, key, binding, reverse=False):
    item = proposal(data,key,binding)
    if not item:
        return dict(layer=None, quote=None, scene=None)
    layer = one_field(cluster,rid+".layer",LAYER+"\n"+pack(item),"性质",LAYERS)
    result = dict(layer=layer)
    for arm in (("scene","quote") if reverse else ("quote","scene")):
        prompt = CHECK+"\n"
        if arm == "scene":
            prompt += "本片段上下文"+pack(data["source"])+"\n"
        prompt += pack(dict(**item, 性质=layer))
        result[arm] = one_field(cluster,rid+"."+arm,prompt,"裁决",VERDICTS)
    return result


def split_scene(cluster, i, data, bound):
    require(bound.keys()==data["questions"].keys(),"missing_binding")
    return {key:decide(cluster,f"s201.{i}.{key}",data,key,bound[key],(i+j)%2)
            for j,key in enumerate(data["questions"])}


def project(binding, decision, arm):
    """This projection is for scoring. Keep raw verdicts and all rejected proposals."""
    require(arm in {"quote","scene","layer_only"}, "arm")
    if (binding["实体"] == UNKNOWN or binding["行"]=="无" or decision["layer"] not in LAYERS
        or (arm!="layer_only" and decision[arm]!="支持")):
        return {"实体":UNKNOWN,"性质":"无据","行":"无"}
    return {**binding,"性质":decision["layer"]}
