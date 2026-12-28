"""Read-only handoff with a separate check for narrator vs character evidence."""
from copy import deepcopy
import re

from . import require
from .calibration199 import verify_format
from .evidence202 import EMPTY, VERIFY_TASK
from .handoff202 import inference
from .reading198 import choices, obj, pack
from .scope202 import resolve
from .split201 import VERDICTS


_QUOTES = {"“":"”", "「":"」", "『":"』", '"':'"'}
_WAKE = re.compile(r"醒来|惊醒|梦醒|睁开.*眼")
_DREAM = re.compile(r"做梦|梦境|梦中|梦里|梦醒|[噩恶美]梦|一场梦")
_TIME = re.compile(r"曾经|曾[把将在有为任向于]|当初|从前|往年|先前|昔日|小时候|前几[天年月]|[天年月]前")
_NOW = re.compile(r"如今|现在|至今|此刻|目前")


def narration(source):
    """Keep separate spans. Never join text across quotes to fabricate a citation."""
    stack, result = [], {}
    for line, text in source.items():
        spans, current = [], []
        for char in text:
            if stack and char == stack[-1]:
                stack.pop()
            elif char in _QUOTES:
                if current:
                    spans.append("".join(current))
                    current.clear()
                stack.append(_QUOTES[char])
            elif not stack and char not in _QUOTES.values():
                current.append(char)
        if current:
            spans.append("".join(current))
        result[line] = spans
    return result


def dream_check(cluster, rid, data, claim, line):
    values = ("梦内事件","醒来或清醒时的事件","不确定")
    body = ("只辨认这件事发生在梦里还是清醒时。先找梦境开始、醒来、事后揭示在做梦的界限。"
            "若一段情节刚结束便醒来并确认刚才在做梦，刚才那段情节属于梦内事件。"
            "醒来本身、正在睡觉和醒来后回忆梦的动作属于现实。问梦的内容才算梦内事件。"
            "与梦无关的事选清醒。只判断指定陈述。\n"+
            pack(dict(原文=data["source"], 关键行=line, 陈述=claim)))
    answer = cluster._ask("verifier",rid,body,schema=obj(范围=choices(*values)),limit=64)
    require(isinstance(answer,dict) and set(answer)=={"范围"} and answer["范围"] in values,"invalid_dream")
    return answer["范围"]


def narrator_check(cluster, rid, data, claim, line, spans):
    """Do not show the character's quoted words to a witness for an objective fact."""
    if not any(re.search(r"\w",s) for s in spans[line]):
        return "无旁白"
    ids = list(spans)
    i = ids.index(line)
    packet = dict(称谓=data["context"],原文={k:spans[k] for k in ids[max(0,i-1):i+2]},
                  关键行=line,陈述=claim)
    body = VERIFY_TASK+"\n人物引语已剔除。只根据保留的旁白检查，禁止还原被删掉的内容。\n"+pack(packet)
    schema = obj(依据=dict(type="string",minLength=1,maxLength=24),裁决=choices(*VERDICTS))
    raw = cluster._ask("verifier",rid,body,schema=schema,limit=150)
    require(isinstance(raw,dict) and set(raw)=={"裁决","依据"} and raw["裁决"] in VERDICTS and
            isinstance(raw["依据"],str) and raw["依据"].strip(),"invalid_narration")
    return raw["裁决"]


def guard(cluster, rid, data, output, prior):
    """No new pairs. No replacement of an abstention, rejection or unresolved tie."""
    spans = narration(data["source"])
    positions = {k:i for i,k in enumerate(spans)}
    boundaries = [positions[k] for k,seq in spans.items() if any(
        _WAKE.search(t) and _DREAM.search(t) for t in seq)]
    result = deepcopy(output)
    seen = {}
    for arm, group in result.items():
        for k, record in group.items():
            if not record["observation"]:
                continue
            final = record["final"]
            pair = (k, final["实体"],final["行"])
            if pair in seen:
                record.update(deepcopy(seen[pair]))
                continue
            name, line, mode = final["实体"],final["行"],final["性质"]
            claim = record["scope"]["claim"]
            require(claim==data["questions"][k].replace("□",name) and line==record["scope"]["line"],
                    "mismatched_claim")
            old = prior["final"][k]
            previous = old["性质"] if (old["实体"],old["行"]) == (name,line) else None
            parts = spans[line]
            mixed = parts != [data["source"][line]]
            checks = {}
            key = f"{rid}.{k}.{line}.{data['cards'].index(name)}"
            # A later awakening can reframe the preceding scene only.
            # Never propagate it to the waking action or subsequent events.
            if any(positions[line]<j for j in boundaries) and (previous != "现实" or not parts):
                frame = dream_check(cluster,key+".dream",data,claim,line)
                checks["dream"] = frame
                if frame == "梦内事件":
                    mode = "梦境"
                elif frame == "不确定" and mode == "现实":
                    mode = None
            elif (positions[line] in boundaries and mode == "梦境" and
                  previous=="现实" and _WAKE.search(claim)):
                mode = "现实"
                checks["dream"] = "醒来动作"
            if mode == "现实" and _TIME.search(claim) and not _NOW.search(claim):
                mode = "往事"
                checks["time"] = "明确回顾"
            # A conflict about speech vs fact needs an independent witness.
            # A second pass cannot supply a missing pair or promote a rejection.
            if mode == "现实" and mixed:
                check = narrator_check(cluster,key+".witness",data,claim,line,spans)
                checks["narrator"] = check
                if check != "支持":
                    mode = None
            if not mode:
                patch = dict(status="旁白证据待核",final=EMPTY.copy(),observation=None,checks=checks)
            else:
                patch = dict(final=dict(final,性质=mode),observation=dict(record["observation"],性质=mode),
                             checks=checks)
            seen[pair] = patch
            record.update(deepcopy(patch))
        verify_format(data,{k:v["final"] for k,v in group.items()})
    return result


def observe(cluster, rid, data):
    """Run the current handoff on an unlabelled scene. No write grant is issued."""
    upstream = inference(cluster,rid,data)
    raw = resolve(cluster,rid+".scope",data,upstream["decisions"],upstream["review"])
    resolved = guard(cluster,rid+".guard",data,raw,upstream["prior"])
    return dict(**upstream,resolved=resolved["multi"])
