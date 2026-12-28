"""Genesis V2. Branch-local research, model handoffs and explicit edition adoption."""
from hashlib import sha256
import json
import sqlite3

from .studio import Genesis, _array, _encode, obj, short, choices, VOICES, REACTION, REVIEW
from .objects import assemble, describe, ObjectWorld, OPS, BASE_CLASSES, resolve_types

FIELDS = _array(obj(name=short(40), value=short(90)), 0, 14)
MECHANISMS = obj(routes=_array(obj(name=short(40), mechanism=short(240),
    prerequisite=short(150), cost=short(140), everyday=short(150)), 2, 4))


def design(count):
    return obj(route=choices(*(str(i+1) for i in range(count))), rationale=short(260),
        tradeoff=short(240), overview=short(800), rules=_array(short(180)),
        classes=_array(obj(name=short(48), base=short(48), attributes=FIELDS)),
        cards=_array(obj(id=short(48), label=short(60), kind=choices("人物","地点","事物"),
                         class_name=short(48), description=short(180), attributes=FIELDS)),
        behaviors=_array(short(180),0,8), questions=_array(short(150),0,6))


def program_for(world):
    ident = choices(*sorted(world["entities"]))
    subtype = choices(*sorted(world["types"]))
    target = choices(*sorted([*BASE_CLASSES, *world["types"]]))
    step = obj(op=choices(*OPS), side=choices("self","target"), field=short(40), value=short(90))
    return obj(links=_array(obj(subject=ident, predicate=short(48), object=ident),0,24),
        needs=_array(obj(consumer=ident, sources=_array(ident,1,8),
                         delay_days=dict(type="integer",minimum=0,maximum=365000))),
        methods=_array(obj(owner=subtype, name=short(48), target=target,
                           scope=choices("local","remote"),steps=_array(step,1,8)),0,8),
        trial=_array(obj(actor=ident,method=short(48),target=ident),0,12))


def transitions(preview):
    """Offer only existing properties. The model chooses one concrete state transition."""
    fields = {}
    for key, card in preview.read()["entities"].items():
        for field in preview.defaults[card["class_name"]]:
            value = card["components"].get(field)
            if value is not None:
                fields[str(len(fields)+1)] = dict(instance=key, field=field, before=value)
    return fields


def focused_schema(world, fields):
    return obj(links=program_for(world)["properties"]["links"],
               actor=choices(*(k for k,v in world["entities"].items() if v["class_name"] in world["types"])),
               method=short(48), change=choices(*fields,"unknown"), after=short(90))


def compile_transition(preview, fields, selection):
    """A small, typed fallback. Bind a local action once, not three times."""
    out = dict(links=selection["links"], needs=[], methods=[], trial=[])
    if selection["change"] == "unknown":
        return out
    field = fields[selection["change"]]
    actor, target = selection["actor"], field["instance"]
    name = selection["method"]
    state = preview.engine.state
    before = field["before"]
    value = str(before).lower() if isinstance(before,bool) else str(before)
    if selection["after"] == value:
        raise ValueError("unchanged_effect")
    steps = [dict(op=op,side="target",field=field["field"],value=v)
             for op,v in (("require",value),("set",selection["after"]))]
    out["methods"].append(dict(owner=state.entity(actor).class_name, name=name,
        target=state.entity(target).class_name,scope="local",steps=steps))
    out["trial"].append(dict(actor=actor,method=name,target=target))
    return out


AUTHOR = (
    "选一项具体机制，route 从1编号。兼顾角色利益和读者关切，解释舍弃的可能性。保留用户核心前提。"
    "overview 为整合后的公开概述，rules、classes、cards 只列增量。不要将假设推演、传言、计划当成事实。"
    "从 thing 事物、person 人物、place 地点派生类。优先为核心对象建立可复用的子类，base 是父类名。"
    "类给出属性和默认值，个体单独建卡。cards 中 class_name 为已定义类或基础类，id 是实例唯一编号。"
    "行为涉及的地点、资源、行动者、受影响者都要有实例。给每个核心类定义有实际意义的属性。"
    "属性值用字符串，数量用整数字符串，未知用 ?，勿编造确定的时间。补充旧对象只新增属性，勿覆盖。"
    "behaviors 写出可执行行为的条件、作用目标和变化。questions 只列值得进一步深入的具体问题。"
)

