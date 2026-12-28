"""Reconcile supported alternatives in the narrative context, with no new facts."""
from . import require, digest
from .reading198 import choices, obj, pack
from .split201 import LAYERS
from .evidence202 import EMPTY

INSTRUCTION = (
    "你是小说编辑。根据原文逐项还原事件，判断方框里是谁或什么。"
    "每个选项是一个对象和关键证据行。结合上下文选能准确补全句子的那一个编号。"
    "核对谁做、谁接受、动作对象、代词与时间。选项可能都错或有歧义，此时选待核。"
    "先选编号，再按句子实际描述的内容填写性质。"
    "当前发生的动作、心理、人物已知信息及物品状态用现实。"
    "只有回顾先前经历才用往事。问题关注说法本身用话语，"
    "目标、愿望或打算用意图，假设猜想用推测，梦里发生的事用梦境。"
    "一句话附近出现对话、回忆或计划，不改变当前动作的性质。"
    "尚在考虑不等于已办成，尝试不等于成功。不要把无依据的结果写入记录。"
)


def options(data, entries):
    pool = set()
    for e in entries:
        name, line = e["entity"], e["line"]
        require(name in data["cards"] and name!="未知" and line in data["source"],"unissued_option")
        if e["verdict"]=="支持":
            pool.add((name,line))
    # Stable order independent of the order and number of proposal sources.
    return {str(i):{"实体":name,"行":line} for i,(name,line) in enumerate(sorted(pool,key=digest),1)}


def choose(cluster,rid,data,groups):
    require(groups.keys()==data["questions"].keys(), "reconcile_slots")
    choices_by_key = {k:options(data,entries) for k,entries in groups.items()}
    active = {k:dict(问题=data["questions"][k],选项=opts) for k,opts in choices_by_key.items() if opts}
    raw = {}
    if active:
        schema = obj(**{k:obj(编号=choices(*choices_by_key[k],"待核"),性质=choices(*LAYERS))
                        for k in active})
        body = (INSTRUCTION+"\n称谓"+data["context"]+"\n原文"+pack(data["source"])+
                "\n待核对"+pack(active)+"\n逐项填编号、性质。")
        raw = cluster._ask("verifier",rid,body,schema=schema,limit=540)
    require(isinstance(raw,dict) and raw.keys()==active.keys(),"incomplete_selection")
    out = {}
    for k,opts in choices_by_key.items():
        if not opts:
            out[k] = dict(status="未获支持" if groups[k] else "空候选",final=EMPTY.copy())
            continue
        v=raw[k]
        require(isinstance(v,dict) and set(v)=={"编号","性质"} and v["性质"] in LAYERS and
                (v["编号"]=="待核" or v["编号"] in opts),"invalid_selection")
        if v["编号"]=="待核":
            out[k] = dict(status="消歧待核",final=EMPTY.copy())
        else:
            out[k] = dict(status="多项消歧" if len(opts)>1 else "单项复核",
                          final=dict(**opts[v["编号"]],性质=v["性质"]))
    return out


def compare(cluster,index,data,decisions):
    multi={k:v["entries"] for k,v in decisions.items()}
    single={k:[v for v in values if "single" in v["origins"]] for k,values in multi.items()}
    one = choose(cluster,f"review202.{index}.s",data,single)
    # If the choice lists are identical, share the exact answer.
    same=all(options(data,single[k])==options(data,multi[k]) for k in multi)
    many = one if same else choose(cluster,f"review202.{index}.m",data,multi)
    return {"single":one,"multi":many}
