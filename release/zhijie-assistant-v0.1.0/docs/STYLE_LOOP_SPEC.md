# 文风循环协议

织界的文风控制是一个章节级反馈闭环。它把表达层状态和世界事实分开，允许在线调整写作倾向，同时保留原文和作者确认边界。

## 状态

`StyleProfile` 只记录叙述倾向、节奏标签、对白比例、段落均值、句子均值、少量样例和 avoid 列表。它不记录人物关系、世界事实、剧情决定或可以覆盖章纲的指令。

`OnlinePenaltyTracker` 的公开状态包含

- `weights`。固定 cliché catalog 的有限负偏置，超过章节预算时变得更负，干净章节受控衰减。
- `motif_window`。最近 12 章的 motif 行，用于跨章重复冷却。
- `history`。最近 60 条章节遥测和更新记录。
- `dynamic_phrases`。外部预填的动态短语权重，按章衰减。当前代码不会凭空发现并写入任意新短语。

## 一章的顺序

```text
StyleProfile + scene route
          ↓
positive style direction / bounded samples
          ↓
/tokenize → finite logit_bias
          ↓
WriterMind 生成整章或局部候选
          ↓
metrics + high-risk paragraph selection
          ↓
local rewrite candidate
          ↓
deterministic gate
          ↓
accepted candidate or original rollback
          ↓
chapter metrics → tracker update → next chapter hint
          ↓
optional DPO JSONL pair collection
```

## 循环惩罚

每个固定术语有 `budget`、`eta`、`init` 和 `floor`。当计数超过预算时，权重按超额量增加负偏置并被夹在有限区间内。没有超额时，权重向零衰减，但不越过 floor。该机制控制概率，不保证短语绝对不出现。

motif 冷却按跨章 document frequency 工作。生产实现只在最近窗口达到阈值后施加冷却，并保护世界核心术语、人物名和当前计划中必要的词。公开离线实验用固定 fixture 展示状态形状和边界。

## 章节反馈

AuthorMind 可以读取上一章的轻松互动、暧昧火花、明喻比例和“不是……而是”计数，形成下一章的自然语言提示。它是反馈提示，不等同于重新训练模型。

## DPO 数据边界

达到字数与内部 human-score 门槛的候选可以写入 `style_dpo_pairs.jsonl`，内容包含 chosen、rejected、chapter、reason 和 metrics。这个文件是偏好数据收集接口。当前公开代码没有执行 LoRA、DPO 或 Control Vector 优化，也没有自动回灌模型权重。
