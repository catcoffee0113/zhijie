"""Project routing. Creative meetings never open a production response cache."""
import json
import os
from pathlib import Path
import time


def project_mode(project, data):
    """Older workbench projects have no explicit mode. Never infer it from the title."""
    if "creation_mode" in data:
        mode = data["creation_mode"]
        return mode if mode in ("original", "continuation") else "unknown"
    if data.get("imported") or data.get("source") or (project / "volume1_source.txt").is_file():
        return "continuation"
    return "original"


def supports_sister_run(project, data):
    # This production reader still understands only the sister-swap source format.
    return (project_mode(project, data) == "continuation"
            and "与妹妹换身" in str(data.get("name", ""))
            and (project / "volume1_source.txt").is_file())


def continuation_root(project):
    for name in ("canonical_world_to_continuation_v3_reader_fix", "canonical_world_to_continuation_v2"):
        candidate = project / "runs" / name
        if candidate.is_dir():
            return candidate
    return project / "runs" / "canonical_volume_rolling"


def continuation_env(project, data):
    if not supports_sister_run(project, data):
        raise ValueError("此入口仅支持已导入原文的《与妹妹换身》续写项目。")
    project = project.resolve()
    return dict(os.environ, ZHIJIE_PROJECT_DIR=str(project),
                ZHIJIE_RUN_DIR=str(continuation_root(project)),
                ZHIJIE_SOURCE=str(project / "volume1_source.txt"))


def meeting_prompt(mode, world, topic):
    if mode == "original":
        task = ("参加原创世界构思会议。从用户的创意出发，提出不同的底层机制，"
                "并说明成立条件与代价。按题材选择生态、食物、风俗、职业或人物利益，"
                "推演一项设定怎样改变生活。尊重作者已确定的设定，允许留下空白。")
    elif mode == "continuation":
        task = ("参加续写会议。沿用原作和本项目核对项，从未解线索、角色选择或既有规则的"
                "后果提出新可能。区分原文事实与假说，不改写人物身份、亲属关系、历史和权限。"
                "资料不足时说明不确定之处，不凭空增加解决冲突的能力。")
    else:
        raise ValueError("无法识别项目创作模式。")
    context = {k: world[k] for k in ("worldview", "main_conflict", "rules", "corrections") if k in world}
    # Original projects may already have a Genesis V3 brief or adopted
    # foundation.  The meeting can see those project-local contracts, while
    # continuation meetings keep their existing source-only context.
    if mode == "original":
        project_root = Path(world.get("__project_root", "")) if world.get("__project_root") else None
        if project_root and project_root.is_dir():
            v3 = project_root / "runs" / "genesis_v3"
            for name in ("creation_brief.json", "foundation.json"):
                path = v3 / name
                if path.exists():
                    try:
                        value = json.loads(path.read_text(encoding="utf-8"))
                        context["genesis_v3_" + name[:-5]] = value
                        if name == "foundation.json":
                            for target, key in (("worldview","world_overview"),("rules","world_rules"),
                                                ("main_conflict","main_conflict")):
                                if value.get(key):
                                    context[target] = value[key]
                    except Exception:
                        pass
    return ("你是 MuseMind。" + task + "仅提供候选，不写入世界事实。用中文回答。\n"
            "本项目资料\n" + json.dumps(context, ensure_ascii=False) + "\n用户议题\n" + topic)


def discuss(project: Path, topic: str):
    """Use the project captured at send time, even if the user switches windows."""
    from multimind.long205.runtime import Roles, SingleSlot, configuration
    data = json.loads((project / "project.json").read_text("utf-8-sig"))
    path = project / "world.json"
    world = json.loads(path.read_text("utf-8-sig")) if path.exists() else {}
    world["__project_root"] = str(project)
    mode = project_mode(project, data)
    prompt = meeting_prompt(mode, world, topic)
    folder = project / "meetings" / mode / "runtime"
    folder.mkdir(parents=True, exist_ok=True)
    spec = configuration(layers=28, context=32768)
    # Meeting-only profiles. Production sampling comes from the frozen run configuration.
    spec.update(temperature=1.0 if mode == "original" else .86, seed=time.time_ns() & 0x7fffffff)
    slot = SingleSlot(folder, spec)
    try:
        roles = Roles(folder, spec, slot)
        schema = {"type": "object", "properties": {"answer": {"type": "string"}},
                  "required": ["answer"], "additionalProperties": False}
        answer = roles.ask("muse", f"meeting.{mode}.{time.time_ns()}", prompt, schema, 1800)
        return answer["answer"]
    finally:
        slot.release()
