"""Detached setting snapshots and conditional trials, before the first chapter."""
from copy import deepcopy

from ..production.contracts import CanonicalStateSnapshot
from ..production.narrative import BookFoundation, BookPlan, RollingNarrativeState
from ..production.volume_outline import outline_inputs, segment_ranges
from ..world_interface import WorldInterface


def world_view(book, setting):
    """Only accepted public material belongs here. Never bootstrap from model dialogue."""
    if setting.get("format") == 2:
        from .objects import ObjectWorld
        return ObjectWorld(book, setting)
    snapshot = CanonicalStateSnapshot("genesis", 0, deepcopy(setting["entities"]),
                                      tuple(deepcopy(setting["relations"])), (), ())
    return WorldInterface.from_snapshot(snapshot, setting["overview"], book=book)


def extend(book, previous, draft):
    """An expansion can add definitions. It cannot silently replace earlier cards."""
    world = deepcopy(previous)
    world["overview"] = draft["overview"]
    for rule in draft["rules"]:
        if rule not in world["rules"]:
            world["rules"].append(rule)
    for card in draft["cards"]:
        ident = card["id"]
        if ident in world["entities"]:
            raise ValueError("duplicate_card:" + ident)
        world["entities"][ident] = dict(label=card["label"], kind=card["kind"],
                                        components={"设定":card["description"]})
    for link in draft["links"]:
        if link not in world["relations"]:
            world["relations"].append(link)
    for need in draft["needs"]:
        targets = need["sources"]
        if (need["consumer"] in targets or len(set(targets)) != len(targets)
                or not {need["consumer"], *targets}.issubset(world["entities"])):
            raise ValueError("invalid_dependency")
        if need not in world["needs"]:
            world["needs"].append(need)
    # The existing engine validates object types, relationship endpoints and state.
    world_view(book, world).read()
    return world


def shortage(book, setting, unavailable, *, horizon):
    """Earliest possible shortage by day. OR within a supply group, AND across groups."""
    if type(horizon) is not int or horizon < 0:
        raise ValueError("invalid_horizon")
    branch = world_view(book, setting).fork("hypothesis").read()
    days = {key:0 for key in unavailable}
    if not days or not days.keys() <= branch["entities"].keys():
        raise ValueError("unknown_intervention")
    causes = {}
    # Nonnegative delays. Only an externally affected source can start a cascade.
    changed = True
    while changed:
        changed = False
        for need in setting["needs"]:
            key, sources = need["consumer"], need["sources"]
            if all(source in days for source in sources):
                day = max(days[source] for source in sources) + need["delay_days"]
                if day < days.get(key, horizon + 1):
                    days[key] = day
                    causes[key] = list(sources)
                    changed = True
    return dict(branch=branch["branch"], status="hypothesis", horizon=horizon,
                affected_from_day=days, causes=causes)


def opening(book, setting, *, title, conflict, ending, volumes, growth=()):
    """Adapt a selected setting and editorial targets to the shared planning inputs."""
    interface = world_view(book, setting)
    snapshot = interface.snapshot
    cards = tuple(dict(id=k, **v) for k,v in snapshot.entities.items())
    for arc in growth:
        if snapshot.entities.get(arc["character_id"], {}).get("kind") != "人物":
            raise ValueError("unknown_growth_actor")
    foundation = BookFoundation(title, setting["overview"], tuple(setting["rules"]),
                                ending, conflict, tuple(growth), key_entities=cards)
    plan = BookPlan(title, foundation.world_rules, ending, tuple(volumes)).volume_only()
    expected = 1
    for volume in plan.volumes:
        if volume.start_chapter != expected:
            raise ValueError("volume_gap")
        expected = volume.end_chapter + 1
    if not plan.volumes:
        raise ValueError("missing_volume")
    first = plan.volumes[0]
    rolling = RollingNarrativeState(foundation.to_dict(), first.to_dict(), next_chapter=1)
    payload = {"boundary":{"opening_world":setting["overview"],
                           "relations":list(snapshot.relations), "needs":deepcopy(setting["needs"])}}
    if setting.get("format") == 2:
        payload["boundary"].update(types=deepcopy(setting["types"]), methods=deepcopy(setting["methods"]))
    raw, arcs = outline_inputs(snapshot, payload, foundation.to_dict())
    return {"foundation":foundation, "plan":plan, "snapshot":snapshot,
            "rolling":rolling, "batches":segment_ranges(first),
            "outline_inputs":raw, "growth":arcs}
