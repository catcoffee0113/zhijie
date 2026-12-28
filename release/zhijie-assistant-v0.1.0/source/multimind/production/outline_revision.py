"""Author handoffs and best-effort repairs inside the existing volume expander."""
from copy import deepcopy
from difflib import SequenceMatcher
import hashlib
import json
import re

from ..reading198 import obj, pack
from ..long205.reading import short
from ..muse_profile import volume_options
from .narrative import PlannedChapter


def planned_handoff(previous):
    """Report only one instance of each prior outcome and the latest planned status."""
    if not previous:
        return {}
    used = {}
    for chapter in previous:
        for event in chapter.get("required_events", ()):
            used.setdefault(_key(event),(chapter["number"],event))
    last=previous[-1]
    return {"already_planned_once":list(used.values())[-32:],
            "latest":{"chapter":last["number"],
                      "outcomes":[x for x in last["required_events"] if used[_key(x)][0]==last["number"]]
                                 or last["required_events"][:1],
                      "relationships":last.get("relationship_changes",[])}}


def chapter_briefs(client, volume, start, end, previous, world, muse_rows, path, signature, stage):
    """Connect each local creative question to a distinct change in the planned world."""
    keys = [str(n) for n in range(start,end+1)]
    # A later chapter inherits the preceding consequence instead of inventing
    # another version of the same opening state.
    schema = obj(**{key:obj(**({"before":short(90)} if key == keys[0] else {}),
                            question=short(100),after=short(100)) for key in keys})
    packet = {
        "卷名":volume.title,"本卷范围":[volume.start_chapter,volume.end_chapter],
        "本卷目标":volume.purpose,"冲突":volume.central_conflict,
        "原文或前卷已确认的终态":world["confirmed_boundary"],
        "可参考的卷内转折，若与已发生事实冲突则舍弃":list(volume.turning_points),
        "角色弧线":list(volume.character_arcs),
        "后卷保留的发展":world["later_volumes"],
        "卷级灵感仅供选择":volume_options(client, muse_rows),
        "此前已规划的进展，不能再当新发现":[[x["number"],x["objective"]] for x in previous],
        "上一章计划交接":previous[-1] if previous else None,
        "本批章号":keys,
    }
    if previous:
        # The volume opening is not the state reached midway through a volume.
        packet={"卷名":volume.title,"本卷范围":[volume.start_chapter,volume.end_chapter],
                "本卷方向（已达成部分只写后果）":volume.purpose,
                "后卷保留的发展":world["later_volumes"],
                "本卷已规划结果，均视为前提，禁止再次发现、调查或确认同一结果":planned_handoff(previous),
                "本批章号":keys}
    if getattr(client, "muse_seed", None) is not None:
        if previous:
            packet["可延续的卷级灵感"] = volume_options(client, muse_rows)
        packet["创意使用原则"] = (
            "只展开符合卷目标与既有铺垫的设想，不混用互斥路线。新机制先铺垫触发条件，"
            "后续追踪已选行动的限制和代价，不重复引入。候选不是既有事实。")
    if getattr(client, "original_book", False) and "原文或前卷已确认的终态" in packet:
        packet["开书设定或前卷已确认的终态"] = packet.pop("原文或前卷已确认的终态")
    packet["人物及社会身份（仅作参考）"] = world.get("cast_roles", [])
    packet["世界规则"] = world.get("rules", [])
    prompt = (
        "你是AuthorMind。请给MuseMind分配逐章创作问题，每章只给一个问题，先不写详细章纲。"
        "按章号连续推演。仅首章填写before，严格承接交接处境，后续章自动继承前章after。"
        "question是只有该章要解决的具体困难，"
        "after是造成的可观察后果，必须成为下一章的起因。沿用前章身份、位置、已知信息和已有物品。"
        "每章只追踪一个具体问题。每个字段约35字。每次发现或转变只安排一次，后续写代价与连锁影响。"
        "从最新结果引发的新麻烦起步，推进到此前没写过的关系、资源或行动条件。"
        "已知的事实不要写成疑问。若已有证据，写它被谁使用后改变了什么。不要每章交代所有人物。"
        "不能凭空赋予人物职务、权限、资源或特殊能力。不要把后卷才要解决的问题提到本卷。"
        + ("卷纲中的转折是备选想法，世界设定和人物认知须分开，未发生的计划不能当成事实。"
           if getattr(client, "original_book", False) else
           "卷纲中的转折是备选想法，禁止改写原文伤害的起因与时间。只处理已发生事件的后果。")
        + "按指定章号作键输出JSON。\n" + pack(packet))
    from .style import planning_preference
    prompt += planning_preference(client)
    fingerprint = hashlib.sha256((signature+prompt).encode()).hexdigest()
    if path.is_file():
        try:
            cached = json.loads(path.read_text("utf8"))
            if cached["input_digest"] == fingerprint and list(cached["briefs"]) == keys:
                return cached["briefs"]
        except (KeyError, ValueError, TypeError):
            pass
    stage("outline-brief",attempt=1)
    rid=f"outline-brief.{start}-{end}"
    if rid in getattr(getattr(client,"roles",None),"calls",{}):
        rid=client._id(rid)
    raw = client._ask("author",rid,prompt,schema,2400)
    briefs = {}
    before = raw[keys[0]].get("before")
    for k in keys:
        row = dict(before=before, question=raw[k].get("question"), after=raw[k].get("after"))
        if not all(isinstance(x,str) and x.strip() for x in row.values()):
            raise ValueError(f"incomplete_outline_brief:{k}")
        briefs[k] = row
        before = row["after"]
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(dict(input_digest=fingerprint,briefs=briefs),ensure_ascii=False,indent=2),"utf8")
    tmp.replace(path)
    return briefs


