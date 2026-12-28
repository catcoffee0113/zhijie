# 织界 Zhijie Assistant Release

这是织界 Genesis V4 的可公开、可离线验证的 AI 助手发布包。它把创世议题、世界建卡、知识库、卷级章纲、章节协调和恢复协议放在一个干净的 Python 源码目录中。

这个包的定位是创作协议和离线演示包。它不包含作者的小说正文、运行数据库、本地模型、账号资料或云端密钥。真实模型调用需要由使用者在包外配置，并且不会在默认命令中自动启动 GPU 或访问网络。

## 先运行离线演示

```powershell
python -I -B -X utf8 source\demo_genesis_v4.py
```

离线演示使用确定性合成角色替身。它会演示创世会议、子议题递归、世界建卡、卷级章纲、章节提交、未来世界请求、世界补丁和角色知情隔离。

## 验证发布包

```powershell
python -I -B -X utf8 scripts\verify_release.py
python -I -B -X utf8 verify.py --v4
```

当前发布包包含 Genesis V4 的 23 项新增测试和原有 127 项基线测试。开发副本的基线清单曾因 `source/multimind/genesis/__init__.py` 已发生变化而无法通过旧清单校验。发布验证会单独报告这一边界，不会把旧清单结果写成新的基线证明。

## AI 助手入口

请先阅读 [AGENTS.md](AGENTS.md) 和 [ZHIJIE_ASSISTANT.md](ZHIJIE_ASSISTANT.md)。助手应当通过明确的项目目录、JSON 输入和可恢复提交点工作。

```text
init              创建一个脱敏项目骨架
status            查看项目文件和最近提交状态
genesis           运行离线 Genesis V4 演示
outline           检查卷级章纲输入
chapter           检查单章任务输入
validate          校验项目结构和输入文件
resume            从项目检查点恢复
style-profile     从作者提供的文本生成文风档案
humanize-review   生成内部自然度诊断，不声称平台检测结果
style-state-init  创建在线文风状态文件
style-score       统计章节内部文风指标
style-update      更新章节惩罚、motif 窗口和 history
style-bias        用假 token map 复核解码偏置形状
gate-check        运行确定性结构门控
dpo-record        写入待审阅的偏好样本 JSONL
repro-run         运行离线文风循环实验
ablation-run      运行门控消融实验
```

## 可复现研究入口

发布包新增 [技术白皮书](docs/TECHNICAL_WHITEPAPER.md)、[复现指南](docs/REPRODUCIBILITY_GUIDE.md)、[文风循环协议](docs/STYLE_LOOP_SPEC.md)、[粉红大象效应说明](docs/PINK_ELEPHANT_AND_NEGATIVE_PROMPTING.md)、[实验矩阵](repro/EXPERIMENT_MATRIX.md) 和 [限制清单](docs/EXPERIMENTAL_LIMITATIONS.md)。

```powershell
python -I -B -X utf8 repro\run_offline_style_loop.py
python -I -B -X utf8 repro\run_penalty_update.py
python -I -B -X utf8 repro\run_gate_ablation.py
```

这些实验完全离线，验证状态转移、有限负偏置、motif 冷却和确定性门控。它们不提供模型质量证明，也不代表第三方 AI 检测器、平台审核或分发结果。DPO JSONL 只是偏好数据收集格式，公开包没有执行 LoRA、DPO 或 Control Vector 训练。

## 真实案例与使用定位

发布包附带 [《巨兽与恒温带》案例说明](docs/CASE_GIANT_AND_THERMAL_BELT.md)。该作品曾多次尝试投稿番茄但均未通过，后台表现为被退回。案例没有平台官方拒稿原因分析，也不把退回归因于 AI 检测或某项确定规则。它说明发布包和织界生产协议适合支持高速草稿、灵感发散、世界观闭环和长线情节管理，AI 直出仍需要人工后期校对、连续性检查、事实检查和平台规范核验。

发布包把 AI 输出视为候选材料。作者应在最终投稿前确认文本质量、版权、内容规范和平台要求。项目不承诺平台审核、签约、推荐或分发结果。

## 文风与自然度

发布包保留了正式的 `StyleProfile`、文风抽取和场景级文风路由接口。文风档案只保存叙述节奏、句式密度、对白比例和少量脱敏样例，不保存世界事实或剧情决定。

自然度工作流使用局部诊断、成对改写和确定性门控。门控会检查事实、人物、数字、对白、视角、段落长度和元说明泄漏。它的目标是减少模板化表达，保持作者声音和场景因果。它不承诺第三方平台的 AI 检测分数，也不保证任何平台审核结果。

公开实验摘要记录了 5 个章节样本。5 个样本都通过确定性门控并发生局部修改。修改主要处理错误引号、模糊包裹词和少量过渡套话。内部统计显示明喻、破折号和“不是……而是”结构没有被粗暴清零，说明该实验属于局部表达诊断，不是平台 AI 率测试。

## 安全边界

- 不提交小说正文、Cookie、CSRF、会话令牌、API 密钥、浏览器配置或运行日志
- 不自动绕过验证码、人机验证、登录保护或平台风控
- 不伪造作者身份，也不批量操作他人账号
- 默认不访问网络，不启动真实模型，不修改作者稿件
- 真实模型和平台发布步骤必须由作者显式配置并确认

## 许可证

本发布包入口文档使用 MIT License。Genesis 源码和依赖声明以包内文件为准。发布包没有复制运行工作区的数据库、模型权重、适配器、私有配置或历史实验目录。
