"""Source-facing author and verifier adapters. The memory engine never receives source text."""
import re
from hashlib import sha256

from .. import require
from ..guarded202 import narration
from ..reading198 import obj, choices, pack
from ..world196 import Evidence
from .memory import KINDS, LINKS, LEVELS, CLOSE, entry

NONE = {"无","他","她","它","他们","她们","自己","你","我","大家","主角","对方","未知","不明"}
LAYERS = ("实况","话语","心理","回顾","存疑")


def short(n):
    return dict(type="string",minLength=1,maxLength=n)


def array(item,n):
    return dict(type="array",items=item,maxItems=n)


def pages(text,width):
    """A gapless stream of numbered lines, including white space and long paragraphs."""
    require(text.strip() and 128<=width<=5000,"invalid_chapter_or_width")
    start = cursor = 0
    lines = {}
    for raw in text.splitlines(keepends=True):
        while raw:
            room = width-(cursor-start)
            if lines and (len(lines)>=110 or len(raw)>room):
                yield start,cursor,lines
                start,lines = cursor,{}
                room = width
            piece,raw = raw[:room],raw[room:]
            if piece.strip():
                lines[str(len(lines)+1)] = (cursor,piece)
            cursor+=len(piece)
            if cursor-start>=width and not lines:
                # A whitespace-only region has coverage but needs no model call.
                yield start,cursor,{}
                start = cursor
    if cursor>start:
        yield start,cursor,lines
    require(cursor==len(text),"chapter_gap")


def present(graph,n,source,limit=14):
    names = [name for name in graph.people if name in source]
    # Only identifiers cross into LitMind. Even an unnamed return of an old object
    # can recall a thread. Lexical matches never assert a factual or causal link.
    cues = {source[i:i+3] for i in range(len(source)-2)
            if re.fullmatch(r"[\u3400-\u9fff0-9]{3}",source[i:i+3])}
    hints = {}
    for k,f in graph.facts.items():
        words = f["内容"]
        matches = {words[i:i+3] for i in range(len(words)-2)} & cues
        root = graph.root[k]
        if matches:
            hints[root] = max(hints.get(root,0),len(matches))
    return graph.select(n,mentions=names,limit=limit,hints=hints)


def propose(roles,rid,numbered,context,last,previous):
    # Give the first pass entity cues, not old observations that it could copy as new prose.
    # weave() gets the actual prior records after the new candidates have been frozen.
    cues = list(dict.fromkeys(f["主体"] for f in context["档案"]+previous))
    schema = obj(行=choices(*numbered),原词=short(18),主体=short(14),
                 相关人=short(14),性质=choices(*KINDS),内容=short(54),记忆=choices(*LEVELS),
                 前项=choices("无","本1","本2","本3","本4","本5"),联系=choices(*LINKS))
    task = ("你是长篇小说的总作者。顺序精读本次给出的全部原文，决定哪些事到数十章后仍会改变选择。"
            "先抓改变处境的具体事件与结果，再看它如何影响人物目标。不要把所有变化都写成打算和感想。"
            "列零到六个关键变化，按证据行先后。保留世界规则、身份或关系转折、行动动机、约定及代价、"
            "交易条件、实际结果、未兑现的伏笔。具体数字、期限和限制要准确。"
            "普通饮食、递东西、场景移动只在改变后续选择时才记。别写文学点评。"
            "按重要性取舍，合并重复意思，不满六项也可以。不添加任何推测影响或原文没有说的动机。"
            "主体与相关人只能用原文姓名或明确称呼，没有第二人填无。"
            "内容要独立说明谁做了什么、造成什么已知影响。区分目标和事实，区分说过与做成。"
            "人物心中打算记目标，知道或相信记认知，不能直接断言回忆为目前事实。"
            "人物之间的约定和条件分别记录。若某一条件制约了后续行为，保留其具体内容。"
            "先选关键行号，再从该行逐字摘取4至12个连续的关键原词。"
            "性质只选一个，实际结果填事实，心愿填目标，承诺填约定，前提或报价填条件，"
            "关系转折填关系，制度填规则，未解问题填悬念，人的认识填认知。"
            "前项只能引用本页更早项如本1。旧档案将在下一步核对。"
            "推进指仍未完成，达成和取消需要实况事实，因果只用于前事导致新事。"
            "修正仅可改写同主体同性质的旧记录。无直接联系用无和另起。"
            "记忆填长线用于改变命运的核心变化，阶段用于持续数章的交易或冲突，近景只供眼前。"
            "另写一条可在后文核对的预测，预测不会成为事实。只使用本页原文举证。\n"+
            pack(dict(已知名字提示=cues,是否章末=last,编号原文=numbered))+
            "\n从以上编号原文选出推动情节的转折。原词必须是从该行照抄的一小段，不能改写。"
            "内容以事件为主，不写‘显示了’之类的评论。优先保存导致选择变化的具体条件、数量、代价和最终结果。")
    return roles.ask("author",rid+".author",task,obj(变化=array(schema,6),后续预测=short(52)),1450)