def _key(text):
    return re.sub(r"[\s，。；：、！？‘’“”【】（）,.!?]+", "", str(text))


def _match(text, seen):
    """Identify copied passages for ranking only; no new production veto."""
    if not text:
        return None
    if text in seen:
        return seen[text]
    if len(text) < 14:
        return None
    for old,n in seen.items():
        if min(len(old),len(text)) < .78*max(len(old),len(text)):
            continue
        seq=SequenceMatcher(None,old,text,autojunk=False)
        if seq.quick_ratio() >= .86 and seq.ratio() >= .86:
            return n
    return None


def assess(rows, previous):
    """Prefer complete drafts with fewer repeats. Keep the first in case of a tie."""
    events,goals,hooks={},{},{}
    for x in previous:
        for e in x.get("required_events",()):
            events[_key(e)]=x["number"]
        goals[_key(x["objective"])]=hooks[_key(x.get("ending_question",""))]=x["number"]
    problems={}
    scenes={}
    repeated=total=bad=repeat_goals=repeat_hooks=0
    for row in rows:
        reasons=[]
        if not (row.required_events and row.cast and row.pov_character and row.objective.strip()):
            bad+=1
            reasons.append("补齐事件、视角、目标和出场人物")
        for i,event in enumerate(row.required_events,1):
            total+=1
            k=_key(event)
            match=_match(k,events)
            if match is not None:
                repeated+=1
                reasons.append(f"第{i}个事件与第{match}章重复，推进其后果")
            events.setdefault(k,row.number)
        k=_key(row.objective)
        match=_match(k,goals)
        if match is not None:
            repeat_goals+=1
            reasons.append(f"目标与第{match}章相同，改写下一步选择")
        goals.setdefault(k,row.number)
        k=_key(row.ending_question)
        if k and k in hooks:
            repeat_hooks+=1
            reasons.append(f"章末问题与第{hooks[k]}章相同，承接本章新后果")
        hooks.setdefault(k,row.number)
        scene=_key(getattr(row,"scene_anchor",""))
        if scene:
            scenes.setdefault(scene,[]).append(row.number)
        if reasons:
            problems[row.number]=reasons
    for scene,numbers in scenes.items():
        if len(numbers) >= 3:
            for n in numbers[2:]:
                problems.setdefault(n,[]).append(
                    f"场景锚点与前两章重复：{scene}，必须转移场景或产生不可逆行动")
    return dict(incomplete=bad,repeated_events=repeated,total_events=total,
                repeated_goals=repeat_goals,repeated_hooks=repeat_hooks,problems=problems)


