# lawrence-skills

Public skill collection for Lawrence (WiseLaw AI).

## Included Skills

| Skill | Directory | Description |
| --- | --- | --- |
| `lawrence-feishu-onboarding` | `skills/lawrence-feishu-onboarding/` | 飞书全场景（普通群 / 话题群 / 1:1 私聊）试用引导与能力介绍，含无水印飞书仿真 UI 现场拼图引擎、双图文发送引擎、6 张手机竖屏友好示范图与渠道 10 分钟演示剧本。 |
| `product-feedback` | `skills/product-feedback/` | 向 WiseLaw 产品团队提交脱敏的 Lawrence 缺陷报告（Bug）、功能需求（Feature Request）或体验反馈（含本地密钥拦截、脱敏 Trace 采集与两步人工确认发送）。 |

## Installation

Install a skill from this repository via the Lawrence CLI:

```bash
# Install into a workspace
lawrence skill install ZunbaRan/lawrence-skills --skill lawrence-feishu-onboarding -w <ws-id>
lawrence skill install ZunbaRan/lawrence-skills --skill product-feedback -w <ws-id>

# Or install globally (admin)
lawrence skill install ZunbaRan/lawrence-skills --skill lawrence-feishu-onboarding --scope global
lawrence skill install ZunbaRan/lawrence-skills --skill product-feedback --scope global
```

> Note: `skills/product-feedback/config.json` ships with empty placeholder fields; configure your own Feishu Bot / Bitable webhook locally after installation.
