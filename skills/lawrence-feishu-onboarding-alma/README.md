# lawrence-feishu-onboarding-alma

Alma CLI + Wiselaw客服 Copilot 网关适配版飞书渠道引导与图文示范技能。

- 完整保留 `lawrence-feishu-onboarding` 的 6 份参考手册、6 张预置高清图及 `scripts/render_feishu_mock.py`（1:1 飞书 / Word UI 现场拼图引擎）。
- 移除了 Lawrence 运行时专用的 `lawrence gateway send` 与 `lark-cli` 直发脚本，改为通过 JSON `images` / `updatedImages` 字段交由 [wiselaw-support-gateway](https://github.com/ZunbaRan/wiselaw-support-gateway) 在话题群卡片预览并经人工确认后图文外发。
