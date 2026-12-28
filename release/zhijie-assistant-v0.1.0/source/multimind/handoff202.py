"""Shadow handoff. Only evidence-backed proposals can become observations."""
from . import require
from .evidence202 import EMPTY
from .split201 import LAYERS
from .calibration199 import verify_format, automatic
from .calibration201 import bind201
from .candidates202 import bind_candidates202
from .evidence202 import proposals, assess
from .reconcile202 import choose


def same_pair(entry, item):
    return entry["entity"]==item["实体"] and entry["line"]==item["行"]


def settle(entries, previous, audit=None):
    """Full-reader mode applies only to the SAME verified entity and anchor.

    A previous proposal agreed by two or more binding routes may stand when
    contested. Otherwise a separate contextual decision must break a tie.
    Unresolved alternatives never become a positive or a negative world fact.
    """
    def pending(reason):
        return dict(status=reason,final=EMPTY.copy(),observation=None)
    accepted = [v for v in entries if v["verdict"]=="支持"]
    if not accepted:
        return pending("未获支持" if entries else "空候选")
    require(all(v["entity"]!="未知" and v["line"] in v["span"] and v["mode"] in LAYERS
                for v in accepted), "invalid_evidence")
    exact_previous = next((v for v in accepted if same_pair(v,previous)),None)
    if len(accepted)==1:
        picked=accepted[0]
        state="唯一支持"
    elif exact_previous and len(set(exact_previous["origins"]))>=2:
        picked=exact_previous
        state="原判断获印证"
    else:
        picked=next((v for v in accepted if audit and same_pair(v,audit)),None)
        if not picked:
            return pending("冲突待核")
        state="场景消歧"
    if picked is exact_previous and previous["性质"] in LAYERS:
        mode=previous["性质"]
        mode_source="原判断"
    else:
        mode=picked["mode"]
        mode_source="单条分类"
    final={"实体":picked["entity"],"行":picked["line"],"性质":mode}
    return dict(status=state,final=final,observation=dict(**final,区间=picked["span"],性质来源=mode_source))


def resolve_scene(data,prior,groups,review):
    verify_format(data,prior)
    require(groups.keys()==data["questions"].keys(), "missing_slot")
    output={}
    for k,entries in groups.items():
        suggestion=review.get(k,{}).get("final")
        output[k]=settle(entries,prior[k],suggestion)
    verify_format(data,{k:v["final"] for k,v in output.items()})
    return output


def inference(cluster, rid, data):
    """Same Reader observations across routes. All outputs are diagnostic."""
    prior=automatic(cluster,rid+".base",data,False)
    notes=prior["notes"]
    sources=dict(single=bind201(cluster,rid+".one",data,notes),legacy=prior["bound"],
                 list=bind_candidates202(cluster,rid+".list",data,notes))
    decisions=assess(cluster,rid,data,proposals(data,sources))
    entries={k:v["entries"] for k,v in decisions.items()}
    review = choose(cluster,rid+".resolve",data,entries) if any(
        sum(v["verdict"]=="支持" for v in seq)>1 for seq in entries.values()) else {}
    return dict(prior=prior,decisions=decisions,review=review)


def compare(data,prior,decisions,review):
    out={}
    for arm in ("single","legacy","multi"):
        group={k:[v for v in res["entries"] if arm=="multi" or arm in v["origins"]]
               for k,res in decisions.items()}
        out[arm]=resolve_scene(data,prior["final"],group,review if arm=="multi" else {})
    return out
