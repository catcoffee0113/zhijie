from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REF = Path(r"C:\Users\coffee\.gemini\antigravity\brain\ec1b414a-e293-4089-b946-e12f4ca1b976\browser_sandbox\references")
BOOK = ROOT / "book" / "giant-and-thermal-belt"
OUT = ROOT / "visualizer" / "data" / "case.json"

source = json.loads((REF / "fanqie_all_chapters.json").read_text(encoding="utf-8"))
chapters = []
for item in source["chapters"]:
    body = " ".join(item.get("body", "").split())
    chapters.append(
        {
            "number": item["number"],
            "title": item["title"],
            "chars": item.get("pure_chars", len(body)),
            "excerpt": body[:180] + ("…" if len(body) > 180 else ""),
            "file": f"../../book/giant-and-thermal-belt/chapters/ch_{item['number']:03d}.txt",
        }
    )

payload = {
    "book": {
        "title": source.get("book_title", "巨兽与恒温带"),
        "structuredChapterCount": source.get("chapter_count", len(chapters)),
        "structuredChars": source.get("total_pure_chars", 0),
        "chapterFilesPresent": 92,
        "supplementalChapters": [91, 92],
        "description": "恒温带、迁徙巨兽与前哨站生态异常构成的长线世界。",
    },
    "world": [
        {"name": "恒温带", "kind": "世界规则", "detail": "半透明结构，温度稳定在 37°C 上下"},
        {"name": "超流体", "kind": "物质设定", "detail": "巨兽囊胞中的特殊介质，维持热平衡"},
        {"name": "孢子云", "kind": "风险条件", "detail": "热浪激发后扩散，形成生态扰动"},
        {"name": "游春兽", "kind": "生态实体", "detail": "迁徙路径改变热通量与前哨站配给"},
        {"name": "沈青澄", "kind": "角色", "detail": "使用宽频次声波校准仪追踪热通量异常"},
        {"name": "千裂峡前哨站", "kind": "地点", "detail": "数据精度直接影响补给与生存条件"},
    ],
    "timeline": [
        {"stage": "world_operation", "event": "decision_adopted", "label": "世界操作决策采纳"},
        {"stage": "society_operation", "event": "decision_adopted", "label": "社会规则决策采纳"},
        {"stage": "sub_issue", "event": "decision_adopted", "label": "子议题完成"},
        {"stage": "characters_direction", "event": "decision_adopted", "label": "角色方向采纳"},
        {"stage": "opening_region", "event": "decision_adopted", "label": "开篇区域采纳"},
        {"stage": "compile_opening", "event": "reply_saved", "label": "开篇编译结果保存"},
        {"stage": "adopt_opening", "event": "world_effective", "label": "开篇写入正式世界"},
        {"stage": "world_deepening", "event": "world_effective", "label": "世界继续深化"},
    ],
    "system": {
        "demo": "Genesis V4 Offline Synthetic Demo",
        "events": 62,
        "formalCommits": [1, 2, 3],
        "volumeOutline": "v1 · 8 chapters · batches 1-6 and 7-8",
        "principles": ["作者决策可追踪", "世界事实可回滚", "角色知情范围隔离", "章节状态可恢复"],
    },
    "chapters": chapters,
}

OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"wrote {OUT} with {len(chapters)} structured chapters")
