"""Explicit translation between planning data, opening facts and production state."""
from copy import deepcopy
from hashlib import sha256
from ..timeline197 import Change, Memory


def person_id(name):
    return name if name.isidentifier() else "person_" + sha256(
        f"person:{name}:0".encode()).hexdigest()[:12]


def normalize(foundation):
    f = deepcopy(foundation)
    cast = {row["character"]: row for row in f.get("initial_cast", [])}
    for link in f.get("protagonist_links", []):
        cast.setdefault(link["character"], link)
    f["key_entities"] = [dict(id=person_id(name), label=name, kind="人物", role=row.get("role",""))
                         for name, row in cast.items()]
    seen_labels = set(cast)
    seen_ids = {row["id"] for row in f["key_entities"]}
    for sid, srow in (f.get("staged_entities") or {}).items():
        if isinstance(srow, dict) and srow.get("kind") == "人物":
            slabel = str(srow.get("label", "")).strip()
            if slabel and str(sid) not in seen_ids and slabel not in seen_labels:
                f["key_entities"].append(
                    dict(id=str(sid), label=slabel, kind="人物", role=str(srow.get("role", "")))
                )
                seen_ids.add(str(sid))
                seen_labels.add(slabel)
    for row in f.get("character_growth", []):
        if row.get("character"):
            row["character_id"] = person_id(row["character"])
    f["foreshadowing"] = [row if isinstance(row, dict) else {"content":row}
                           for row in f.get("foreshadowing", ())]
    return f


def deepen(old, new):
    # A world meeting has no authority to reset production progress or rewrite the ending.
    result = deepcopy(old)
    for key in ("version", "world_overview", "resource_system", "author_rationale"):
        if new.get(key):
            result[key] = new[key]
    for key in ("world_foundation", "starting_humanities"):
        result[key] = {**old.get(key, {}), **new.get(key, {})}
    for key, ident in (("world_conflicts","conflict_id"),("world_axes","axis"),
                       ("core_mechanisms","mechanism_id"),("institutions","name"),
                       ("initial_cast","character"),("protagonist_links","character"),
                       ("reveal_plan","stage")):
        rows = {row[ident]:row for row in old.get(key, ())}
        rows.update({row[ident]:row for row in new.get(key, ())})
        result[key] = list(rows.values())
    for key in ("world_rules","known_unknowns","expansion_triggers","foreshadowing"):
        values = list(result.get(key, ()))
        for row in new.get(key, ()):
            if row not in values:
                values.append(row)
        result[key] = values
    return normalize(result)


def seed_records(packet):
    cards = packet["entity_cards"]
    people = tuple(i for i,c in cards.items() if c["kind"] == "人物")
    def audience(members):
        return people if "*" in members else tuple(members)
    changes = []
    for ident, card in cards.items():
        viewers = audience(card.get("audience", ["*"]))
        changes.append(Change(ident,card["kind"],card["label"],"entity",viewers))
        for k,v in card.get("components",{}).items():
            allowed = audience(card.get("component_audience",{}).get(k, viewers))
            changes.append(Change(ident,k,v,audience=allowed))
    for r in packet.get("initial_relations", ()):
        changes.append(Change(r["subject"],r["key"],r["target"],"relation",
                              audience(r.get("audience", ["*"]))))
    memories = [Memory(**dict(m,learned=0)) for m in packet.get("initial_memories", ())]
    return changes, memories


def project_current(kb, packet, head):
    """Project the current world and reapply actor visibility instead of making all facts public."""
    world, viewers = kb.world_and_actors(chapter=head)
    cards = packet["entity_cards"]
    public_edges = {(r["subject"],r["key"],r["target"]) for r in packet["initial_relations"]
                    if "*" in r.get("audience", ["*"])}
    for i,row in world["entities"].items():
        original = cards.get(i, {})
        visible = {a:p["entities"][i] for a,p in viewers.items() if i in p["entities"]}
        public = "*" in original.get("audience", ["*"] if original else [])
        components = {k:v["value"] for k,v in row["components"].items()}
        policy = {}
        for key, value in components.items():
            audience = [a for a,c in visible.items()
                        if key in c["components"] and c["components"][key]["value"] == value]
            was_public = "*" in original.get("component_audience",{}).get(key,["*"])
            if (public and was_public and row["components"][key]["as_of"] == 0
                    and original.get("components",{}).get(key) == value):
                audience = ["*"]
            policy[key] = audience or ["@world"]
        cards[i] = dict(row, id=i, components=components,
                        audience=["*"] if public else list(visible) or ["@world"],
                        component_audience=policy)
    def edge(r):
        return r["subject"], r["key"], r["target"]
    allowed = {}
    for actor, view in viewers.items():
        for r in view["relations"]:
            allowed.setdefault(edge(r), []).append(actor)
    packet["initial_relations"] = [
        dict(r, audience=["*"] if edge(r) in public_edges and not r["as_of"]
             else allowed.get(edge(r), ["@world"])) for r in world["relations"]]
    packet["initial_memories"] = [m for p in viewers.values() for m in p["memories"]]
