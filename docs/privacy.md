# OrchLedger data use · 数据使用说明

Applies to the five-skill edition distributed from [plugins/orchledger](../plugins/orchledger) and the skills-only ZIPs in v0.7.0.

The skills contain text instructions and static assets. They run no service, collect no telemetry, open no network connections and require no OrchLedger account, credentials or external API. There is no OrchLedger server holding project data.

Your AI client may send prompts and the project context it reads to its model provider under the client's settings and policies. Its own tools may read files, run tests or write changes with your permission. Project tests may themselves access other services. Share only necessary context. Exclude credentials, personal data and unrelated source code from handoffs.

A handoff you choose to save stays in the project. Removing the plugin leaves project files intact. Manage those files, chat history and client permissions in the project or client. The separate opt-in local integration can also store task records under `.orch/` and use local tools. See the [guide](guide.md).

[Support and questions](https://github.com/Chris-Xie369/orchledger/issues) are public. Remove sensitive details before posting.

## 中文

适用于 v0.7.0 的[五技能插件](../plugins/orchledger)和纯技能压缩包。它们只含说明和静态文件，无后台服务、遥测、网络请求或额外账号。项目没有收集用户代码的服务器。

AI 客户端可能按自身设置将对话及读取的项目内容发送给模型服务商。客户端可在授权范围内读写文件或运行测试，项目测试本身也可能联网。交接单只保留必要信息，避免写入密钥、个人资料或无关源码。

自愿保存的交接单留在项目中，卸载插件会保留项目文件。请在原项目或客户端管理文件、聊天记录和权限。另选[本地增强版](guide.zh-CN.md)时可使用本地工具并在 `.orch/` 保存任务记录。[反馈区](https://github.com/Chris-Xie369/orchledger/issues)公开可见，请先删除敏感内容。
