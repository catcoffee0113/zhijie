# 实验矩阵

| 编号 | 实验 | 依赖 | 主要输出 | 证据边界 |
| --- | --- | --- | --- | --- |
| A1 | `run_offline_style_loop.py` | Python 标准库 | counts、human_score、weights、history、motif window | 规则协议，不是 AI 检测器 |
| A2 | `run_penalty_update.py` | Python 标准库 | token bias map、protected/reason | 假 token ID，不代表真实 tokenizer |
| A3 | `run_gate_ablation.py` | Python 标准库 | accepted、violations、length ratio | 结构安全门，不代表语义质量 |
| A4 | `source/demo_genesis_v4.py` | Python 标准库 | Genesis V4 阶段、世界版本、章节请求、补丁 | 合成角色替身，不代表真实模型 |
| B1 | `train_litmind.py --smoke`（包外源码） | PyTorch | checkpoint、loss history | LitMind 推演头训练，不是文风训练 |
| C1 | `zhijie_deai.py fix`（包外源码） | 本地 llama-server、Qwen Writer | 局部候选、门控报告 | 结果受模型、tokenizer、配置影响 |
| C2 | LLaMA-Factory Qwen LoRA 配置（包外） | GPU、权重、数据、训练栈 | adapter/checkpoint | 当前仓库没有统一公开训练闭环 |

## 建议对照组

真实模型实验至少固定同一章节、同一角色视图、同一随机种子和同一采样配置，比较以下组别

1. baseline，不挂在线惩罚。
2. 只挂固定 cliché penalty。
3. 加入 motif cooldown。
4. 加入正向 style anchor prefix。
5. 加入局部 humanizer 候选。
6. 加入 deterministic gate，失败回滚原文。
7. 完整闭环，章节提交后保存 history，并将合格候选记录为 DPO JSONL。

每组报告至少包含

- 字数、对白比例、段落均值
- cliché counts、simile count、`不是……而是` count、破折号 count
- 跨章 motif document frequency
- protected literal violations
- candidate length ratio、dialogue count changes
- gate rejection rate
- DPO pair count
- 模型、量化、tokenizer、llama.cpp 版本和采样参数

## 生产路径要求

真实解码实验必须由使用者自备 `llama-server`、Qwen GGUF、`/tokenize` 和 OpenAI-compatible completion/chat endpoint。发布包不携带模型权重，不提供账号密钥，不默认联网。

生产代码对 `logit_bias` 使用有限负偏置。它不是 `-inf` 黑名单。多 token 短语如果包含高频功能字或标点，会跳过危险的单字惩罚，避免误伤普通语言。角色名、功能字、标点、世界核心术语和当前场景必要词必须先保护。