INTERPRET = (
    "你负责把作者批准的候选设定转换为世界引擎操作，不执行程序。只返回新增内容。"
    "links 用实例 ID。位于必须指向地点。needs 只记录有确定延迟的物质供应，替代来源放在同一组，无则空数组。"
    "methods 的 owner 是类名，target 是目标类名。scope 为 local 要求双方已在同一地点，remote 不检查位置。"
    "步骤 side=self 操作发起者，target 操作目标。field 只能用对应类已声明的属性名。"
    "require 检查相等，at_least 检查下限，consume 消耗，produce 增加，两者 value 是正整数字符串，set 修改状态。"
    "move 让 self 迁至目标地点，spawn 在目标地点生成同类，field 用 -，value 填幼体名或 -。"
    "relate 和 unlink 以 field 为关系名，value 填 -。trial 用实例 ID 和实际方法名，给出一次最短试演。"
    "没有依据的关系、方法或试演可留空，不能把缺失的供应方换成无关对象。"
)

FOCUSED = (
    "在假设作者所说的外部条件已经满足的试演分支，挑选一项具体、最小的状态变化。"
    "先用 links 登记有依据的空间关系，主体和目标共享地点时各一条，谓词必须写‘位于’。"
    "actor 是发起动作的实例 ID，method 是中文动作名。change 只填 change_options 中受影响的属性编号，"
    "after 写该属性变化后的新值，须与原值不同。不能确定变化就选 unknown。"
)


def evaluate(world, actions):
    if not actions:
        return dict(status="untested", history=[])
    try:
        result = world.trial(actions)
        return dict(status="hypothesis", history=result["history"])
    except ValueError as exc:
        # A failed scenario is a useful research question, not a reason to rewrite prose.
        return dict(status="blocked", reason=str(exc), actions=actions, history=[])


def object_questions(engine, decision, program):
    """Ask about absent inputs; do not invent values or silently substitute objects."""
    questions = []
    instantiated = {name for obj in engine.engine.state.entities.values()
                    for name in engine.lineage(obj.class_name)}
    for row in decision["classes"]:
        name = row["name"]
        if name not in instantiated:
            questions.append(f"{name} 目前只有类定义，在哪个地点或条件下需要它的具体实例？")
    if decision["behaviors"] and not program["methods"] and not program["trial"]:
        questions.append("哪些条件或状态值还需补齐，才能试演这项行为？"+decision["behaviors"][0])
    for method in program["methods"]:
        if not any(action["method"]==method["name"] for action in program["trial"]):
            questions.append(f"{method['owner']} 的 {method['name']} 能由哪个实例对哪个目标试演？")
    return questions


def agenda(packet):
    """Rank unresolved questions using actual object dependencies. No unbounded recursion."""
    world = packet["candidate"]
    done = set(packet["explored"])
    questions = {}
    def put(text, priority, origin):
        text = text.strip()
        if not text or text in done:
            return
        importance = 0
        for key, card in world["entities"].items():
            if card["label"] in text or card["class_name"] in text:
                importance += sum(key in n["sources"] for n in world["needs"])
                importance += sum(key in (r["subject"],r["object"]) for r in world["relations"])
        score = priority + min(importance, 8)
        if text not in questions or score > questions[text]["score"]:
            questions[text] = dict(topic=text,score=score,origin=origin)
    if packet["simulation"]["status"] == "blocked":
        put("哪些前提阻止了这次试演？"+packet["simulation"]["reason"], 25, "trial")
    if packet.get("conditional_trial"):
        put("这次试演假定外部条件满足。哪些条件需要建成独立对象和可检验的属性？", 23, "trial")
    for q in packet["object_questions"]:
        put(q, 14, "objects")
    for q in packet["decision"]["questions"]:
        put(q, 15, "author")
    for q in packet["verification"]["tensions"] + packet["verification"]["unknowns"]:
        put(q, 11, "verifier")
    for key, spec in world["types"].items():
        for field, value in spec["defaults"].items():
            if value is None:
                put(f"{key} 的 {field} 取决于什么条件？", 12, "class")
    for row in packet["backlog"]:
        put(row["topic"], 10, row["origin"])
    put(packet["reader"]["concern"], 6, "reader")
    return sorted(questions.values(), key=lambda x:-x["score"])


