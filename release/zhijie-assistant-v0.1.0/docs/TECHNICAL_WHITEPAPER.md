# 织界技术白皮书摘要

## 摘要

织界是一个面向长线网文创作的可恢复状态系统。它把 Genesis 创世、世界定义、角色知情视图、卷级章纲、章节生产、文风控制、事实绑定和恢复协议拆成可审计状态。单卡路线通过模型槽位串行调度、状态外置和上下文裁剪，让 4B 辅助角色与 9B 作者角色可以在 8GB 级显存环境中协作。

公开包提供脱敏源码、合成演示、离线文风实验、输入输出契约和真实模型接入边界。它不把协议测试写成文学质量，也不把 DPO JSONL 写成已完成训练。

## 系统分层

```text
Genesis 议题与作者决策
        ↓
Binder 世界定义 / ObjectWorld 局部试演
        ↓
KB + UnifiedWorldInterface + 角色授权视图
        ↓
Muse → Actor → Author → Writer → Reader/LitMind → Binder
        ↓
事务提交、压缩、checkpoint、未来世界请求
        ↓
下一章 narrative slice 与场景文风路由
```

Genesis 候选区和正式世界基线分离。只有显式 adopt 才会建立 T0。未来人物和规则先进入 staged entities，满足章节证据后才进入 active definition。`definition_version`、`committed_chapter` 和 `story_clock` 是不同状态，不能混成一个版本号。

## 单卡执行

单卡路线把模型切换视为调度问题。辅助任务与作者任务按阶段加载和释放，阶段之间只传 JSON、文本包和状态引用。知识库持久化世界定义、角色认知、章节事实、时间线、未来请求、版本和幂等补丁。恢复的是正式状态与待提交 bundle，不是凭空恢复模型响应。

一个生产章节的概念序列如下

```text
MuseMind 创意候选
  → AuthorMind 选角与初步计划
  → ActorMind 按角色授权视图给出行动建议
  → AuthorMind 生成最终 ChapterPlan
  → LitMind/ObjectWorld 前检
  → WriterMind 写完整章
  → ReaderMind/LitMind 后检
  → Binder 从正文证据绑定事实
  → 压缩与 WorldEngine 原子提交
```

Writer 没有自授事实权限。Binder 需要从正文提取 quote、offset、audience 和 epistemic 证据，协调器在提交边界封存 observed 到 committed。

## 文风控制创新

### 文风档案与场景路由

StyleProfile 把表达层特征和世界事实分开。场景路由只发送适合当前场景的 traits、pacing、对白比例和有界样例。样本文本不能把人物、地点和旧世界规则带进新正文。

### 粉红大象效应

负面提示词可能在语义上下文中激活被禁止的词。织界将模板抑制迁移到 tokenizer-aware 的解码层。`/tokenize` 把短语映射为 token ID，builder 生成有限负 `logit_bias`。保护词、功能字、标点、世界核心术语和当前计划必要词先行保护。多 token 短语若含危险单字会跳过惩罚，避免误伤普通汉语。

这是一种降低提示激活风险的工程策略，不是绝对禁止，也不是对模型内部注意力的保证。

### 循环惩罚与 motif 冷却

每章统计 cliché、明喻、转折模板、破折号、对白比例、段落和跨章 motif。超过预算时，固定术语的有限负偏置变得更负。未超预算时受控衰减。最近 12 章 motif window 统计跨章 document frequency，达到阈值后才冷却，并保护世界核心词和当前必要词。

这是在线解码调节和章节遥测闭环，不是强化学习 loss。章节反馈会形成下一章 AuthorMind 提示。合格候选可以记录为 `style_dpo_pairs.jsonl`，供未来训练使用。当前公开代码没有执行 DPO、LoRA 或 Control Vector 优化，也没有自动回灌权重。

### 局部自然度与确定性门控

renwei 类规则分析先定位高风险段落。局部候选经过文风校准和短段改写，再由 deterministic gate 检查姓名、数字、对白、事实、视角、问答锚点、长度、现代词串台和元说明。失败时回滚原段。原文、候选和门控报告都应保留。

## 复现和证据

- L0 只需标准库，可运行发布包的文风循环、fake tokenizer bias、gate ablation 和 Genesis 合成演示。
- L1 验证 Genesis/世界引擎/知识库/恢复协议。
- L2 需要自备 llama-server、Qwen GGUF 和 `/tokenize`，才能验证真实解码 plumbing。生产配置还可以启用 prompt cache。历史归档日志曾出现缓存条目分配或淘汰，并记录过某些上下文禁用 `cache_reuse`，但这些日志没有绑定到公开包当前运行，仍缺少请求级命中率和复用收益量化。
- L3 是作者私有长线生产，需要作者确认和私有数据。

每条结果都应标注协议测试、合成演示、规则统计、真实模型联调或私有生产。公开证据不能推出第三方 AI 检测分数、平台审核、签约、推荐或分发结果。

## 版本矩阵

公开白皮书以 canonical 架构和成果页描述的 4B+9B 单槽位路线为当前路线。发布包中个别历史脚本仍保留 14B/8B 文档字符串，它们属于历史试验入口，不能覆盖当前 canonical 说明。真实复现应以本白皮书、`REPRODUCIBILITY_GUIDE.md` 和发布包命令为准。
