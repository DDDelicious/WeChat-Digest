# WeChat Digest · 微信消息简报

[![Tests](https://github.com/DDDelicious/WeChat-Digest/actions/workflows/tests.yml/badge.svg)](https://github.com/DDDelicious/WeChat-Digest/actions/workflows/tests.yml)
[![MIT License](https://img.shields.io/badge/license-MIT-176952)](LICENSE)
[![Windows x64](https://img.shields.io/badge/Windows-x64-2878b5)](https://github.com/DDDelicious/WeChat-Digest/releases)

微信群里，老师先说下午三点开组会，后来又把时间改成四点。WeChat Digest 把改期单独列出来，点开就能核对前后两条原文。几十条“收到”则折叠到简短回复里。

A local-first Windows app that groups WeChat messages into deadlines, tasks and schedule changes, with links back to the original messages. AI summaries are optional.

**[下载 Windows x64 · Beta 2](https://github.com/DDDelicious/WeChat-Digest/releases/download/v0.1.0-beta.2/WeChat-Digest-v0.1.0-beta.2-Windows-x64.zip)** · [版本说明](https://github.com/DDDelicious/WeChat-Digest/releases/tag/v0.1.0-beta.2) · [使用指南](docs/windows.md) · [反馈问题](https://github.com/DDDelicious/WeChat-Digest/issues/new/choose)

**Beta 2 支持模拟演示和只读本地库。** 下载包不会连接微信或自动获取新消息。已有 WeChat Digest 格式消息库的用户可以定时整理库中内容，消息库需由其他程序更新。

![模拟会话中的离线简报，分栏显示实验报告截止时间、分组待办、组会改期和待确认事项](docs/workspace.png)

*截图使用两个虚构会话。图中的 61 条消息、7 条重点仅用于展示界面。*

## 先试一下

完整解压 Windows x64 压缩包，双击 `Start-Demo.cmd`。浏览器会自动打开，演示无需安装 Python、登录微信或配置 API。请保持终端运行，结束时按 `Ctrl+C`。

1. 在「按事项」里找到「安排变更」，点「2 条原文」核对组会时间。
2. 切换到「按会话」，搜索“实验报告”，查看截止时间。
3. 勾选一项待办，在「已处理」里取消勾选即可恢复。

演示入口的采集按钮只操作示例会话。已有本项目生成的 `messages.sqlite3` 时，双击 `Start-Workspace.cmd` 选择该文件，按[本地库指南](docs/windows.md)设置日报。请勿选择微信数据库。源码版演示可在 Python 3.11 下运行 `python demo.py --open`。

## 可以做什么

本地简报每次最多处理 20,000 条消息、240 万字符。超限时请分时段查询。

| 想知道什么 | 在哪里看 |
| --- | --- |
| 有哪些事情快截止了？ | 「优先处理」按明确的期限排序，24 小时内显示剩余时间。 |
| 某个群这几天聊了什么？ | 选择账号、单个会话和北京时间范围，按关键词搜索，展开原文核对。 |
| 补看一天的消息需要逐条翻吗？ | [每日简报](#自动生成日报)按天保存，链接、简短回复与其他消息可单独展开。 |
| 离线规则遗漏了复杂讨论怎么办？ | 可选用 [DeepSeek 或兼容模型](docs/digests.md)，生成带来源的摘要。 |

## 自动生成日报

保存会话范围后，打开「设置每日简报」，勾选开启并设置北京时间。保持工作台运行，真实数据模式还需保持电脑微信登录。到点整理前一天的消息，重启后可按日期补跑。默认关闭，不安装开机启动项。[查看补跑规则与数量限制](docs/windows.md#自动生成日报)

## 隐私与试用范围

- 首页分类在本机完成。手动使用外部模型须逐次确认，自动模型日报另行授权。授权范围内的消息文本会发给服务商，可能产生费用。
- 消息、报告和诊断日志可能含个人信息。源码版的 `.private/` 目录为明文，请放在非同步路径。不要分享使用过的工作目录、密钥或聊天截图。
- 仅处理有权访问和处理的消息。第三方读取组件依赖 Windows 微信版本。真实接入仅验证过文件传输助手，其他私聊、群聊和长期无人值守仍需实测。
- 目前处理文本和系统消息，图片、语音等只显示占位。规则和模型都可能遗漏或误判，重要日期与责任人请核对原文。

## 工作流程

```mermaid
flowchart LR
    A[授权的本机选定会话] --> B[本地采集与规范化]
    B --> C[SQLite 本地存储]
    C --> D[按时间和会话查询]
    D --> E[规则简报与原文依据]
    D -->|用户明确授权| F[可选模型摘要]
    E --> G[本地工作台与历史日报]
    F --> G
```

## 开发与反馈

源码版新增[多会话选区与 Windows 通知预览](docs/notifications.md)。可在本机框选 1 至 3 个置顶会话，分别查看识别状态和更新数量。两个入口都需主动开启，仅处理可见预览，未包含在 Beta 2 下载包中。快速连发、免打扰和离线期间的消息可能遗漏。

使用 Python 3.11 在仓库根目录运行 `python -m unittest discover -s tests -v`。自动化测试使用合成数据，无需微信账号或模型密钥。

[采集与存储](docs/collection.md) · [查询语义](docs/query.md) · [摘要规则](docs/digests.md) · [更新记录](CHANGELOG.md) · [贡献指南](CONTRIBUTING.md)

独立项目，与微信官方无隶属关系。项目代码使用 [MIT 许可证](LICENSE)，第三方组件另见[许可说明](THIRD_PARTY_NOTICES.md)。