class GenesisV2(Genesis):
    """Same project boundaries and model cache protocol. V1 data is never auto-imported."""
    folder = "genesis_v2"
    extra_roles = ("interpreter",)

    def _source(self, version, revisit):
        if revisit:
            prior = self.draft(revisit)
            if prior["parent"] != version:
                raise ValueError("stale_proposal")
            return prior
        if version:
            with self._db() as db:
                source, = db.execute("SELECT source FROM editions WHERE version=?", (version,)).fetchone()
            return self.draft(source)

    def research(self, ident):
        """A research view, never an input to the factual ledger or the writer."""
        result = []
        while ident:
            row = self.draft(ident)
            result.append(dict(id=ident, topic=row["topic"], reference=row.get("reference"),
                conditional_trial=row.get("conditional_trial"), object_questions=row.get("object_questions",[]),
                ideas=row["ideas"], actor=row["actor"],
                reader=row["reader"], verification=row["verification"], simulation=row["simulation"],
                choice={k:row["decision"][k] for k in ("route","rationale","tradeoff","questions","behaviors")}))
            ident = row["source"]
        return result

    def _legacy_note(self, ident):
        """Explicit, read-only research reference within this project's own V1 database."""
        path = (self.project/"runs"/"genesis_v1"/"studio.sqlite").resolve(strict=True)
        if not path.is_relative_to(self.project):
            raise ValueError("legacy_path")
        db = sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)
        try:
            row = db.execute("SELECT packet FROM drafts WHERE id=?", (ident,)).fetchone()
        finally:
            db.close()
        if not row:
            raise KeyError(ident)
        if sha256(row[0].encode()).hexdigest()!=ident:
            raise ValueError("draft_changed")
        packet=json.loads(row[0])
        return dict(source_v1=ident,topic=packet["topic"],ideas=packet["ideas"],
                    choice={k:packet["decision"][k] for k in ("tradeoff","questions","rationale")})

    def propose(self, topic, roles, *, variant="default", revisit=None, reference_v1=None):
        self._project()
        if not isinstance(topic,str) or not topic.strip():
            raise ValueError("missing_topic")
        topic = topic.strip()
        version, setting = self.current()
        prior = self._source(version, revisit)
        if revisit:
            setting = prior["candidate"]
        context = dict(topic=topic, edition=version, basis="draft" if revisit else "edition")
        notes = []
        if prior:
            view = ObjectWorld(self.book,setting).read()
            context.update(overview=setting["overview"], rules=setting["rules"], types=setting["types"],
                entities=view["entities"], relations=view["relations"], methods=setting["methods"], needs=setting["needs"])
            records = self.research(prior["id"])
            # Latest + keyword matches, then recent notes. Do not leak the archive to residents.
            terms = {topic[i:i+2] for i in range(len(topic)-1)}
            def relevance(record):
                text = _encode(record)
                return -sum(t in text for t in terms)
            notes = records[:1] + sorted(records[1:],key=relevance)[:2]
        reference = self._legacy_note(reference_v1) if reference_v1 else None
        if reference:
            notes.append(reference)
        research = dict(context, research_only=notes)
        trace = {}
        def ask(role, instruction, packet, schema, limit=1000):
            key, result = self._ask(roles,role,instruction,packet,schema,limit,variant)
            trace.setdefault(role,[]).append(key)
            return result

        ideas = ask("muse", "接受问题中的虚构前提。围绕当前对象深入探究不同的因果机制。每条命名，"
            "说明特殊构造、行为、依赖、代价及对生活的影响。优先补足研究记录中缺失的条件，"
            "不把已有试演和未采纳想法当作事实。", research, MECHANISMS, 1800)
        if len({r["mechanism"].strip() for r in ideas["routes"]})<2:
            raise ValueError("identical_mechanisms")
        options = dict(context, **ideas)
        resident_task = "试演两个利益对立的当地人。谁获益谁受损？他们各自能做什么？"
        if prior:
            resident_task += ("用两名具体人类居民的职业或社会身份区分立场，各写一件切身得失和一次主动选择。"
                              "物种和环境只能作为他们面对的条件。试演人物仅为设想。")
        actor = ask("actor",resident_task,options,VOICES)
        reader = ask("audience","指出最想读到的场景和最缺乏细节的部分。",options,REACTION)
        check = ask("verifier","找出条件缺口和过度推论，区分自然规律、制度和居民猜测。",options,REVIEW)
        author_in = dict(research, **ideas,actor=actor,reader=reader,verification=check)
        for attempt in range(2):
            raw = ask("author",AUTHOR,author_in,design(len(ideas["routes"])),4600)
            decision, resolutions = resolve_types(setting, raw)
            try:
                draft = describe(setting,decision)
                if not draft["types"]:
                    raise ValueError("missing_class")
                preview = ObjectWorld(self.book,draft)
                break
            except ValueError as exc:
                if attempt:
                    raise
                author_in.update(previous_invalid=decision, correct_structure=str(exc))
        binding = dict(overview=draft["overview"],rules=draft["rules"],types=draft["types"],
                       entities=preview.read()["entities"], relations=draft["relations"],
                       needs=draft["needs"], existing_methods=draft["methods"], behaviors=decision["behaviors"])
        selection = None
        trial_error = None
        try:
            program = ask("interpreter",INTERPRET,binding,program_for(draft),3200)
            candidate, engine = assemble(self.book,setting,decision,program)
        except ValueError as exc:
            fields = transitions(preview)
            if not fields or not any(e["class_name"] in draft["types"] for e in draft["entities"].values()):
                raise
            binding.update(correct_structure=str(exc), change_options=fields)
            selection = ask("interpreter",FOCUSED,binding,focused_schema(draft,fields),1400)
            try:
                program = compile_transition(preview,fields,selection)
                candidate, engine = assemble(self.book,setting,decision,program)
            except ValueError as invalid_trial:
                # This operation was never valid. Keep the model's proposed selection
                # as research evidence, never the uncompiled effects or relationships.
                trial_error = str(invalid_trial)
                program = dict(methods=[],links=[],needs=[],trial=[])
        simulation = (dict(status="blocked", reason=trial_error, history=[]) if trial_error
                      else evaluate(engine,program["trial"]))
        conditional = None
        if selection:
            # Trial-only defaults must never turn into unconditional rules on adoption.
            conditional = dict(selection=selection, assumes_external_conditions=True,
                               original_error=binding["correct_structure"], program=program)
            if trial_error:
                conditional["compile_error"] = trial_error
            program = dict(methods=[],links=[],needs=[],trial=[])
            candidate, engine = assemble(self.book,setting,decision,program)
        packet = dict(parent=version, revisit=revisit, source=prior["id"] if prior else None,
            topic=topic, trace=trace, ideas=ideas, actor=actor, reader=reader, verification=check,
            decision=decision, program=program, candidate=candidate, simulation=simulation,
            explored=[*(prior["explored"] if prior else []), topic],
            backlog=prior["agenda"] if prior else [])
        if conditional:
            packet["conditional_trial"] = conditional
        packet["object_questions"] = object_questions(engine,decision,program)
        packet["agenda"] = agenda(packet)
        if resolutions:
            packet["type_resolutions"] = resolutions
        if reference:
            packet["reference"] = reference
        return self._save(packet)

    def explore(self, ident, roles, *, rounds, variant="default"):
        """Expand only this candidate lineage; manual adoption remains separate."""
        if type(rounds) is not int or rounds<0:
            raise ValueError("bad_round_budget")
        row = self.draft(ident)
        for _ in range(rounds):
            if not row["agenda"]:
                break
            row = self.propose(row["agenda"][0]["topic"],roles,variant=variant,revisit=row["id"])
        return row

    def _rebuild(self, setting, proposal):
        chain = [proposal]
        while chain[-1]["revisit"]:
            parent = self.draft(chain[-1]["revisit"])
            if parent["parent"] != proposal["parent"]:
                raise ValueError("stale_proposal")
            chain.append(parent)
        for row in reversed(chain):
            data = {k:v for k,v in row.items() if k!="id"}
            if sha256(_encode(data).encode()).hexdigest()!=row["id"]:
                raise ValueError("draft_changed")
            if row.get("conditional_trial") and any(row["program"].values()):
                raise ValueError("legacy_conditional_draft")
            setting, _ = assemble(self.book,setting,row["decision"],row["program"])
            if setting != row["candidate"]:
                raise ValueError("candidate_changed")
        return setting
