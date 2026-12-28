"""Project-local types and declarative methods on the round-196 engine.

Only trial branches expose dispatch. No arbitrary Python, file or ledger operations.
"""
from copy import deepcopy
import json

from ..production.contracts import CanonicalStateSnapshot
from ..world196 import BASE_CLASSES, Evidence, WorldEngine
from ..world_interface import _packet

OPS = ("require", "at_least", "consume", "produce", "set", "move", "relate", "unlink", "spawn")


def scalar(text):
    """Numbers are exact integer units. A question mark means unknown, never zero."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("expected_scalar_text")
    if text in ("?", "未知"):
        return None
    if text in ("true", "false"):
        return text == "true"
    if text.lstrip("-").isdecimal() and not text.startswith("--"):
        return int(text)
    return text


def attributes(items):
    result = {}
    for item in items:
        name = item["name"]
        if name in result or name == "设定":
            raise ValueError("duplicate_attribute:" + name)
        result[name] = scalar(item["value"])
    return result


def merge_fields(target, additions):
    for key, value in additions.items():
        old = target.get(key)
        if old is not None and (type(old) != type(value) or old != value):
            raise ValueError("conflicting_attribute:" + key)
        target[key] = value


def resolve_types(previous, decision):
    """The declared parent chain determines kind, not a second guess on the instance."""
    result = deepcopy(decision)
    changes = []
    parents = {k:v["base"] for k,v in previous.get("types",{}).items()}
    declared = set(parents) | {row["name"] for row in result["classes"]}
    for row in result["classes"]:
        base = row["base"]
        if base not in declared and base not in BASE_CLASSES and base.lower() in BASE_CLASSES:
            changes.append(dict(name=row["name"], field="base", old=base, new=base.lower()))
            row["base"] = base.lower()
        parents[row["name"]] = row["base"]
    for card in result["cards"]:
        if card["id"] in previous["entities"]:
            continue  # An existing identity still has to match exactly.
        name = card["class_name"]
        if name not in declared and name not in BASE_CLASSES and name.lower() in BASE_CLASSES:
            changes.append(dict(name=card["id"], field="class_name", old=name, new=name.lower()))
            name = card["class_name"] = name.lower()
        seen = set()
        while name in parents and name not in seen:
            seen.add(name)
            name = parents[name]
        if name in BASE_CLASSES and BASE_CLASSES[name] != card["kind"]:
            changes.append(dict(name=card["id"], field="kind", old=card["kind"], new=BASE_CLASSES[name]))
            card["kind"] = BASE_CLASSES[name]
    return result, changes


def describe(previous, author):
    """Add types before compiling references. Existing values cannot be overwritten."""
    world = deepcopy(previous)
    world["format"] = 2
    world["overview"] = author["overview"]
    world["rules"] = list(dict.fromkeys(world["rules"] + author["rules"]))
    types = world.setdefault("types", {})
    world.setdefault("methods", [])
    for row in author["classes"]:
        name = row["name"]
        if name in BASE_CLASSES:
            raise ValueError("reserved_class:" + name)
        spec = types.setdefault(name, dict(base=row["base"], defaults={}))
        if spec["base"] != row["base"]:
            raise ValueError("class_parent_changed:" + name)
        merge_fields(spec["defaults"], attributes(row["attributes"]))
    for row in author["cards"]:
        key = row["id"]
        ent = world["entities"].setdefault(key, dict(label=row["label"], kind=row["kind"],
            class_name=row["class_name"], components={"设定":row["description"]}))
        if any(row[k] != ent[k] for k in ("label", "kind", "class_name")):
            raise ValueError("identity_changed:" + key)
        additions = attributes(row["attributes"])
        merge_fields(ent["components"], additions)
        # Instance-only properties are optional slots. Never copy the instance's
        # concrete value into another object or override an inherited default.
        cls = row["class_name"]
        if cls in types:
            inherited = set()
            while cls in types and cls not in inherited:
                inherited.add(cls)
                cls = types[cls]["base"]
            for attr in additions:
                if not any(attr in types[k]["defaults"] for k in inherited):
                    types[row["class_name"]]["defaults"][attr] = None
    if not world["entities"]:
        raise ValueError("missing_instances")
    return world


def assemble(book, previous, author, program):
    world = describe(previous, author)
    for field, key in (("methods","methods"), ("relations","links"), ("needs","needs")):
        for item in program[key]:
            if item not in world[field]:
                world[field].append(deepcopy(item))
    for need in world["needs"]:
        sources = set(need["sources"])
        if (need["consumer"] in sources or len(sources) != len(need["sources"])
                or not {need["consumer"], *sources}.issubset(world["entities"])):
            raise ValueError("invalid_dependency")
    return world, ObjectWorld(book, world)


def _evidence(book, payload):
    # A branch-local instruction record, never a quotation from a published chapter.
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, allow_nan=False)
    return Evidence.from_text(book, 1, 0, raw, raw)


class ObjectWorld:
    """Materialize an isolated branch, preserving classes that the prose adapter flattens."""
    branch = "genesis"

    def __init__(self, book, setting):
        self.book = book
        self.engine = engine = WorldEngine(book)
        self.defaults = {name:{} for name in BASE_CLASSES}
        self.handlers = {}
        pending = dict(setting["types"])
        while pending:
            ready = [name for name, row in pending.items() if row["base"] in self.defaults]
            if not ready:
                raise ValueError("unknown_or_cyclic_base:" + ",".join(pending))
            for name in ready:
                row = pending.pop(name)
                base = row["base"]
                self.defaults[name] = {**self.defaults[base], **row["defaults"]}
                engine.define_class(name, base, components=tuple(row["defaults"]))
        for method in setting["methods"]:
            self._register(deepcopy(method))
        tx = engine.begin((0,0), _evidence(book, setting), "genesis_definition")
        cards = deepcopy(setting["entities"])
        for ident, card in cards.items():
            name = card["class_name"]
            if engine.factory.kind(name) != card["kind"]:
                raise ValueError("wrong_class_kind:" + ident)
            card["components"] = {**self.defaults[name], **card["components"]}
            tx.create(ident, card["label"], name, components=card["components"])
        for link in setting["relations"]:
            tx.relate(link["subject"], link["predicate"], link["object"])
        tx.commit()
        self.snapshot = CanonicalStateSnapshot("genesis", 0, cards, tuple(deepcopy(setting["relations"])), (), ())

    def _register(self, method):
        owner, target = method["owner"], method["target"]
        if owner in BASE_CLASSES or owner not in self.defaults or target not in self.defaults:
            raise ValueError("unknown_or_base_owner:" + owner + "/" + target)
        key = (owner, method["name"])
        if key in self.handlers or not method["steps"]:
            raise ValueError("duplicate_or_empty_method:" + method["name"])
        if all(step["op"] in ("require","at_least") for step in method["steps"]):
            raise ValueError("missing_effect:" + method["name"])
        for step in method["steps"]:
            op, side, field = step["op"], step["side"], step["field"]
            if op not in OPS or side not in ("self","target"):
                raise ValueError("unknown_operation:" + op)
            kind = owner if side == "self" else target
            if op in ("move","spawn"):
                if side != "self" or self.engine.factory.kind(target) != "地点":
                    raise ValueError("destination_required")
            elif op not in ("relate","unlink") and field not in self.defaults[kind]:
                raise ValueError("undeclared_field:" + kind + "." + field)
            if op in ("consume","produce","at_least"):
                amount = scalar(step["value"])
                if type(amount) is not int or amount < (0 if op=="at_least" else 1):
                    raise ValueError("invalid_amount")
        self.handlers[key] = method

    def lineage(self, name):
        while name:
            yield name
            name = self.engine.factory.resolve(name).base

    def read(self, observer=None):
        view = _packet(self.engine, branch=self.branch, observer=observer)
        for card in view["entities"].values():
            parents = set(self.lineage(card["class_name"]))
            card["methods"] = sorted({name for owner,name in self.handlers if owner in parents})
        return view

    def fork(self, branch="hypothesis"):
        if not isinstance(branch,str) or not branch.strip():
            raise ValueError("invalid_branch")
        child = object.__new__(ObjectWorld)
        child.book, child.branch = self.book, branch
        child.snapshot = deepcopy(self.snapshot)
        child.engine = self.engine.branch()
        child.defaults, child.handlers = deepcopy(self.defaults), deepcopy(self.handlers)
        return child

    def _execute(self, actor, name, target):
        engine = self.engine
        state = engine.state
        source, dest = state.entity(actor), state.entity(target)
        method = next((self.handlers[c,name] for c in self.lineage(source.class_name)
                       if (c,name) in self.handlers), None)
        if not method or method["target"] not in self.lineage(dest.class_name):
            raise ValueError("method_not_allowed:" + name)
        if method["scope"] == "local":
            here = state.location(actor)
            if not here or here != state.location(target):
                raise ValueError("different_location")
        elif method["scope"] != "remote":
            raise ValueError("unknown_scope")
        event = dict(actor=actor, target=target, method=method)
        tx = engine.begin((0, state.version), _evidence(self.book, event), name)
        values = {}
        changes = []
        for i, step in enumerate(method["steps"]):
            op, field, value = step["op"], step["field"], scalar(step["value"])
            a,b = (actor,target) if step["side"]=="self" else (target,actor)
            old = values.get((a,field),state.entity(a).component(field))
            if type(old) is str and op in ("set","require") and value is not None:
                value = step["value"]  # Keep enumeration labels in their original scalar type.
            if op in ("require","at_least","consume","produce","set"):
                if op in ("consume","produce","at_least") and type(old) is not int:
                    raise ValueError("unknown_quantity:" + field)
                if op == "require":
                    if old is None or type(old)!=type(value) or old != value:
                        raise ValueError("precondition:" + field)
                    continue
                if op == "at_least":
                    if old < value:
                        raise ValueError("below_threshold:" + field)
                    continue
                new = value if op=="set" else old + (value if op=="produce" else -value)
                if op=="consume" and new < 0:
                    raise ValueError("insufficient:" + field)
                if new is None or (old is not None and type(new)!=type(old)):
                    raise ValueError("wrong_value_type:" + field)
                tx.set_component(a, field, new, expected=old)
                values[a,field] = new
                changes.append(dict(id=a, field=field, before=old, after=new))
            elif op=="move":
                origin = state.location(a)
                tx.move(a, origin, b)
                changes.append(dict(id=a, field="位于", before=origin, after=b))
            elif op=="spawn":
                ident = f"{a}:child:{state.version}:{i}"
                tx.create(ident, step["value"], source.class_name, components=self.defaults[source.class_name])
                tx.relate(ident,"位于",b)
                changes.append(dict(created=ident, location=b))
            else:
                (tx.relate if op=="relate" else tx.end_relation)(a,field,b)
                changes.append(dict(subject=a, predicate=field, object=b, op=op))
        tx.commit()
        return changes

    def trial(self, actions):
        """The whole sequence is disposable, including successes before a failed step."""
        child = self.fork()
        history = []
        for step in actions:
            changes = child._execute(step["actor"], step["method"], step["target"])
            history.append(dict(action=dict(step), changes=changes))
        return dict(status="hypothesis", history=history, state=child.read())
