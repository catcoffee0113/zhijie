import json
from pathlib import Path

root = Path(r"D:\geminiwork\zhijie")
data = json.loads((root / "visualizer/data/case.json").read_text(encoding="utf-8"))
lines = [
    "# 《巨兽与恒温带》章节阅读入口",
    "",
    "> 结构化导出共 90 章，293,170 字。点击章节标题即可在 GitHub 中直接阅读正文。",
    "",
    "| 章 | 标题 | 字数 | 阅读 |",
    "|---:|---|---:|---|",
]
for chapter in data["chapters"]:
    lines.append(
        f"| {chapter['number']:02d} | {chapter['title']} | {chapter['chars']:,} | "
        f"[打开正文](chapters/ch_{chapter['number']:03d}.txt) |"
    )
lines += [
    "",
    "## 补充文件",
    "",
    "当前公开目录还保留两个未纳入结构化 90 章导出的补充文件",
    "",
    "- [ch_091.txt](chapters/ch_091.txt)",
    "- [ch_092.txt](chapters/ch_092.txt)",
    "",
    "[返回作品说明](README.md) · [打开织界可视化软件](../../visualizer/README.md)",
]
out = root / "book/giant-and-thermal-belt/INDEX.md"
out.write_text("\n".join(lines) + "\n", encoding="utf-8")
print(f"wrote {len(data['chapters'])} chapter links to {out}")
