# 外部 AI 与云端显卡

所有步骤都在云端容器里完成，不连接用户的本地电脑。工具说明见 `tools/README.md`。

## 什么时候用什么

| 需要 | 用 | 计费 |
|---|---|---|
| 平时写代码、改代码 | Claude 自己 | 无 |
| 复杂改动合并前的第二意见，或同一个 bug 修了两次仍未解决 | `tools/ai/grok.py review`，或 `tools/ai/gemini.py review` | Grok 用会员额度；Gemini 按量计费 |
| 一次读很多文件或很长的日志 | `tools/ai/gemini.py ask`（100 万 token 上下文） | 按量计费 |
| 概念图、海报、贴图参考 | `tools/ai/grok.py image` | 会员额度 |
| 短视频、动态参考 | `tools/ai/grok.py video` | 会员额度，消耗明显高于图片 |
| 透明底素材、精确改图、图中文字 | `tools/ai/gemini.py image` | 按量计费，每次都要先征得同意 |
| Blender 渲染、批量 SD / FLUX / ComfyUI、Trellis、视频动捕 | `tools/colab/colab_job.py` | Colab 计算单元 |
| CPU 几分钟就能完成的渲染、转换、动捕 | 直接在容器里跑 | 无 |

Gemini 和 Grok 的意见只作参考，采纳前要自己核对代码并跑测试。

## 花钱的规矩

- 不充值，不买计算单元，不开自动充值，不启用 Google Cloud 付费服务，不运行 `colab pay`。
- Gemini API 与 Google AI Pro 会员分开计费。生图或跑大任务前，先告诉用户大概花多少，得到同意后才能加 `--approve-usd`。脚本退出码 3 表示需要先问用户。不得自行填写金额绕过。
- Grok 只走会员登录，不使用 xAI API key，也不要自己写脚本调用 `api.x.ai`。只用 `grok-*` 模型，第三方模型会扣额外余额。每周额度用完就停下告诉用户。
- Colab 由脚本自动选最便宜的够用显卡，默认只会用 T4 或 L4。A100、G4、H100 要先问用户，再加 `--allow-premium`。
- 不要为了测试去逐个申请显卡。

## 凭证

- 不要让用户在对话里发 key 或密码。Gemini key 由网络代理自动加到请求里，脚本里不需要也不应该出现。
- Grok 和 Colab 的登录信息只存在容器的用户目录里，不得写进仓库、日志或对话。
- 新的云端会话是新容器，要先运行 `tools/setup.sh`，再用 `tools/login.sh` 请用户重新登录需要的那一项。
- 不要把含有密钥或他人隐私的文件发给 Gemini 或 Grok。Gemini 免费档的内容可能被 Google 用于改进产品。

## Colab 的规矩

- 跑任务一律用 `colab_job.py run`，不要手动 `colab new` 后忘记释放。
- 超过 10 分钟的任务放到后台运行。结束后用 `colab_job.py status` 确认没有机器还在计费。
- 控制进程被强制结束时，运行 `colab_job.py rescue 任务名`，它会先保存结果再释放显卡。
- 结果要写到 `$OUT`，并且做一份存一份，这样中断时只损失正在做的那一份。
