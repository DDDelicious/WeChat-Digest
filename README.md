<div align="center">

# WeChat Digest · 微信消息简报

**先看截止时间、待办和改期，需要时再展开原文。**

A local-first Windows workspace for deadlines, tasks and schedule changes, with optional AI summaries.

[![Synthetic tests](https://github.com/DDDelicious/WeChat-Digest/actions/workflows/tests.yml/badge.svg)](https://github.com/DDDelicious/WeChat-Digest/actions/workflows/tests.yml)
[![Beta 2](https://img.shields.io/badge/release-v0.1.0--beta.2-176952)](https://github.com/DDDelicious/WeChat-Digest/releases/tag/v0.1.0-beta.2)
[![Windows x64](https://img.shields.io/badge/Windows-x64-2878b5)](docs/windows.md)
[![License MIT](https://img.shields.io/badge/license-MIT-536579)](LICENSE)

**[下载 Windows x64 试用包](https://github.com/DDDelicious/WeChat-Digest/releases/download/v0.1.0-beta.2/WeChat-Digest-v0.1.0-beta.2-Windows-x64.zip)**　·　[快速体验](#快速体验)　·　[每日简报](#自动生成日报)　·　[隐私说明](#数据与隐私)　·　[反馈问题](https://github.com/DDDelicious/WeChat-Digest/issues/new/choose)

</div>

群里先说「明天下午三点开组会」，后来又改到了四点。等你下课，通知已经被几十条「收到」淹没了。打开简报，**「安排变更」里能看到最新时间，点开「2 条原文」就能核对前后两次通知**。

[![演示工作台，左侧按会话和时间筛选，右侧展示实验报告截止时间、分组待办、组会改期和待确认事项](docs/workspace.png)](docs/workspace.png)

<div align="center">

**2 个模拟会话　·　61 条消息　·　7 条重点　·　51 条简短回复已折叠**

<sub>图中使用虚构数据。点击查看大图，演示数据见 <a href="demo.py">demo.py</a>。</sub>

</div>

> [!IMPORTANT]
> **公开下载的 Beta 2 支持模拟演示和只读本地库。** 它不会连接微信或自动获取新消息。源码版另有实验性的选区识别和系统通知入口，只能整理可见预览，可能漏掉消息。

## 快速体验

完整解压 [Windows x64 压缩包](https://github.com/DDDelicious/WeChat-Digest/releases/download/v0.1.0-beta.2/WeChat-Digest-v0.1.0-beta.2-Windows-x64.zip)，双击 **`Start-Demo.cmd`**。浏览器会自动打开工作台，无需安装 Python、登录微信或填写 API 密钥。

| 试着找一件事 | 在工作台里怎么做 | 你会看到什么 |
| --- | --- | --- |
| 组会到底几点开？ | 在「按事项」中展开「安排变更」的原文 | 原定下午三点，后改为四点 |
| 哪份作业快截止了？ | 切到「按会话」，搜索「实验报告」 | 课程通知中的截止时间和剩余时间 |
| 哪件事还不能写进日历？ | 看「待确认」 | 答辩地点仍待确定 |
| 这条任务我已经处理过了 | 勾选一项待办，再打开「已处理」 | 可以取消勾选，恢复到待办列表 |

演示运行时请保留终端窗口。浏览器没有自动打开时，复制终端中的本机网址。按 `Ctrl+C` 正常退出后，演示临时目录会被清理。

## 选择消息来源

| 你手上有什么 | 启动入口 | 能做什么 |
| --- | --- | --- |
| 想先看看效果 | [`Start-Demo.cmd`](Start-Demo.cmd) | 用模拟消息体验筛选、搜索、核对原文和标记待办 |
| 已有本项目生成的消息库 | [`Start-Workspace.cmd`](Start-Workspace.cmd) | 只读打开 `messages.sqlite3`，查询历史消息，单账号库可设置日报 |
| 微信列表中有固定的置顶会话 | [`Start-Visible-Row.cmd`](Start-Visible-Row.cmd) | **源码实验版**，在本机识别 1 至 3 个可见选区的预览变化 |
| 微信消息会出现在 Windows 通知中心 | [`Start-Notifications.cmd`](Start-Notifications.cmd) | **源码实验版**，接收启动后能识别的系统通知预览 |

**已经有消息库？** 请选 WeChat Digest 生成的文件，不能直接打开微信数据库。消息库需要由其他程序更新，工作台会在查询或生成日报时重新读取。[Windows 使用指南](docs/windows.md)

<details>
<summary><b>实验模式怎么选？</b> · 微信只有图标闪动、收不到系统通知时</summary>

- **选区识别**需要微信列表保持可见。每个选区只框住会话名和最新一行预览。首次确认的预览作为基准。之后标题和正文在同一张图上复核一致时，当轮保存变化；否则等待下一轮再次确认。选区被遮挡或会话名不匹配时，该行暂停。
- **系统通知**依赖 Windows 通知中心。如果微信只闪动图标或使用自己的弹窗，系统接口可能收不到内容。
- 两种模式都需要主动开启。预览可能截断，同名会话可能混合，连续发送、免打扰和离线消息可能遗漏。预览模式的自动日报仅使用本地规则。

[查看六种模拟场景的漏收检查与复现命令](docs/notifications.md#验证预览覆盖范围)

[查看配置步骤、停止方式与数据清理说明](docs/notifications.md)

</details>

## 从查询到简报

### 按时间和会话找消息

选定一个账号，查看全部已收录会话或只看单个会话。时间采用北京时间，**包含开始时间，不包含结束时间**。例如，查周一全天，就选周一 00:00 到周二 00:00。连续查两天时，零点那条消息只会出现一次。

- **按事项**看优先处理、待办、安排变更、待确认、通知与结论。明确期限会参与排序，24 小时内显示剩余时间。
- **按会话**看每个群或联系人的重点。关键词可以匹配消息、会话名和发送者。
- **查看依据**时点原文数量。简短回复、链接、媒体占位和其他文本会折叠，可以分别展开。使用预览模式时只能查看当时保存的片段。

[查询规则](docs/query.md) · [分类与时间识别](docs/digests.md)

### 本地规则和模型摘要

|  | 本地规则 | 可选模型 |
| --- | --- | --- |
| 适合的情况 | 找截止时间、待办、改期和通知 | 提炼跨多条消息的讨论要点 |
| 启动方式 | 查询后自动显示，无需密钥 | 在「摘要模型设置」配置 DeepSeek 或兼容服务 |
| 数据发送 | 在本机处理 | 使用外部模型前，确认所选文本及服务地址 |
| 核对结果 | 展开事项引用 | 检查模型引用的消息，尤其是日期和责任人 |

本地简报每次最多处理 **20,000 条消息、240 万字符**。超过任一限制时，请缩小时间范围。模型另有批次限制，生成前会显示预计请求数。[查看模型设置及限制](docs/digests.md)

## 自动生成日报

以 Beta 2 的本地库模式为例，假设你想每天早上 8 点看昨天的消息。

1. 双击 `Start-Workspace.cmd`，选择只含一个账号的消息库。
2. 打开「日报范围」，点击「读取本地会话」，勾选会话或选择全部，保存范围。
3. 打开「设置每日简报」，勾选启用，将北京时间设为 `08:00` 并保存。
4. 保持工作台运行。浏览器可以关闭，到点后工作台会整理前一天的数据。回到页面后可打开最近日报，也可以按日期回看。

日报默认关闭。错过执行时间后，重启工作台可以补做已入库数据的日报。**补跑无法找回从未收到的消息**，已生成的日报也不会自动并入迟到消息。[补跑规则与失败重试](docs/windows.md#自动生成日报)

## 数据与隐私

> [!WARNING]
> 消息和简报可能含有明文原文。只处理有权使用的数据，避免放入云同步目录。反馈问题时请用虚构消息复现，不要上传工作目录、数据库、密钥或真实聊天截图。

| 模式 | 数据保存位置 |
| --- | --- |
| 模拟演示 | 系统临时目录，正常退出后清理 |
| 只读本地库 | 所选库保留在原处，配置和简报位于 `%LOCALAPPDATA%\WeChat-Digest\reports` |
| 选区识别 / 系统通知 | `%LOCALAPPDATA%\WeChat-Digest` 下的 `visible-row` / `previews` |
| 源码版默认工作台 | 项目内的 `.private/`，未做应用层加密 |

「已处理」标记保存在浏览器本地，不会修改微信已读状态。外部模型调用会向服务商发送授权范围内的文本，可能产生费用。手动调用逐次确认，自动模型日报单独授权。图片、语音等媒体目前只显示占位。

## 工作流程

```mermaid
flowchart TD
    A[模拟会话或已有消息库] --> C[按账号、会话和时间查询]
    B[主动开启的实验预览] --> S[独立的本地 SQLite 库]
    S --> C
    C --> R[本地规则分类]
    C -->|用户选择并授权| M[模型按批提炼]
    R --> D[带原文依据的简报]
    M --> D
    D --> W[浏览工作台与历史日报]
```

<details>
<summary><b>从源码运行和测试</b> · Python 3.11</summary>

在仓库根目录运行演示。Windows 也可以将 `python` 替换为 `py -3.11`。

```powershell
python demo.py --open
```

退出演示后运行自动化测试。测试使用合成数据，无需微信账号或模型密钥。Windows 中文 OCR 测试会在缺少相应组件时跳过。

```powershell
python -m unittest discover -s tests -v
```

| 想了解 | 从这里开始 |
| --- | --- |
| 本地存储和消息去重 | [message_store.py](message_store.py) · [采集说明](docs/collection.md) |
| 查询范围与分页 | [message_query.py](message_query.py) · [查询验证](docs/query-validation.md) |
| 通知分类与期限排序 | [brief.py](brief.py) · [deadlines.py](deadlines.py) |
| 日报调度与模型调用 | [daily.py](daily.py) · [model_client.py](model_client.py) |

</details>

[更新记录](CHANGELOG.md) · [贡献指南](CONTRIBUTING.md) · [反馈问题](https://github.com/DDDelicious/WeChat-Digest/issues/new/choose) · [MIT 许可证](LICENSE) · [第三方许可](THIRD_PARTY_NOTICES.md)

WeChat Digest 是独立项目，与微信官方无隶属关系。
