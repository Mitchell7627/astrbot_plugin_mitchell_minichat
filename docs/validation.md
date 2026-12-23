# 升级、校验与回滚

[首页](../README.md) · [配置指南](configuration.md) · [自动测试记录](https://github.com/Mitchell7627/astrbot_plugin_mitchell_minichat/actions/workflows/tests.yml)

## 下载后核对文件

从[正式发布页](https://github.com/Mitchell7627/astrbot_plugin_mitchell_minichat/releases/tag/v0.4.0)下载同名 ZIP 和 `.zip.sha256`。核对的是附件中的安装包，GitHub 自动生成的 Source code 压缩包内容布局不同。

**Windows PowerShell** 在下载目录运行以下命令。第一行输出的哈希值应与第二行的 64 位摘要一致，忽略大小写。

```powershell
Get-FileHash -Algorithm SHA256 .\astrbot_plugin_mitchell_minichat_v0.4.0.zip
Get-Content .\astrbot_plugin_mitchell_minichat_v0.4.0.zip.sha256
```

**Linux** 在两个文件所在的目录运行以下命令，确认输出包含 `OK`。

```bash
sha256sum -c astrbot_plugin_mitchell_minichat_v0.4.0.zip.sha256
```

不一致时先停止安装，检查文件名、版本和下载来源。校验文件只用于核对下载内容，无需装入 AstrBot。

## 从旧版升级

1. 记录当前版本、时区和下一条约定。暂停插件并备份旧版代码、AstrBot 的插件配置及插件数据目录。常见位置是 `data/config/` 和 `data/plugin_data/astrbot_plugin_mitchell_minichat/`，容器安装请核对实际挂载目录。
2. 通过 AstrBot 更新同名插件，避免同时运行两份。核对宿主时间和时区，尤其是跨日提醒。想先静默验证时请关闭启动后自动开口，使用隔离测试会话。
3. 重载后检查版本、会话列表、未完成约定、免打扰和习惯学习方式。三餐习惯提醒按餐开启。旧版配置可能覆盖新安装的默认值。
4. 如果异常，停用新版，恢复同一次备份的旧代码、配置和数据，再重载并核对排程。恢复旧数据会丢失备份之后的变化，请先另存当前数据。

## 离线复测

在 Python 3.12 虚拟环境中进入仓库根目录。浏览器测试需要 Chromium，脚本语法检查需要 Node.js。

```bash
python -m pip install -r requirements-dev.txt
python -m playwright install chromium
python -m pytest -q
python tools/run_legacy.py
python -m ruff check --select F tests tools
python -m ruff check --select F --ignore F401 core/runner.py core/panel_api.py
node --check views/mini/app.js
node --check views/mini/theme.js
```

Linux 首次安装可用 `python -m playwright install --with-deps chromium` 补齐系统依赖。历史回归单独运行，避免它的宿主替身影响常规测试。

测试覆盖约定、睡眠、活动、习惯、异步消息、分段和面板操作。模型与发送使用替身。实际人格表现、模型账单、QQ 到达情况和第三方插件组合需要结合运行环境判断。

[反馈问题](https://github.com/Mitchell7627/astrbot_plugin_mitchell_minichat/issues/new?template=bug_report.yml)时请附插件和宿主版本、时区、去除身份信息的对话顺序及复现步骤。请勿提交完整聊天、数据文件、密码或令牌。