def weave(roles,rid,context,previous,rows):
    """A separate author pass can suggest links, never change an observation or force a parent."""
    history=context["档案"]+previous
    independent={str(i):{k:r[k] for k in ("主体","性质","内容")} for i,r in enumerate(rows,1)
                 if r["联系"]=="另起"}
    if not history or not independent:
        return []
    spec=obj(本项=choices(*independent),旧项=choices(*(h["id"] for h in history)),
             依据=short(42),联系=choices(*LINKS[1:]))
    task=("站在长篇作者角度，找本页变化与前文的直接联系。最多三组，有依据才连。"
          "同一个人、同类话题或时间先后不够。旧事导致新事选因果。"
          "同一条未完事项有进展选推进，已兑现选达成，明确放弃选取消，同一事实纠错选修正。"
          "不要牵强附会，没有直接联系返回空数组。\n"+pack(dict(前文=history,本页变化=independent)))
    links=roles.ask("author",rid+".weave",task,obj(关联=array(spec,3)),410)["关联"]
    for link in links:
        require(link["本项"] in independent and link["旧项"] in {h["id"] for h in history}
                and link["联系"] in LINKS[1:],"invalid_weave")
        r=rows[int(link["本项"])-1]
        if r["联系"]=="另起":
            r.update(联系=link["联系"],前项=link["旧项"])
    return links


def review(roles,rid,numbered,context,previous,rows):
    if not rows:
        return {}
    spec = obj(依据行=choices("无",*numbered),主体身份=choices("人物","事物","地点","不明"),层=choices(*LAYERS),
               证实=choices("支持","不足","矛盾"),关联=choices("成立","不足","无"),
               主体亲历=choices("是","不确定"))
    claims = {str(i):r for i,r in enumerate(rows,1)}
    needed = {r["前项"] for r in rows if r["联系"]!="另起"}
    linked = [f for f in context["档案"]+previous if f["id"] in needed]
    task = ("你是独立校对。逐项回到本页原文核实主体、数值、时间、结果和性质。"
            "主体身份只判断候选的‘主体’字段所指是谁。人名、称呼、说话者、思考者均为人物，"
            "物品或机构为事物，地名为地点。不能用动作、客体或事件的类别给人分类。"
            "选择最直接证据行，没有填无。旧项只能核实联系，不是本页证据。核对内容全部成立才支持。误把计划、条件、传闻、回忆、梦或预期当成现实结果应判不足。"
            "如实记录说法、约定或条件可以支持并标为话语。目标和认知标为心理。已经发生的可观察变化标为实况。"
            "单独核实与前项的联系，事件相邻不代表因果。只有确实完成或明确取消同一件事才认可达成或取消。"
            "无前项填无。只有主体本人明确经历并知道整条内容才选亲历是，提到某人并不代表他知情。"
            "不要推断未读章节。\n"+
            pack(dict(关联旧项=linked,编号原文=numbered,候选=claims))+
            "\n逐项独立填写依据行与主体身份。涉及人物的目标或认知，主体必须是人物。")
    return roles.ask("verifier",rid+".check",task,obj(**{i:spec for i in claims}),850)


