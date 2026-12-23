<div align="center">

<img src="docs/assets/minichat-banner.svg" width="100%" alt="MiniChat · 想起你的时候，主动聊一句。">

<h1><img src="views/mini/icon.png" alt="" width="40" height="40" align="absmiddle"> 主动私聊 MiniChat</h1>

让 AstrBot 记得你们聊到哪儿，也知道什么时候该让你歇一会儿。

<a href="https://github.com/Mitchell7627/astrbot_plugin_mitchell_minichat/releases/latest"><img alt="下载稳定版" src="https://img.shields.io/github/v/release/Mitchell7627/astrbot_plugin_mitchell_minichat?label=MiniChat&amp;style=flat-square&amp;color=7865af"></a>
<a href="https://github.com/AstrBotDevs/AstrBot"><img alt="AstrBot 4.29.0 及以上" src="https://img.shields.io/badge/AstrBot-4.29.0%2B-596997?style=flat-square"></a>
<a href="LICENSE"><img alt="MIT-NC 非商业许可" src="https://img.shields.io/badge/License-MIT--NC-916047?style=flat-square"></a>

[下载安装](https://github.com/Mitchell7627/astrbot_plugin_mitchell_minichat/releases/latest)　·　[配置指南](docs/configuration.md)　·　[版本变化](CHANGELOG.md)　·　[报告问题](https://github.com/Mitchell7627/astrbot_plugin_mitchell_minichat/issues/new?template=bug_report.yml)　·　[提个建议](https://github.com/Mitchell7627/astrbot_plugin_mitchell_minichat/issues/new?template=feature_request.yml)

<a href="https://count.getloli.com/@mitchell7627-minichat">
  <img src="https://count.getloli.com/@mitchell7627-minichat?theme=moebooru&amp;padding=6&amp;offset=0&amp;align=bottom&amp;scale=0.85&amp;pixelated=1&amp;darkmode=auto" width="680" alt="猫娘举牌访问计数">
</a>

</div>

## 一段对话，三种安排

| 你说的话 | MiniChat 会怎样处理 |
| --- | --- |
| 「我去吃饭啦」 | 记下这次活动。有合适的话题时，可以接着聊今天的事。你说吃完了，就结束这次活动。 |
| 「十二点多再吃吧」 | 当作今天的大致饭点。不会凭这句话设成十二点整的闹钟，也不会改掉平常的习惯。 |
| 「明天下午三点提醒我开会」 | 尝试登记跨日约定。在「安排」里能核对日期和时间，也可以在聊天中改期或取消。 |

**首页的「下次判断」代表下一次看看是否适合开口。** 如果你已经睡下、刚发来新消息，或者这轮生成的话缺少依据，MiniChat 可以跳过。约定有自己的提醒时间。

<p align="center">
  <img src="docs/assets/overview.png" width="31%" alt="首页，查看下次判断时间和最近约定">
  <img src="docs/assets/habits.png" width="31%" alt="夜间模式，查看习惯与学习方式">
  <img src="docs/assets/review.png" width="31%" alt="发前自检，查看依据和实际发送段数">
</p>

<p align="center"><sub>面板实拍，使用模拟会话。点击图片可放大。</sub></p>

## 第一次使用

适用于 **AstrBot 4.29.0 及以上版本的 QQ 私聊**。先接好 `aiocqhttp` 适配器，确认普通对话能正常使用模型。

1. 在 AstrBot 插件管理中从下方仓库安装，或在 [Releases](https://github.com/Mitchell7627/astrbot_plugin_mitchell_minichat/releases/latest) 下载带版本号的 ZIP。
   ```text
   https://github.com/Mitchell7627/astrbot_plugin_mitchell_minichat.git
   ```
2. 在要启用的 QQ 私聊里发 `/sid`，将完整结果填进「监听的会话」。默认列表为空。只填你有权管理、对方愿意接收主动消息的会话。
3. 在插件配置中检查「启动后自动开口」。默认开启，有效会话启动后约一分钟可能收到消息。只想试界面时，先关闭自动开口，再保存并重载。
4. 在 AstrBot 的「扩展功能」打开 **主动私聊 MiniChat**，也可在运行 AstrBot 的机器访问 `http://127.0.0.1:7627`。到「安排」里点「生成预览」试语气。预览会用模型，「立即发送」才会把这次操作的消息发给对方。

> [!TIP]
> 从旧版升级前，请备份插件配置与数据目录。新建约定、催睡与饭点均按香港时间（UTC+8）计算，旧约定保留原时间戳。原来的「频率」已移到 **设置 → 聊天频率**。想少收几条消息，可以先选「偶尔聊」，再调连续未回复上限。

## 你可以交给它什么

| 入口 | 常用操作 |
| --- | --- |
| **首页** | 看当前活动、最近约定、上次主动和最近三条动态。 |
| **安排** | 纠正在场状态，查看活动、待睡和提醒，排查判定，撤销仍然有效的操作。 |
| **自检** | 查最近的普通主动尝试，展开看当时的依据、生成意图、过滤原因和实际送达段数。 |
| **习惯** | 查看互动偏好和作息，标记喜欢、避开或忘记。早餐、午餐、晚餐分别控制，默认都不发送习惯提醒。 |
| **设置** | 搜索分类，调整频率、在外与返回、睡眠免打扰、约定、分段和提示词。切页保留草稿，保存只提交当前分类。 |

普通主动消息沿用所选角色和近期对话。程序会检查重复催促、时间错位和缺少依据的场景，尽量避免把角色自己的建议当成你已经做过的事。普通聊天也有独立的上下文与草稿清理。识别可能出错，重要事项请另设可靠提醒。

## 学习与模型用量

**默认本地学习。** 各会话分开统计，习惯只作参考。你可以在「习惯 → 学习方式」切换模式。智能和深入模式会把筛选后的短片段和统计信息交给配置的模型，片段仍可能包含生活细节。

| 操作 | 额外模型请求 |
| --- | --- |
| 本地统计习惯、时间采样、看面板、明确规则判断 | 这些操作本身为 0 次。普通对话仍可能使用 AstrBot 的模型。 |
| 习惯复核 | 本地 0 次。智能每会话每天最多 1 次，深入最多 3 次，两次至少相隔 4 小时。 |
| 活动语义识别 | 同一会话连续到来的有效片段在约 500 毫秒内合并。明确规则和取消直接处理。 |
| 模糊活动、模糊约定 | 两类复核分别限额，默认每小时上限为 6 次和 4 次。 |
| 主动生成、预览和提醒 | 实际请求模型时计费。即使结果被过滤，已经发出的请求仍有消耗。 |

实际 token 数取决于模型、历史长度和角色提示词。插件在 `model_usage.json` 汇总直接请求，部分服务商不返回完整用量。详见[用量与数据说明](docs/configuration.md#模型用量与数据)。

## 反馈与使用须知

请在 GitHub [报告错误](https://github.com/Mitchell7627/astrbot_plugin_mitchell_minichat/issues/new?template=bug_report.yml) 或 [提交建议](https://github.com/Mitchell7627/astrbot_plugin_mitchell_minichat/issues/new?template=feature_request.yml)。请写明版本、时间、简化后的对话顺序、预期和实际结果。截图先遮住账号、会话 ID、密钥及私人内容。

<details>
<summary><strong>使用前请了解</strong></summary>

- 在取得必要授权后使用。请尊重对方的作息、隐私和停止接收消息的意愿。
- 网络故障、平台限制、模型误判或服务重启都可能造成漏发、重复或延迟。请勿将它作为紧急事务的唯一通知渠道。
- 独立面板能够查看状态、修改设置和触发真实消息。默认仅本机访问，请妥善保护面板密码和备份。
- 首页的猫娘计数图片由第三方提供，加载图片与插件运行相互独立。

</details>

### 下载校验

Release 附件中的 `.zip.sha256` 用于检查 ZIP 是否与发布时一致，无需将校验文件装进 AstrBot。[查看校验、回滚和测试方法](docs/validation.md)。

### 使用许可

从 **v0.4.0** 起，本项目采用 [MIT-NC 非商业许可](LICENSE)。允许依照许可非商业使用、修改与分发，须保留版权和许可文本。商业使用需事先获得权利人的书面授权。旧版本沿用各自随附的许可，第三方图像权利归原权利人。
