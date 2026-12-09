# WeChat Digest

个人微信每日消息简报。目标是自动获取本机新增消息，按时间范围汇总全部会话或单个会话，并保留原文依据。

当前已实现**本地轮询采集与 SQLite 消息存储**：在 Windows 微信 **4.2.1.11** 上验证了运行中发现文件传输助手的新消息、去重入库和重启续采。汇总界面、自动发现全部会话和每日定时生成尚未实现。

## 计划提供的两个入口

| 入口 | 选择条件 | 输出 |
| --- | --- | --- |
| 全部会话 | 开始时间、结束时间 | 按会话组织的重点、结论和待办 |
| 单个会话 | 会话、开始时间、结束时间 | 指定会话在该时段的新消息摘要 |

按发送时间筛选，已读消息仍包含在范围内；可以重复查询同一时间段。自动采集不依赖手动导入文件。重要程度排序留到后续。

## 采集流程

`已登录的电脑微信 → 定期读取指定会话 → 规范化消息 → 按账号／会话去重 → 本地 SQLite`

默认只读取稳定用户名 `filehelper` 对应的文件传输助手。可通过参数指定其他会话的稳定用户名，但其他私聊与群聊尚未实测。采集器不调用发送消息、UI 自动化、OCR、语音转写或外部 AI 接口。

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

请将 `<stable-username>` 替换为真实会话用户名；当前没有会话选择界面。每轮会重新读取指定会话的可用消息，再做增量入库，尚未优化为数据库层面的增量查询。这避免仅按最大时间戳截断而漏掉迟到同步的消息，但大历史量与多会话性能仍需验证。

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
- 当前实现不上传聊天内容。未来接入云模型时，需要单独明确发送范围与服务配置。
- 真实接入仅验证同一账号的文件传输助手。多账号隔离、迟到消息与失败恢复已用合成数据测试，但换号、群聊、跨天补采、断网与长期无人值守尚未实测。当前仅解析文本和系统消息，其余类型记录占位文本，不下载媒体。
- 可读取范围限于已同步到当前电脑的数据，不能承诺手机上的全部历史均已在本机。

实测范围与结果见 [接入验证记录](docs/validation.md) 和 [连续采集验证](docs/collection-validation.md)。

## 测试

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

测试只使用合成消息，不要求登录微信、不访问真实数据库。CI 仅运行这部分测试，不能代替本机接入验证。

## 来源与许可

本项目的独立代码使用 [MIT](LICENSE)。参考项目和数据库读取依赖的来源及许可见 [第三方说明](THIRD_PARTY_NOTICES.md)。