def _rank(report, warnings):
    return (report["incomplete"],report["repeated_events"],report["repeated_goals"],
            report["repeated_hooks"],len(warnings),-report["total_events"])


def select_best(client, start, end, previous, prompt, schema, stage, parse, quality, briefs, ideas):
    """Preserve valid material and edit only implicated rows, at most twice."""
    best=best_score=None
    attempts=[]
    for attempt in range(3):
        kind="outline-repair" if attempt else "outline-author"
        stage(kind,attempt=attempt+1)
        rid=f"outline-expand.{start}-{end}"+(f".repair{attempt}" if attempt else "")
        if rid in getattr(getattr(client,"roles",None),"calls",{}):
            rid=client._id(rid)
        if best is None:
            task="你是AuthorMind。\n"+prompt
            if attempt:
                task+="\n上次输出缺少完整结构。请按指定章号逐章返回完整JSON。"
            spec=schema
        else:
            incumbent,report,warnings,_=best
            fixes=report["problems"]
            if not fixes:
                break
            item=deepcopy(schema["properties"]["chapters"]["items"])
            # Explicit chapter keys let the model patch nonadjacent problems without
            # regenerating the unchanged chapters between them.
            spec=obj(**{str(n):dict(item,properties={**item["properties"],"number":{"type":"integer","enum":[n]}})
                        for n in fixes})
            # A compact replacement task, not a second copy of the old event table.
            packet={"只修改这些章":fixes,"本段交接":briefs,
                    "保留的相邻章节":[[x.number,x.objective] for x in incumbent if x.number not in fixes],
                    "有问题的章节":[x.to_dict() for x in incumbent if x.number in fixes],
                    "可选创意":{str(n):ideas[str(n)] for n in fixes}}
            if attempt == 2:
                packet["最后一次调整"]="从本章after倒推必要行动。若有两条事件且其中一条已经发生，只留下推动新结果的那一条。"
            task=("你是AuthorMind。只返回列出的章号到修订章纲的映射。保持前后状态衔接，"
                  "保留独有行动与后果，重复的支线可直接删除。让本章产生此前没有的具体后果，"
                  "不要重置人物经历。不要照抄问题材料。输出JSON。\n"+pack(packet))
        try:
            output=client._ask("author",rid,task,spec,6400 if attempt else 5400)
            if best is None:
                rows=parse(output,start,end)
            else:
                replacements={n:PlannedChapter(**output[str(n)]) for n in fixes}
                if any(x.number!=n for n,x in replacements.items()):
                    raise ValueError("wrong_repair_number")
                rows=tuple(replacements.get(x.number,x) for x in incumbent)
            if [x.number for x in rows]!=list(range(start,end+1)):
                raise ValueError("missing_outline_numbers")
            report=assess(rows,previous)
            warnings=quality(rows)
        except (ValueError,TypeError,KeyError,AssertionError,RuntimeError,AttributeError) as exc:
            attempts.append({"attempt":attempt,"error":str(exc)[:300]})
            continue
        score=_rank(report,warnings)
        # Never trade fewer old events for more, or allow deleting unique events
        # to inflate a percentage. A missing required field can always be repaired.
        improved=best is None or score<best_score
        if best and not best[1]["incomplete"]:
            old=best[1]
            if (report["total_events"]-report["repeated_events"] <
                    old["total_events"]-old["repeated_events"]):
                improved=False
        attempts.append(dict(attempt=attempt,adopted=improved,**report))
        if improved:
            best=(rows,report,warnings,attempt)
            best_score=score
        if not best[1]["problems"]:
            break
    if not best or best[1]["incomplete"]:
        raise ValueError(f"outline_incomplete:{start}-{end}:{attempts[-1]}")
    rows,report,warnings,idx=best
    return rows, list(warnings)+[f"第{n}章：{'；'.join(reasons)}" for n,reasons in report["problems"].items()],dict(selected_attempt=idx,attempts=attempts)
