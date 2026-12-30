# WeChat Digest · Windows x64 试用版

微信只有图标闪动时，双击 `Start-Visible-Row.cmd`，参考[多会话选区说明](docs/notifications.md)。同时支持 1 至 3 个可见的置顶会话，无法保证收到所有消息。

本次实验构建新增 `Start-Notifications.cmd`。请先阅读[通知预览说明](docs/notifications.md)。开启后将保存能识别的微信系统通知，不能覆盖所有消息。

## 使用已有消息库

双击 `Start-Workspace.cmd` 选择可信的 WeChat Digest `messages.sqlite3` 文件。工作台只读查询该库，不连接微信。单账号库可在「日报范围」中选择会话，保存后设置每日简报。到点读取库中前一天的消息，需保持工作台运行并由外部程序更新消息库。多账号请手动分账号查询。

设置和简报保存在 `%LOCALAPPDATA%\WeChat-Digest\reports`。简报包含明文消息，请勿分享该目录。默认离线，授权外部模型后对应文本会发给服务商。更换消息库请使用不同路径。

## 打开工作台

完整解压 ZIP 后双击 `Start-Demo.cmd`，保留终端窗口。若浏览器未打开，请复制终端显示的本机网址。结束时在终端按 `Ctrl+C`。

## 三个可以试的操作

1. 在「安排变更」下展开原文，核对组会从三点改为四点的过程。
2. 切换到「按会话」，搜索“报告”，查看离截止时间还有多久。
3. 在「待办事项」中勾选一项，再到「已处理」中取消勾选。

## 数据说明

演示入口仅使用虚构消息，点击扫描或采集也不会读取真实微信。无需登录或配置 API。演示使用临时目录，正常退出后会清理文件。浏览器可能保留已处理状态。主动配置并确认外部模型调用时会发送所选示例文本，费用由服务提供方收取。

[项目主页](https://github.com/DDDelicious/WeChat-Digest) · [反馈问题](https://github.com/DDDelicious/WeChat-Digest/issues/new/choose)

请勿在公开反馈中附上真实聊天记录、密钥或个人信息。
