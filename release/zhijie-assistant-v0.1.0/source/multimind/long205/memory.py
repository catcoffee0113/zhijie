"""LitMind's structured continuity projection. No prompts, prose or model access."""
from collections import defaultdict
from copy import deepcopy

from .. import digest, require
from ..timeline197 import Change, Entry, Memory
from ..world196 import _plain


KINDS = ("事实","目标","约定","条件","关系","规则","悬念","认知")
LINKS = ("另起","因果","推进","达成","取消","修正")
OPEN = {"目标","约定","条件","悬念"}
CLOSE = {"达成","取消"}
FOLLOW = CLOSE|{"推进","修正"}
LEVELS = ("近景","阶段","长线")


def identity(book,kind,label):
    # Same IDs as the 203/204 entity interfaces, isolated per work.
    return "e"+digest([book,kind,label])[:20]


def owner(book,fact):
    return identity(book,fact["类型"],fact["主体"])


def entry(book,fact,evidence,clock):
    """The caller supplies a host-issued evidence locator. Only typed fields enter the graph."""
    who = owner(book,fact)
    person = fact["类型"]=="人物"
    private = fact["性质"] in ("认知","目标") or fact["层"]=="心理"
    audience = (who,) if person else ()
    t = clock+evidence.end
    changes = [Change(who,fact["类型"],fact["主体"],"entity",audience,True),
               Change(who,"剧情·"+fact["id"],fact,"component",reader=not private)]
    memories = []
    if fact["相关人"]!="无":
        other = identity(book,"人物",fact["相关人"])
        if other!=who:
            changes.append(Change(other,"人物",fact["相关人"],"entity",(other,),True))
    # A named participant does not automatically hear, observe or believe the event.
    if person and fact["性质"] in ("认知","目标"):
        memories.append(Memory(who,"意图" if fact["性质"]=="目标" else "相信",who,
                               fact["性质"],fact["内容"],t))
    elif person and not private and fact.get("主体亲历") and fact["层"] in {"话语","实况"}:
        memories.append(Memory(who,"亲历",who,fact["性质"],fact["内容"],t,about=t))
    return Entry(evidence,t,tuple(changes),tuple(memories),"long205."+fact["id"])


def facts_in(view):
    found = {}
    for who,card in view.entities.items():
        for c in card.components:
            if not c.name.startswith("剧情·"):
                continue
            f = _plain(c.value)
            require(c.name=="剧情·"+f["id"] and f["id"] not in found and
                    (card.kind,card.label)==(f["类型"],f["主体"]),"bad_world_projection")
            found[f["id"]] = f
    return found


