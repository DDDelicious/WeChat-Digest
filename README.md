# WeChat Digest

个人微信每日消息简报。目标是自动获取本机新增消息，按时间范围汇总全部会话或单个会话，并保留原文依据。

当前已实现**会话发现、范围配置、本地采集、原文查询与可配置摘要**。工作台可扫描本机可识别的私聊和群聊，保存范围，按账号和北京时间查询或生成带依据的结果。默认离线整理；模型模式需自行配置兼容服务。目前尚无每日定时生成，真实模型摘要质量和跨批次变更合并也未验证完成。

## 两种查询范围

| 入口 | 选择条件 | 输出 |
| --- | --- | --- |
| 全部已采集会话 | 账号、开始时间、结束时间 | 消息原文、离线整理或带原文依据的模型摘要 |
| 单个会话 | 账号、会话、开始时间、结束时间 | 指定会话在该时段的原文或生成结果 |

按发送时间筛选，已读消息仍包含在范围内；重复查询不会消耗消息或推进采集状态。自动采集不依赖手动导入文件。模型可提炼结论、待办和变更；重要程度排序留到后续。

## 打开本地工作台

完成下方环境准备、至少运行过一次采集器后，双击本地仓库中的 **`Start-Query.cmd`**，或运行：

```powershell
.\.venv\Scripts\python.exe app.py
```

