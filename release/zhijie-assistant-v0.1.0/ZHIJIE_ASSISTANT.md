# 织界 AI 助手协议

这份协议让兼容的 AI 助手可以像当前协作方式一样使用织界，同时把创作状态留在可检查的文件中。

## 命令协议

助手可以在发布包根目录运行以下命令。命令只处理显式提供的项目路径。

```text
python zhijie_cli.py init <project>
python zhijie_cli.py status <project>
python zhijie_cli.py genesis
python zhijie_cli.py outline <project> <outline.json>
python zhijie_cli.py chapter <project> <chapter.json>
python zhijie_cli.py validate <project>
python zhijie_cli.py resume <project>
python zhijie_cli.py style-profile <source.txt> <project/style-profile.json>
python zhijie_cli.py humanize-review <chapter.txt>
python zhijie_cli.py repro-run
python zhijie_cli.py ablation-run
python zhijie_cli.py style-state-init <state.json>
python zhijie_cli.py style-score <chapter.txt>
python zhijie_cli.py style-update <chapter.txt> <state.json>
python zhijie_cli.py style-bias <state.json> <token-map.json>
python zhijie_cli.py gate-check <original.txt> <candidate.txt>
python zhijie_cli.py dpo-record <pairs.jsonl> <chapter> <chosen.txt> <rejected.txt>
```

## 初始化项目

`init` 创建一个空项目骨架。它不会生成正文，也不会启动模型。

输入只包含项目名称和可选的模型适配名称。输出包括 `project.json`、空的 `world.json`、空的 `outline.json`、`chapters/`、`runs/` 和 `checkpoints/`。

## 创世

`genesis` 运行离线 Genesis V4 合成演示。真实项目的创世会议应当使用 JSON 议题、角色提案和作者采纳动作。只有作者采纳的决定可以进入正式世界定义。

每次创世运行应保存以下摘要

- 议题 ID 和父子依赖
- 角色提案和反例
- 作者采纳的决定
- 世界定义版本
- 未决世界请求
- 运行检查点

## 章纲

`outline` 接收卷级章纲 JSON。章纲应当包含卷 ID、稳定章节 ID、章节目标、必需事件、前置依赖、当前舞台和未来三条规划。助手先输出诊断，再等待作者确认写入。

## 单章

`chapter` 接收单章任务 JSON。任务应当至少包含章节 ID、承接镜头、当前目标、角色可见信息、必需事件和提交策略。正文生产分为规划、写作、事实绑定、连续性检查和提交五步。

提交前必须检查

- 时间、地点和人物状态延续
- 角色知情范围
- 世界规则和资源消耗
- 章纲必需事件
- 文风档案和场景节奏
- 未引入无法追溯的新事实

## 文风和自然度

发布包中的在线文风协议分为四层。`StyleProfile` 保存表达层统计，章节计数更新有限惩罚权重，tokenizer-aware bias 将安全的负偏置交给解码层，局部候选再经过确定性门控。粉红大象效应的处理重点是把禁用风险从负面 prompt 迁移到受保护的解码约束，避免把禁词反复写进语义上下文。有限 `logit_bias` 只改变概率，不是绝对黑名单。

`style_dpo_pairs.jsonl` 只表示待审阅的 chosen/rejected 数据。当前发布包没有执行 DPO、LoRA 或 Control Vector 训练，也没有自动改变模型权重。详见 [STYLE_LOOP_SPEC.md](docs/STYLE_LOOP_SPEC.md) 和 [EXPERIMENTAL_LIMITATIONS.md](docs/EXPERIMENTAL_LIMITATIONS.md)。

`style-profile` 从作者明确提供的文本中抽取文风统计。它会记录段落长度、句子长度、对白比例和少量均匀采样的样例。

`humanize-review` 只生成诊断报告。它可以标记模糊包裹词、过渡套话、错误引号、解释性破折号和重复结构。任何改写都需要保留原文、局部候选和门控结果，并由作者决定是否采纳。

## 恢复

`resume` 读取最近一个检查点和最近一次未完成任务。恢复后先输出待恢复步骤和输入摘要。助手不得凭空补写缺失的模型响应或数据库状态。

## 作者确认点

下列动作必须等待作者确认

- 采纳 Genesis 决定
- 修改正式世界定义
- 写入或覆盖章节正文
- 生成大范围改写
- 启用真实模型或云端 API
- 连接平台账号
- 发布、定时发布或覆盖线上草稿

## 结果格式

每次命令都应优先输出 JSON，至少包含 `ok`、`command`、`project`、`changed_files`、`warnings` 和 `next_action`。错误时保留原文件，不把异常文本写入正式正文。