def admit(graph,book,n,text,clock,lines,spans,context,previous,rows,checks,page):
    """Keep rejected observations and unsupported links visible outside the committed state."""
    decisions,entries = [],[]
    known = {f["id"] for f in context["档案"]+previous}
    known_names = set(graph.people)
    accepted = {}
    seen = set()
    for i,row in enumerate(rows,1):
        check = checks[str(i)]
        result = dict(proposal=row,review=check)
        decisions.append(result)
        try:
            line,layer = check["依据行"],check["层"]
            require(check["主体亲历"] in ("是","不确定") and check["关联"] in ("成立","不足","无"),
                    "bad_review")
            require(check["证实"]=="支持" and line in lines and layer in LAYERS[:-1],"unsupported")
            subject_type = check["主体身份"]
            require(row["行"] in lines and subject_type in ("人物","事物","地点"),"bad_reference")
            require(row["性质"] in KINDS and row["联系"] in LINKS and row["记忆"] in LEVELS,"bad_type")
            start,quote = lines[line]
            require(0<len(row["内容"].strip())<=54,"bad_claim")
            anchor = row["原词"].strip()
            matches=[k for k,(_,s) in lines.items() if anchor in s]
            require(len(anchor)>=2 and matches,"no_source_anchor")
            if line not in matches:
                require(len(matches)==1 and row["行"] in matches,"anchor_line_conflict")
                line=matches[0]
                start,quote=lines[line]
            result["anchor_line"]=line
            for label in (row["主体"],row["相关人"]):
                if label=="无" and row["主体"]!="无":
                    continue
                require(label not in NONE and re.fullmatch(r"[\w·]{1,14}",label) and
                        (label in known_names or label in text[:start+len(quote)]),"unbound_participant")
            if row["性质"] in ("目标","认知"):
                require(subject_type=="人物","private_subject")
            if row["性质"]=="事实":
                require(layer=="实况" and any(re.search(r"[\u3400-\u9fff]",s) for s in spans[line]),
                        "not_observed")
            if layer=="心理":
                require(row["性质"] in ("目标","认知","悬念"),"private_as_fact")
            if layer=="回顾":
                require(row["性质"] in ("认知","悬念"),"undated_history")
            signature = (row["主体"],row["内容"])
            require(signature not in seen,"repeated_event")
            key = f"E{n}_{page}_{i}"
            parent = row["前项"]
            if parent.startswith("本"):
                parent=accepted.get(parent)
            f = {k:row[k] for k in ("主体","相关人","性质","内容","记忆","联系")}
            f.update(id=key,前项=parent,章=n,起=start,止=start+len(quote),层=layer,类型=subject_type,
                     主体亲历=subject_type=="人物" and check["主体亲历"]=="是")
            if row["联系"]!="另起" and (parent not in known or check["关联"]!="成立"):
                result["link_error"]="unverified_parent"
                f.update(前项="无",联系="另起")
            if f["联系"]=="另起":
                f["前项"]="无"
            if f["联系"] in CLOSE:
                require(layer=="实况","unobserved_completion")
            try:
                graph.check(f)
            except ValueError as exc:
                # A supported fact survives a stale link. It cannot settle the outstanding issue.
                if str(exc) not in {"stale_parent","future_parent","not_open","unrelated_revision",
                                    "completion_needs_observed_result"}:
                    raise
                result["link_error"]=str(exc)
                f.update(前项="无",联系="另起")
            ev = Evidence.from_text(book,n,start,quote,text)
            e = entry(book,f,ev,clock)
            graph.add(f)
            entries.append(e)
            accepted["本"+str(i)]=key
            known.add(key)
            seen.add(signature)
            result.update(status="接纳",fact=f)
        except ValueError as exc:
            result.update(status="暂存",reason=str(exc))
    return decisions,entries


def chapter(roles,graph,book,n,text,clock,width):
    """Process just the current chapter. No next chapter or draft enters these requests."""
    sections,entries,prior_page = [],[],[]
    context = present(graph,n-1,text)
    prefix = {}
    cursor = 0
    for page,(a,b,lines) in enumerate(pages(text,width),1):
        require(a==cursor and 0<=a<b<=len(text),"coverage")
        cursor=b
        section = dict(start=a,end=b,source_sha=sha256(text[a:b].encode()).hexdigest(),items=[])
        sections.append(section)
        if not lines:
            continue
        numbered = {k:piece for k,(_,piece) in lines.items()}
        prefix.update({(page,k):s for k,s in numbered.items()})
        visible = narration(prefix)
        rid = f"chapter.{n}.{page}"
        proposal = propose(roles,rid,numbered,context,b==len(text),prior_page)
        rows = proposal["变化"]
        require(isinstance(rows,list) and len(rows)<=6,"oversize_proposal")
        links = weave(roles,rid,context,prior_page,rows)
        checks = review(roles,rid,numbered,context,prior_page,rows)
        decisions,added = admit(graph,book,n,text,clock,lines,{i:visible[page,i] for i in lines},
                                context,prior_page,rows,checks,page)
        prior_page = (prior_page+[graph.describe(d["fact"]["id"]) for d in decisions if "fact" in d])[-5:]
        section.update(items=decisions,link_suggestions=links,forecast=proposal["后续预测"])
        entries.extend(added)
    require(cursor==len(text) and any("forecast" in s for s in sections),"incomplete_chapter")
    return dict(chapter=n,characters=len(text),source_sha=sha256(text.encode()).hexdigest(),
                incoming=context,pages=sections,events=len(entries),
                forecast=next(s["forecast"] for s in reversed(sections) if "forecast" in s)),entries


def period(roles,graph,level,start,n,eligible):
    """Summaries choose evidence IDs. A generated note has no authority over world facts."""
    keys = list(dict.fromkeys(eligible))
    if not keys:
        return {"笔记":"本期没有通过核验的事件","保留":[]}
    selected = []
    notes = []
    for batch,a in enumerate(range(0,len(keys),32)):
        ids = keys[a:a+32]
        body = ("从这些已核对的事件里挑出下一阶段仍有约束力的转折。"
                "写清人物目标如何演变、哪些选择造成后果、还欠什么。挑最多六个不同的事件编号，"
                "不要把未完事项写成已经发生。无意义的日常动作可舍弃。笔记限一百字。\n"+
                pack(dict(起章=start,止章=n,事件=[graph.describe(k) for k in ids])))
        summary = roles.ask("author",f"{level}.{n}.{batch}",body,
                            obj(保留=array(choices(*ids),6),笔记=short(128)),460)
        require(all(k in ids for k in summary["保留"]),"ungrounded_period")
        selected.extend(summary["保留"])
        notes.append(summary["笔记"])
    return dict(保留=list(dict.fromkeys(selected)),笔记="\n".join(notes))