在浏览器中打开 [本地消息工作台](http://127.0.0.1:8765)。页面默认查询近 7 个北京时间自然日，提供“今天”“昨天”快捷选项，以及精确到秒的开始与结束时间。单个账号自动选中；存在多个账号时需要明确选择，不混合消息。

工作台可查询已存记录，也可在“采集范围设置”中扫描微信会话、保存范围并采集一轮；扫描和采集需要微信登录。持续接收保存范围的消息时，双击 `Start-Collector.cmd`，或另开一个终端运行 `collector.py --configured`。只打开页面不会启动持续采集。完整操作与边界见 [会话发现与采集范围](docs/conversations.md)。

`Ctrl+C` 停止工作台；端口被占用时可使用 `app.py --port 8766`。服务固定监听 `127.0.0.1`，不依赖云服务、外部字体或前端构建工具。说明与查询语义见 [消息查询说明](docs/query.md)。

## 生成摘要或离线整理

选择查询范围后，点击“准备摘要／离线整理”。默认模式提供原文摘录与完整依据，不调用模型。希望生成模型摘要时，在“摘要模型设置”中填写服务基础地址、模型名称及密钥并保存，再重新准备。外部模型必须确认发送本次选定文本后才开始调用，页面会展示消息数、预计请求数与服务地址。

生成在后台执行，页面显示批次进度；每条事项可以展开原文核对。结果保存于本机 `.private/digests/`。目前各批独立摘要，跨批次重复和修正尚未自动合并；模型接入只完成本机合成服务器的协议验证，真实效果需配置所选模型后验证。设置、数据范围和限制见 [摘要说明](docs/digests.md)。

## 采集流程

`已登录的电脑微信 → 定期读取指定会话 → 规范化消息 → 按账号／会话去重 → 本地 SQLite`

默认只读取稳定用户名 `filehelper` 对应的文件传输助手。可使用工作台范围或参数选择其他会话，但其他私聊与群聊正文尚未实测。采集器不调用发送消息、UI 自动化、OCR、语音转写或模型服务；摘要模块按用户配置单独工作。

数据库读取使用用户指定的 [wechat-chat-export](https://github.com/zhuzhangxue/wechat-chat-export) 及其锁定的 `wechatauto-replica==1.2.4.4`。参考项目固定在提交 `2c49469a91e2f3b0c73a581e15a8ad2db25b7923`，运行前检查提交和已跟踪文件是否被修改。

### 环境准备

本次实测使用 Windows、64 位 Python 3.11.9、Git 和微信 4.2.1.11。微信需由本人手动登录并保持运行。

在仓库根目录运行：

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-probe.txt
```

将参考项目放在本仓库同级的 `.tools/wechat-chat-export` 中：

```powershell
git clone https://github.com/zhuzhangxue/wechat-chat-export.git ../.tools/wechat-chat-export
git -C ../.tools/wechat-chat-export checkout 2c49469a91e2f3b0c73a581e15a8ad2db25b7923
```

也可以通过 `--upstream` 指向其他位置的干净参考源码副本。

### 运行采集器

微信登录并保持运行后，先在文件传输助手中准备至少一条普通测试消息，再在仓库目录执行：

```powershell
.\.venv\Scripts\python.exe collector.py
```

命令保持运行，每轮结束后等待 60 秒再读下一轮，`Ctrl+C` 停止；不需要导入聊天记录。首次会保存该会话在本机可读的现有消息，之后新增消息插入、已存在消息更新或跳过。正常重启后复用同一数据库。**目前需要手动启动采集器，没有配置开机自启或每日摘要任务。**

只读一轮，或进行有限轮次验证：

```powershell
.\.venv\Scripts\python.exe collector.py --once
.\.venv\Scripts\python.exe collector.py --interval 5 --cycles 3
```

已知稳定用户名时可重复传入 `--conversation`，不要使用联系人显示名称：

```powershell
.\.venv\Scripts\python.exe collector.py --conversation filehelper --conversation <stable-username>
```

请将 `<stable-username>` 替换为真实会话用户名。上述参数独立指定采集范围；希望使用工作台保存的范围时，运行 `collector.py --configured`。每轮重新读取选定会话的可用消息，再做增量入库，尚未优化为数据库层面的增量查询。这避免仅按最大时间戳截断而漏掉迟到同步的消息，但大历史量与多会话性能仍需验证。

当前无法可靠区分空会话和读取异常；来源为零条时会报告失败，不将其当作成功读取。暂不适用于没有任何本地消息的新会话。

输出仅含计数和状态，例如：

```json
{"status":"ok","conversations":[{"status":"ok","source_rows":9,"source_messages":9,"inserted":0,"updated":0,"unchanged":9,"stored_total":9,"not_observed_in_source":0}]}
```

完整输出还包含 UTC 检查时间和是否有下一轮。`--once` 或有限轮次结束时，返回码 `0` 表示成功，`1` 表示原来存过的消息未全部在本轮源数据中出现，`2` 表示至少一个会话失败；持续模式记录错误后继续下一轮。源数据减少不会删除本地消息，也不会推进完整成功时间。单个会话失败不阻止后续会话。

存储、去重与恢复语义见 [采集与存储说明](docs/collection.md)。早期的 `probe.py baseline`、`probe.py compare --advance` 身份快照探针仍保留，用于诊断，和采集器数据库互不替代；它的验证过程见 [首次接入验证](docs/validation.md)。

## 数据边界

- 采集器在 `.private/messages.sqlite3` **保存明文消息正文、时间和发送者信息**，供后续按时间查询与汇总使用。该文件没有应用层加密，仅放在当前用户本机；不要分享或同步 `.private/`。早期探针仅保存哈希，采集器与其数据范围不同。
- 数据库密钥和解密副本放在 `.private/collect-*` 或探针的 `.private/read-*` 临时目录；正常结束和异常退出由上下文管理器清理。强制终止或断电仍可能留下残余文件。
- `.private/`、SQLite 文件及日志均被 Git 忽略；日志可能含账号路径等敏感诊断信息。公共输出不含正文和账号标识。
- 默认离线模式不发送聊天内容到模型。配置外部模型后，只有在准备并确认本次范围后才发送选定文本；密钥和生成结果保存在被 Git 忽略的 `.private/`，该目录没有应用层加密。
- 真实接入仅验证同一账号的文件传输助手。多账号隔离、迟到消息与失败恢复已用合成数据测试，但换号、群聊、跨天补采、断网与长期无人值守尚未实测。当前仅解析文本和系统消息，其余类型记录占位文本，不下载媒体。
- 可读取范围限于已同步到当前电脑的数据，不能承诺手机上的全部历史均已在本机。

实测范围与结果见 [接入验证记录](docs/validation.md)、[连续采集验证](docs/collection-validation.md) 和 [查询验证](docs/query-validation.md)。

## 测试

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

测试只使用合成消息，不要求登录微信、不访问真实数据库。CI 仅运行这部分测试，不能代替本机接入验证。

## 来源与许可

本项目的独立代码使用 [MIT](LICENSE)。参考项目和数据库读取依赖的来源及许可见 [第三方说明](THIRD_PARTY_NOTICES.md)。
