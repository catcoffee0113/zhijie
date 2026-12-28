"""Per-run creative variation for MuseMind. No story facts or model calls here."""
from hashlib import sha256
import json
from pathlib import Path
import secrets


def load_muse_seed(run_dir):
    """Called under the production runner's single-worker lock, before reading."""
    root = Path(run_dir)
    path = root / "muse_profile.json"
    if path.exists():
        data = json.loads(path.read_text(encoding="utf8"))
        seed = data.get("seed")
        if data.get("version") != 1 or type(seed) is not int or not 0 <= seed < 2**63:
            raise ValueError("invalid_muse_profile")
        return seed
    # Runs created before this feature must remain replayable, even after a restart.
    if any((root / item).exists() for item in (
        "muse_candidates.json", "book_foundation.json", "book_plan.json",
        "volume_rolling/rolling_state.json", "source_reading/reading_state.json",
        "runtime/calls.jsonl",
    )):
        return None
    seed = secrets.randbits(63)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"version": 1, "seed": seed}), encoding="utf8")
    tmp.replace(path)
    return seed


# Open questions, not required plot lines. Never inject names from previous books.
_ANGLES = (
    "什么长期被当作背景的细节，换个使用方法会改变双方的强弱？",
    "若一次成功损害了最想保护的关系，谁会主动改变目标？",
    "谁最不愿意看见眼前的难题得到解决？他为何有充分的理由？",
    "一项看似有利的条件，会在什么情况下成为不可转嫁的负担？",
    "两人对同一个承诺的理解有什么不同？何时才会暴露？",
    "如果某条规律只有当事人能观察到，旁人会怎样验证或利用它？",
    "谁能从一个被忽视的例外中推导出新办法，又会付出什么？",
    "若一名配角先达成了自己的愿望，会怎样改变主角面对的问题？",
)


def route_prompt(seed, volume_start=None):
    book = volume_start is None
    scope = "全书" if book else f"第{volume_start}章开始的本卷"
    angles = sorted(_ANGLES, key=lambda s: sha256(f"{seed}/{scope}/{s}".encode()).digest())
    boundary = (
        "从原作尚未解释的现象提出一种可验证的机制假说，另给一种不靠新增机制的解释。"
        "两种解释应导向不同的终局。原作已有超常现象时可大胆推演其能力、边界与反作用，"
        "现实题材可探索制度、关系或信息差，不必引入超能力。"
        if book else
        "沿用作者选定的全书方向和本卷目标。围绕尚未兑现的伏笔或前卷代价，"
        "设计不同的行动和卷末局势。未选的全书候选不算背景事实，不重开全书冲突。"
    )
    return (
        f"你是MuseMind，为{scope}提出三条互斥的创作候选，不写正文。"
        "立足已知事实、读者期待和人物意愿。每条改变冲突成因、人物选择和长期后果，"
        "不能只换人名或地点。" + boundary +
        "以下问题任选作启发，也可另辟方向：" + "".join(angles[:2]) +
        "每条用独立route_id，premise写谁因何做什么，novelty写独特因果，risks写失败代价，"
        "world_impact写持续影响。每条只设计一个关键creative_assets条目，三条不共用同一资产。"
        "kind可用人物、地点、势力、道具、功法、技能、规则、事件或伏笔。"
        "用name、purpose、dependencies、constraints、introduction_hint分别说明名称、作用、"
        "触发条件、限制与代价、首次铺垫。新设定仅为提议，不得改写过去或冒充已确认事实。"
        "字段用短句，只返回完整JSON。\n"
    )


def volume_options(client, rows):
    """Carry the causal details into AuthorMind without forwarding all Muse text."""
    if getattr(client, "muse_seed", None) is None:
        return [row.get("premise", "") for row in rows]
    return [
        dict(route_id=row.get("route_id"), premise=row.get("premise"), novelty=row.get("novelty"),
             risks=row.get("risks", ())[:2], world_impact=row.get("world_impact"),
             creative_assets=row.get("creative_assets", ())[:1])
        for row in rows
    ]