class Continuity:
    """Immutable event history, plus derived, time-bounded tracks and promotion indexes."""
    def __init__(self):
        self.facts = {}
        self.root = {}
        self.latest = {}
        self.status = {}
        self.children = defaultdict(list)
        self.people = defaultdict(list)
        self.promoted = set()
        self.arc = []
        self.volume = []

    def check(self,f):
        key,p,link = f["id"],f["前项"],f["联系"]
        require(key not in self.facts and f["性质"] in KINDS and f["记忆"] in LEVELS,"invalid_event")
        require(link in LINKS and (link=="另起")==(p=="无"),"invalid_link")
        if p=="无":
            return
        require(p in self.facts,"unknown_parent")
        parent = self.facts[p]
        require((parent["章"],parent["止"]) <= (f["章"],f["止"]),"future_parent")
        if link in FOLLOW:
            root = self.root[p]
            require(self.latest[root]==p,"stale_parent")
            if link=="修正":
                require(f["主体"]==parent["主体"] and f["类型"]==parent["类型"]
                        and f["性质"]==parent["性质"],"unrelated_revision")
            if link!="修正":
                require(self.status[root]=="未完","not_open")
            if link in CLOSE:
                require(f["性质"]=="事实" and f["层"]=="实况","completion_needs_observed_result")

    def add(self,fact):
        f = deepcopy(fact)
        self.check(f)
        key,p,link = f["id"],f["前项"],f["联系"]
        self.facts[key]=f
        root = self.root[p] if link in FOLLOW else key
        self.root[key]=root
        self.latest[root]=key
        if link in CLOSE:
            self.status[root]=link
        elif link=="推进":
            self.status[root]="未完"
        else:
            self.status[root]="未完" if f["性质"] in OPEN else "已记"
        for name in {f["主体"],f["相关人"]}-{"无"}:
            self.people[name].append(key)
        if p!="无":
            self.children[p].append(key)
            if self.facts[p]["章"]<f["章"]:
                self.promoted.add(self.root[p])
        if f["记忆"]=="长线" or f["性质"]=="规则":
            self.promoted.add(root)

    def summarize(self,level,first,last,selection,eligible):
        require(level in ("arc","volume") and 1<=first<=last,"invalid_period")
        summaries = getattr(self,level)
        require(first==(summaries[-1]["止章"]+1 if summaries else 1),"period_gap")
        keys = list(dict.fromkeys(selection["保留"]))
        require(set(keys)<=set(eligible) and all(first<=self.facts[i]["章"]<=last for i in keys),
                "unseen_summary_reference")
        # Free summary is an editorial annotation. Only references may feed factual retrieval.
        summaries.append(dict(起章=first,止章=last,保留=keys,作者笔记=selection["笔记"]))
        if level=="volume":
            self.promoted.update(self.root[k] for k in keys)

    def describe(self,key):
        f = self.facts[key]
        root = self.root[key]
        out = {k:f[k] for k in ("id","章","主体","相关人","性质","内容","层","前项","联系")}
        out["状态"] = self.status[root] if self.latest[root]==key else "旧记录"
        if key!=root:
            out["起点"] = self.facts[root]["内容"]
        return out

    def profiles(self):
        """One latest state per thread with the evidence edges preserved. Author view only."""
        result = {}
        for name,links in self.people.items():
            roots = list(dict.fromkeys(self.root[k] for k in links))
            current = [self.latest[r] for r in roots]
            result[name] = dict(关联记录=links[:],当前线索=current,
                未完=[self.latest[r] for r in roots if self.status[r]=="未完"],
                心理=[k for k in current if self.facts[k]["主体"]==name and
                    self.facts[k]["性质"] in {"认知","目标"}],
                关系=[k for k in current if self.facts[k]["性质"]=="关系"])
        return result

    def select(self,n,mentions=(),limit=14,hints=None):
        """Reserve space for open obligations, the current arc, remote anchors and consequences."""
        require(limit>0 and all(f["章"]<=n for f in self.facts.values()),"future_memory")
        mentioned = set(mentions)
        hints = hints or {}
        require(set(hints)<=self.latest.keys(),"unknown_hint")
        focus = {self.root[k] for name in mentioned for k in self.people.get(name,[])}
        related = {self.root[self.facts[r]["前项"]] for r in focus if self.facts[r]["前项"]!="无"}
        recent = {self.root[k] for a in self.arc[-2:] for k in a["保留"]}
        def score(r):
            last = self.facts[self.latest[r]]
            return (5*(r in focus)+3*(r in related)+2*(r in recent)+2*(r in self.promoted)
                    +int(self.status[r]=="未完")*3+min(5,hints.get(r,0)), last["章"],last["止"],r)
        ranked = sorted(self.latest,key=score,reverse=True)
        live = [r for r in ranked if self.status[r]=="未完"]
        durable = [r for r in ranked if r in self.promoted]
        # No destructive pruning. An old scene can return via a new explicit link.
        available = [r for r in ranked if r in self.promoted or r in recent or r in related or r in hints or
                     self.status[r]=="未完" and (r in focus or self.facts[r]["记忆"]!="近景") or
                     n-self.facts[self.latest[r]]["章"]<=
                     (1 if self.facts[self.latest[r]]["记忆"]=="近景" else 8)]
        active = [r for r in available if self.status[r]=="未完"]
        latest = [r for r in available if self.facts[self.latest[r]]["章"]==n]
        people = [r for r in available if r in focus and
                  self.facts[self.latest[r]]["性质"] in {"关系","认知","目标"}]
        recalled = sorted(hints,key=lambda r:(hints[r],score(r)),reverse=True)
        priority = active[:max(1,limit//4)]+recalled[:max(1,limit//6)]+latest[:max(1,limit//4)]
        priority += people[:max(1,limit//6)]+durable[:max(1,limit//5)]
        priority += [r for r in available if r in recent][:max(1,limit//5)]
        roots = list(dict.fromkeys(priority+available))[:limit]
        return dict(截止章=n,未完总数=len(live),未带入未完数=len(set(live)-set(roots)),
                    阶段沿用=[self.latest[r] for r in roots if r in recent],
                    字面唤醒=[self.latest[r] for r in roots if r in hints],
                    档案=[self.describe(self.latest[r]) for r in roots])

    def packet(self):
        return dict(事件=deepcopy(self.facts),起点=dict(self.root),最新=dict(self.latest),
                    状态=dict(self.status),后果=deepcopy(dict(self.children)),
                    人物与对象=deepcopy(dict(self.people)),长期保留=sorted(self.promoted),
                    阶段=deepcopy(self.arc),卷=deepcopy(self.volume))
