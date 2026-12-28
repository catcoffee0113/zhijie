# 实验限制与未完成部分

## 已实现

- `StyleProfile` 的确定性统计和场景路由。
- 在线 cliché budget、有限负偏置、章节 history 和 motif window 的协议。
- 通过 `/tokenize` 对接真实解码层的 bias builder 契约。
- 局部高风险段落选择、候选改写和确定性门控接口。
- 原文保留、失败回滚和 DPO JSONL 偏好样本格式。
- Genesis V4 的创世、世界建卡、角色知情隔离、章节提会、补丁和恢复协议。

## 仍需真实环境验证

- 不同 Qwen 量化、llama.cpp 版本和 tokenizer 下的 bias 稳定性。
- 真实 8GB GPU 上的速度、显存峰值和长线恢复耗时。
- 不同题材、作者声线和场景路由下的文本质量。
- 真实读者对自然度、节奏和人物声音的盲评。
- DPO/LoRA/Control Vector 的训练、验证集、回灌和长期收益。
- 与平台无关的第三方评测协议，以及平台规则变化后的兼容性。

## 生产装配限制

公开发布包中的离线 demo 使用合成角色替身。真实 Qwen 生产路径需要外部注入 `online_style_tracker`、human anchor、`original_book` 等运行时属性。旧版 adapter 如果不接受 `prefix_messages`、`extra_params` 或 `tokenize_bias_fn`，兼容回退可能静默丢弃这些增强参数。部署时必须在 trace 中确认请求实际带上了 bias 和 prefix，而不能只看调用成功。生产配置可以启用 prompt cache。历史归档日志能说明曾出现缓存条目分配或淘汰，也记录过某些上下文禁用 `cache_reuse`，但这些日志没有绑定到公开包当前运行。当前缺少请求级命中率和 anchor 专属收益指标，不能把配置项写成已验证的每章 KV 复用。

部分内部历史脚本依赖私有 `storage`、checkpoint 或已删除的模块，不能把文件名当作公开入口。本文只承诺发布包中列出的命令和文件。

## 证据口径

所有成果必须注明是以下哪一类

- 协议测试
- 合成替身演示
- 规则统计
- 真实模型联调
- 作者私有长线生产

规则统计和门控通过都不能直接写成平台审核、签约、推荐、分发或第三方 AI 检测结论。
