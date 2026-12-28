"""Chapter-level Qwen read / verify / reconcile, with evidence issued by the host."""
from __future__ import annotations

from hashlib import sha256
import json

from . import digest, require
from .cluster198 import ClusterRequest, Scheduler, _entry_packet
from .timeline197 import Entry, Change, Memory, project
from .world196 import Evidence, _UNIQUE


def obj(**properties):
    return dict(type="object", properties=properties, required=list(properties), additionalProperties=False)


def choices(*values):
    return dict(type="string", enum=list(values))


STRING = {"type": "string"}
TEXT = obj(text=STRING)
KINDS = ("事实", "关系", "结束关系", "亲历", "梦境", "意图", "听闻", "相信", "怀疑", "推测")


def pack(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def chunks(text, width=1500):
    """Lossless slices. Number references on the host, never count offsets in the model."""
    require(isinstance(text, str) and text.strip() and width >= 64, "empty_or_invalid_input")
    position = 0
    while position < len(text):
        end = min(len(text), position+width)
        if end < len(text):
            split = text.rfind("\n", position+width//2, end)
            if split >= 0:
                end = split+1
        yield position, text[position:end]
        position = end


def lines_for(book, chapter, source, start, piece):
    lines = {}
    cursor = start
    for line in piece.splitlines(keepends=True):
        quote = line.rstrip("\r\n")
        if quote.strip():
            lines[str(len(lines)+1)] = Evidence.from_text(book, chapter, cursor, quote, source)
        cursor += len(line)
    return lines


def skim(packet):
    return {"对象": {i: e["label"] for i,e in packet["entities"].items()},
            "状态": {i: {k:c["value"] for k,c in e["components"].items()}
                   for i,e in packet["entities"].items() if e["components"]},
            "关系": [[r["subject"],r["key"],r["target"]] for r in packet["relations"]]}


BINDER_RULES = (
    "绑定阶段只处理主体、目标和状态。不要把旧卡片当作本段新事实。"
    "区分人、其使用的身体、物品整体及各部件。仅更新直接受影响的对象。"
    "区分关系建立与终止，不由失去推断新持有人。"
    "打算不是结果，梦境不是现实，往事不覆盖现在。"
    "身份无法确定时填未绑定，不要猜。"
)


class ChapterService(Scheduler):
    """Trusted scheduler. Only serialized data, never this object, goes to a worker."""

    def _read(self, req, lines, context, request_id, narrator):
        ids = list(context["对象"])
        pov = context["对象"].get(narrator, "未指定")
        source = "\n".join(f"{i}|{ev.quote}" for i,ev in lines.items())
        notes = obj(outcome=dict(type="string",maxLength=150))
        lead = (f"请从小说中提取主要事件。我指{pov}。\n"+"\n".join(ev.quote for ev in lines.values())+
                "\n用一句话说清谁对谁做了什么，造成了什么结果。勿续写，勿评价。填入outcome。")
        brief = self.cluster._ask(req.role, request_id, lead, schema=notes, limit=600)
        require(isinstance(brief.get("outcome"),str), "invalid_events")
        spec = obj(events=dict(type="array", maxItems=3, items=obj(
            line=choices(*lines), subject=choices(*ids,"未绑定"), mode=choices(*KINDS),
            key=dict(type="string",minLength=1,maxLength=10),
            value=dict(type="string",minLength=1,maxLength=32), time=choices("当前","回忆","不明"))))
        body = (f"第{req.chapter}章。叙述者我={narrator or '未指定'}。对象ID表{pack(context['对象'])}。\n"
                "必须阅读整段，优先更新客观世界卡片，尽可能少记零碎的个人经历。选至多三项影响后文的实际变化。"
                "先找整段最重要的事件，再给每个事件最有力的证据行号。"
                + BINDER_RULES +
                "\n不同的人不能混同。未建卡的人或物填未绑定。对象状态用事实，key是简短属性，value是明确值。"
                "关系和结束关系的value必须是对象ID。亲历、意图、梦境等以本人为subject。"
                "不要把话语、猜测、梦境、回忆当成当前事实。不可从计划推导结果。"
                "别复述旧关系，用中文属性名记录本段新增后果。无变化返回空数组。\n"
                "输出events数组，字段为line,subject,mode,key,value,time。\n"
                + source + "\n旧记录仅用于消歧 "+pack([context["关系"],context["状态"]])+
                "\n阅读器候选 "+brief["outcome"]+
                "\n先检查文末出现的后果，再查中间。受损、丢失等用物品为主体。身体伤势归身体。"
                "有充分事实优先写为事实，心理活动才用亲历、梦境等。第一人称的我对应"+str(narrator))
        data = self.cluster._ask("binder", request_id+".bind", body, schema=spec, limit=1200)
        require(isinstance(data.get("events"), list), "invalid_events")
        return data["events"],brief["outcome"]

    def _judge(self, req, lines, proposals, context, rid, narrator):
        if not proposals:
            return []
        schema = obj(**{str(i): obj(verdict=choices("支持","反驳","不足"), reason=dict(type="string",maxLength=40),
                                    witness=choices("无", *[k for k in context["对象"]
                                                         if k in context["人物"]]))
                        for i in range(len(proposals))})
        body = (f"第一人称为{narrator or '未指定'}。对象{pack(context['对象'])}。旧记录仅用于消歧{pack([context['关系'],context['状态']])}。"
                "仅根据本段证据逐条判断命题的主体、属性、内容、时态是否正确。事实必须是现实发生。"
                "注意身体和人格不同，梦境不是真实事件。旧记录不可充当新事实，证据行必须支持结论，不能援用后文。"
                "witness只填这一行已明确知道此事的人物ID，未确认写无。对心理活动只可填本人。"
                "每项给出verdict、简短reason、witness。认错人或身体时判反驳。\n" +
                "\n".join(f"{i}|{e.quote}" for i,e in lines.items()) +
                "\n命题和对应引文\n" + pack({i:dict(**r,quote=lines[r["line"]].quote)
                                             for i,r in enumerate(proposals)}) +
                "\n逐条检查引用的那一行。不能用别的行代替，没有足够证据就填不足。")
        verdicts = self.cluster._ask("verifier", rid, body, schema=schema, limit=1400)
        require(set(verdicts) == set(schema["required"]), "incomplete_verification")
        return [verdicts[str(i)] for i in range(len(proposals))]

    @staticmethod
    def _entry(row, judgment, evidence, context, at, origin):
        mode, subject, key, value = (row[k] for k in ("mode", "subject", "key", "value"))
        ids = context["对象"]
        require(mode in KINDS and subject in ids and isinstance(key,str) and key.strip()
                and isinstance(value,str) and value.strip(), "invalid_claim")
        require(judgment["verdict"] in ("支持","不足","反驳"), "invalid_verdict")
        require(row["time"] in ("当前","回忆","不明"), "invalid_time")
        if judgment["verdict"] == "反驳":
            return None, "反驳"
        witness = judgment["witness"]
        require(witness == "无" or witness in context["人物"], "wrong_witness")
        known = judgment["verdict"] == "支持" and row["time"] == "当前"
        if mode not in ("事实", "关系", "结束关系"):
            require(subject in context["人物"], "memory_observer")
            if not known or witness != subject:
                return None, "记忆待核"
            return Entry(evidence, at, memories=(Memory(subject, mode, subject, key, value, at),),
                         origin=origin), "记忆"
        kind = "component" if mode == "事实" else "relation"
        require(value != "未绑定" and key not in ids, "unbound_value")
        if kind == "component":
            require(key not in _UNIQUE and value not in ids, "relationship_as_component")
        if kind == "relation":
            require(value in ids, "unknown_target")
        require(key not in {"body","capacity","container","open","locked","transferable","carrier"},
                "reserved_capability")
        # A model may claim a witness is present merely because an old card
        # mentions them. Restrict automatic grants to the bound narrator.
        who = (witness,) if known and witness == context.get("narrator") else ()
        change = Change(subject, key, value, kind, who, known, end=mode == "结束关系")
        if not known:
            return Entry(evidence, None if row["time"] != "当前" else at, (change,), origin=origin,
                         pending_id=digest([origin, row])), "待核"
        return Entry(evidence, at, (change,), origin=origin), "确认"

    def process(self, request: ClusterRequest, text, *, purpose, narrator=None, width=680, plan=None):
        """Read an entire chapter before issuing a single optionally committable batch."""
        version = self._bound(request, writing=True)
        require(purpose in {"original","draft","final"}, "purpose")
        original = purpose == "original"
        require(request.role == ("reader" if original else "reconciler"), "worker_role")
        require(original == (request.branch == "original"), "wrong_partition")
        require(request.story >= len(text), "story_interval")
        start_time = request.story-len(text)
        records = [] if not version else self.knowledge._prefix(version, 2**63-1, request.branch, None, version)
        previous = project(records, start_time, role="reader")
        context = skim(previous.packet())
        context["人物"] = [i for i,e in previous.entities.items() if e.kind == "人物"]
        context["narrator"] = narrator
        require(context["对象"] and (not narrator or narrator in context["人物"]), "missing_cast")
        batch = digest([request.book,request.branch,version,request.chapter,request.story,
                        purpose,request.request_id,sha256(text.encode()).hexdigest()])
        report = dict(batch=batch, purpose=purpose, version=version, chapter=request.chapter,
                      previous_view=digest(previous.packet()),
                      blocks=[], decisions=[], changes=[], source_sha=sha256(text.encode()).hexdigest())
        seen, entries = set(), []
        for index,(start,piece) in enumerate(chunks(text,width)):
            lines = lines_for(request.book, request.chapter, text, start, piece)
            rid = f"{batch}.{index}"
            report["blocks"].append(dict(start=start, end=start+len(piece), sha=sha256(piece.encode()).hexdigest()))
            if not lines:
                continue
            rows, brief = self._read(request, lines, context, rid+".read", narrator)
            report["blocks"][-1]["candidates"] = brief
            require(all(isinstance(r,dict) and r.get("line") in lines for r in rows), "unknown_reference")
            rows.sort(key=lambda row: lines[row["line"]].end)
            for j in range(0,len(rows),4):
                part = rows[j:j+4]
                verdicts = self._judge(request,lines,part,context,f"{rid}.verify.{j}",narrator)
                for row, result in zip(part,verdicts,strict=True):
                    evidence = lines[row["line"]]
                    key = digest([evidence.start, row])
                    if key in seen:
                        continue
                    seen.add(key)
                    audit = dict(proposal=row, review=result, start=evidence.start, end=evidence.end)
                    report["decisions"].append(audit)
                    try:
                        if (row["subject"] in context["人物"] and row["subject"] != narrator
                            and context["对象"][row["subject"]] not in evidence.quote):
                            raise ValueError("unconfirmed_actor_binding")
                        entry, status = self._entry(row,result,evidence,context,start_time+evidence.end,
                                                    f"qwen198.{batch}.{key}")
                        audit["status"] = status
                        if not entry:
                            continue
                        record = _entry_packet(entry)
                        self.knowledge._validate(records, record)
                    except (ValueError,KeyError,TypeError) as exc:
                        audit.update(status="结构待核", error=str(exc)[:80])
                        continue
                    records.append(record)
                    entries.append(entry)
                    if status == "确认":
                        report["changes"].append([row["subject"],row["key"],row["value"]])
            updated = project(records, start_time+start+len(piece), role="reader")
            context.update(skim(updated.packet()))
        require(report["blocks"][-1]["end"] == len(text), "incomplete_coverage")
        require(self._bound(request, writing=True) == version, "stale_version")
        report["preview"] = project(records, request.story, role="reader").packet()
        if plan:
            spec = obj(realized=STRING, missing=STRING, added=STRING, conflicts=STRING)
            body = ("区分已落实、未落实、新增内容及冲突。计划不能充当事实。只比对核验通过的变化。"
                    "返回realized、missing、added、conflicts。\n" + pack(dict(plan=plan,changes=report["changes"])))
            report["comparison"] = self.cluster._ask("reconciler", batch+".compare",body,schema=spec,limit=500)
        grant = None if purpose == "draft" else self._grant(request,text,entries,version)
        return report, grant
