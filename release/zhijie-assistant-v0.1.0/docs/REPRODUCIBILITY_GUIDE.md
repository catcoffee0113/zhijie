# 织界复现指南

## 目标

公开包的复现目标是让研究者重建协议、状态转移和验收边界。它不提供私有小说正文、模型权重、账号凭据、数据库、运行日志或 GPU 环境。

## L0 离线复现

```powershell
python -I -B -X utf8 scripts\verify_release.py
python -I -B -X utf8 verify.py --v4
python -I -B -X utf8 source\demo_genesis_v4.py
python -I -B -X utf8 repro\run_offline_style_loop.py
python -I -B -X utf8 repro\run_penalty_update.py
python -I -B -X utf8 repro\run_gate_ablation.py
```

L0 不需要网络、GPU、模型或 API。它可以复核文风计数、循环权重、motif 窗口、假 tokenizer bias、门控报告和 Genesis V4 合成流程。

## L1 协议回归

`verify.py --v4` 验证 Genesis V4 和原有工程协议。公开包的 Genesis 演示使用 `SyntheticV4Roles` 与 `_FakeLitMind`，所以结果说明协调器、世界状态、权限视图、补丁和恢复逻辑可运行，不代表真实模型质量。

## L2 真实解码联调

使用者需要自备

- Windows 或 Linux 上的 `llama-server`
- 与 tokenizer 匹配的 Qwen GGUF
- OpenAI-compatible chat/completion endpoint
- 可用 `/tokenize` endpoint
- 固定的 temperature、top_p、min_p、repeat penalty、DRY 和 seed 记录

最小检查顺序是健康检查、`/tokenize`、无 bias completion、带 bias completion、prefix anchor 请求、请求 trace 对账。确认 adapter 没有因参数签名回退而丢弃 `prefix_messages`、`extra_params` 或 `tokenize_bias_fn`。

## L3 长线生产

长线生产必须在私有工作区完成。建议保存每章的 world snapshot、role view、chapter plan、style profile hash、sampling config、gate report、checkpoint、patch ID 和作者确认记录。恢复只能从最近正式提交点重放，不能手填进度字段或把失败草稿写入正式知识库。

## 指标记录模板

每组实验记录模型名称和量化、tokenizer 版本、llama.cpp 版本、GPU、context、seed、采样参数、章节 ID、输入哈希、输出哈希、metrics、gate 报告和是否作者采纳。

将 `human_score`、cliché count、gate acceptance 作为内部诊断。不要把它们写成第三方 AI 检测器分数，也不要从它们推出平台审核结果。
