# DragonDive 模型设置 · macOS

使用 [main 分支](https://github.com/malonginshanghai/MiniSkydive/tree/main) 编译的版本。旧版 R3 源码没有此菜单。

1. 点悬浮栏的钥匙图标，或进入设置中的 **API & Model**。
2. 在“模型”中选择服务。程序会填写接口地址和模型 ID。
3. 输入对应平台的 API Key，点 **保存并应用**。已配置过的服务可留空沿用。切换时会清空尚未保存的输入。
4. 用无敏感内容的测试窗口试一条只读指令，如“当前窗口显示了什么？”。保存成功仅说明配置已更新。真实请求还需要密钥有效、账号有模型权限且额度充足。

| 分组 | 服务与官方文档 | 预设模型 |
| --- | --- | --- |
| 国内 | [DeepSeek](https://api-docs.deepseek.com/guides/vision/) | `deepseek-flash` |
| 国内 | [阿里云百炼 · 通义千问](https://help.aliyun.com/zh/model-studio/vision) | `qwen3-vl-plus` |
| 国内 | [月之暗面 · Kimi](https://platform.kimi.com/docs/get-api-key) | `kimi-k2.6` |
| 国内 | [智谱](https://docs.bigmodel.cn/cn/guide/models/vlm/glm-4.6v) | `glm-4.6v` |
| 国际 | [OpenAI](https://developers.openai.com/api/docs/models/gpt-5.4-mini) | `gpt-5.4-mini` |
| 国际 | [Google Gemini](https://ai.google.dev/gemini-api/docs/openai) | `gemini-3.1-flash-lite` |
| 国际 | [Anthropic Claude](https://platform.claude.com/docs/en/api/openai-sdk) | `claude-sonnet-4-6` |

通义千问预设使用[北京地域的接口](https://help.aliyun.com/zh/model-studio/compatibility-of-openai-with-dashscope)。Kimi 预设使用中国站。Claude 使用 Anthropic 的 OpenAI 兼容接口。其他地域、代理或私有部署可选择“自定义接口”，填写支持图像的模型和 API 基地址。实时语音协议需使用对应的 WebSocket 地址。

## 密钥与数据

- 默认本地运行时按服务保存密钥。升级时旧密钥继续绑定原来保存的接口。清除只影响所选服务，切换模型前请先结束当前任务。
- 沿用应用原有的本地凭据文件，位于用户的应用支持目录，文件权限为 0600。文件为明文，勿分享、上传或提交。使用远程运行时前请确认该服务可信。
- 调用可能产生费用。指令、相关上下文和任务所需截图可能发送到所选服务。使用本地语音识别仍可能向模型发送转写后的指令。
- 若提示认证失败，请检查密钥、接口地域和模型权限。自定义服务需由用户确认接口的安全性、兼容性与可用性。

## English

Build from main, open the key icon or **Settings → API & Model**, choose a preset, enter its provider-specific API key and save. To reuse a saved key, leave the field blank. Qwen uses the Beijing endpoint and Kimi uses mainland China. The Claude preset uses Anthropic’s OpenAI compatibility layer. For a custom service, supply the endpoint and model ID. A successful save confirms the configuration change. Check access with a read-only request in a non-sensitive window.

Keep the local plaintext credential file private. Requests may include instructions, context and screenshots and may incur charges.
