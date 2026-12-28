# 可复现研究入口

这里提供公开发布包的脱敏、离线研究协议。所有脚本默认只读本目录中的合成文本，不访问网络，不启动模型，不读取作者项目，不写入仓库之外的状态。

## 快速运行

```powershell
python -I -B -X utf8 repro\run_offline_style_loop.py
python -I -B -X utf8 repro\run_penalty_update.py
python -I -B -X utf8 repro\run_gate_ablation.py
```

也可以通过 CLI 运行

```powershell
python -I -B -X utf8 zhijie_cli.py repro-run
python -I -B -X utf8 zhijie_cli.py ablation-run
```

## 这些实验验证什么

- `run_offline_style_loop.py` 验证术语预算、章节分数、惩罚权重衰减、12 章窗口和 DPO 样本资格判断的状态形状。
- `run_penalty_update.py` 用假 token ID 验证保护词、在线惩罚、motif 冷却和 retired term 的偏置合成。
- `run_gate_ablation.py` 验证原文与候选段的事实字面量、数字、对白数量、长度、元说明和现代词泄漏门控。

这些脚本是可公开复核的协议替身。生产环境的 `online_style.py` 还包括真实世界词保护、当前角色屏蔽、阶段性 soft ban、`llama-server /tokenize` 和运行时参数适配。发布包没有假装携带私有生产运行时。

## 复现分层

| 层级 | 需要 | 能验证 | 不能推出 |
| --- | --- | --- | --- |
| L0 | Python 标准库 | 状态更新、门控、偏置形状、Genesis 合成演示 | 模型质量 |
| L1 | 发布包测试 | 创世、世界状态、角色知情隔离、恢复协议 | 文风偏好是否被真实读者认可 |
| L2 | `llama-server`、Qwen GGUF、可用 `/tokenize` | 真实解码偏置和 Writer 接口 | 跨模型稳定收益 |
| L3 | 作者私有数据、GPU、作者确认 | 长线生产和实际作品评审 | 平台审核、推荐、签约或第三方检测结论 |

## 文件契约

- `fixtures/` 只存合成章节和假 token map。
- `schemas/style_state.schema.json` 描述在线状态文件。
- `schemas/gate_report.schema.json` 描述门控报告。
- `schemas/dpo_pair.schema.json` 描述偏好样本行。
- `run_offline_style_loop.py --output result.json` 可以把实验结果保存为审计材料。

DPO JSONL 只是偏好数据收集格式。当前公开代码没有执行 LoRA、DPO 或 Control Vector 训练，也没有把样本自动回灌为模型权重。
