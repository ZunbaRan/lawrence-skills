# lawrence-skills

Public skill collection for Lawrence (WiseLaw AI).

## Included Skills

| Skill | Directory | Description |
| --- | --- | --- |
| `lawrence-feishu-onboarding-alma` | `skills/lawrence-feishu-onboarding-alma/` | Alma CLI / Wiselaw客服 Copilot 专用版：保留全部 6 份参考手册、6 张预置示范图与 `render_feishu_mock.py` 飞书 UI 现场拼图引擎，通过 `images` JSON 字段交由客服网关卡片预览与审批后图文外发。 |
| `lawrence-feishu-onboarding` | `skills/lawrence-feishu-onboarding/` | 飞书全场景（普通群 / 话题群 / 1:1 私聊）试用引导与能力介绍，含无水印飞书仿真 UI 现场拼图引擎、双图文发送引擎、6 张手机竖屏友好示范图与渠道 10 分钟演示剧本。 |
| `lawrence-whatsapp-guide` | `skills/lawrence-whatsapp-guide/` | Everyday WhatsApp user guide for Lawrence (English & Traditional Chinese `zh-HK` only, 1:1 & group), aligned with real WhatsApp gateway behavior — includes 10 compact mobile WhatsApp screenshots, pre-built genuine OOXML Track Changes sample redlines, and an on-the-fly authentic WhatsApp UI mockup renderer (Light & Dark). |
| `product-feedback` | `skills/product-feedback/` | 向 WiseLaw 产品团队提交脱敏的 Lawrence 缺陷报告（Bug）、功能需求（Feature Request）或体验反馈（含本地密钥拦截、脱敏 Trace 采集与两步人工确认发送）。 |
| `safe-room` | `skills/safe-room/` | 按需脱敏专案室与转交（`/脱敏转交`）：一键拉起专属保密群并预绑定隔离工作区，在本地对中英繁三语（新加坡 / 香港 / 内地）合同执行无损 OOXML 脱敏、自动生成《代号对照表》，并在交付时于本地自动填回真实名称与原排版（含 Word 修订痕迹与批注），实现云端推理零明文回流。 |

## Installation

Install a skill from this repository via the Lawrence CLI:

```bash
# Install into a workspace
lawrence skill install ZunbaRan/lawrence-skills --skill lawrence-feishu-onboarding -w <ws-id>
lawrence skill install ZunbaRan/lawrence-skills --skill lawrence-whatsapp-guide -w <ws-id>
lawrence skill install ZunbaRan/lawrence-skills --skill product-feedback -w <ws-id>
lawrence skill install ZunbaRan/lawrence-skills --skill safe-room -w <ws-id>

# Or install globally (admin)
lawrence skill install ZunbaRan/lawrence-skills --skill lawrence-feishu-onboarding --scope global
lawrence skill install ZunbaRan/lawrence-skills --skill lawrence-whatsapp-guide --scope global
lawrence skill install ZunbaRan/lawrence-skills --skill product-feedback --scope global
lawrence skill install ZunbaRan/lawrence-skills --skill safe-room --scope global
```

> Note: `skills/product-feedback/config.json` ships with empty placeholder fields; configure your own Feishu Bot / Bitable webhook locally after installation.
