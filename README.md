# WeChat Digest

个人微信每日消息简报。目标是自动获取本机新增消息，按时间范围汇总全部会话或单个会话，并保留原文依据。

当前是**接入验证原型**：已在 Windows 微信 **4.2.1.11** 上验证文件传输助手的本地读取、新消息识别及进程重启后的检查点复用。汇总界面、全会话采集和每日定时生成尚未实现。

## 计划提供的两个入口

| 入口 | 选择条件 | 输出 |
| --- | --- | --- |
| 全部会话 | 开始时间、结束时间 | 按会话组织的重点、结论和待办 |
| 单个会话 | 会话、开始时间、结束时间 | 指定会话在该时段的新消息摘要 |

按发送时间筛选，已读消息仍包含在范围内；可以重复查询同一时间段。自动采集不依赖手动导入文件。重要程度排序留到后续。

## 已验证的接入流程

`已登录的电脑微信 → 本地数据库读取 → filehelper 消息身份快照 → 新增／变化／消失检查`

本原型只使用稳定用户名 `filehelper` 查询文件传输助手，不调用发送消息、UI 自动化、OCR、语音转写或外部 AI 接口。底层依赖本身包含其他功能，但本原型不启用它们。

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

### 读取与新增验证

1. 在文件传输助手中准备至少一条普通测试消息，运行初始读取：

```powershell
.\.venv\Scripts\python.exe probe.py baseline
```

2. 向文件传输助手分别发送三条独立消息，开头使用以下标记：

```text
WD-20261208-A 一条测试通知
WD-20261208-B 一条时间变更通知
WD-20261208-C 一条待确认事项
```

3. 再次读取，检查新增标记；`--advance` 在读取完成且未发现旧记录消失后保存新的身份检查点：

```powershell
.\.venv\Scripts\python.exe probe.py compare --advance
```

三个标记各新增一次时，状态为 `incremental_verified`。保留原始基线，不会被检查点替代。

4. 没有继续发消息时，重新启动命令：

```powershell
.\.venv\Scripts\python.exe probe.py compare
```

预期为 `no_new_messages`，新增数量为 `0`。已存在的基线不会被重复运行 `baseline` 静默覆盖。

返回码 `0` 表示此次读取完成，具体验证状态看 JSON 的 `status`；异常返回 `2`，本地诊断位置在 JSON 中说明。`awaiting_test_markers` 表示读取完成但三个测试标记尚未全部满足，不能当作新增验证通过。

## 数据边界

- 数据库密钥和解密副本只放在本次 `.private/read-*` 临时目录；正常结束和异常退出时由上下文管理器清理。强制终止或断电仍可能留下残余文件。
- `.private/` 保存本地日志及消息身份／内容的哈希检查点，均被 Git 忽略；不保存原始消息正文。依赖日志可能含账号路径等敏感诊断信息，同样只保留在该目录。
- 原型不上传聊天内容。未来接入云模型时，需要单独明确发送范围与服务配置。
- 本次验证仅针对同一登录账号的文件传输助手；未验证换号、群聊、跨天迟到同步、断网补采或长期无人值守。消息身份检查点暂不代替后续正式采集器的账号隔离与消息存储。
- 可读取范围限于已同步到当前电脑的数据，不能承诺手机上的全部历史均已在本机。

实测范围与结果见 [接入验证记录](docs/validation.md)。

## 测试

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

测试只使用合成消息，不要求登录微信、不访问真实数据库。CI 仅运行这部分测试，不能代替本机接入验证。

## 来源与许可

本项目的独立代码使用 [MIT](LICENSE)。参考项目和数据库读取依赖的来源及许可见 [第三方说明](THIRD_PARTY_NOTICES.md)。
