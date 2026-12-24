# 工具说明

## 新会话的准备

```bash
tools/setup.sh                    # 安装 colab 和 grok
tools/login.sh status
tools/login.sh grok               # 把网址和代码给用户，用户批准即可
tools/login.sh colab              # 把 Google 官方授权链接给用户
tools/login.sh colab-code 授权码   # 用户登录后给的一次性授权码
```

环境的 Allowed domains 需要有：`x.ai`、`auth.x.ai`、`accounts.x.ai`、`cli-chat-proxy.grok.com`、`grok.com`、
`api.x.ai`、`colab.research.google.com`、`*.colab.dev`（Colab 机器的地址，每次不同，只能用通配符，要在网页设置里手动加）。

`api.x.ai` 只供 Grok Build 用会员登录生图和生视频。不要在 Network secrets 里给它存 key：代理会用那条 key 覆盖会员登录信息，
生图就会报 “incorrect API key”。

## Gemini

```bash
tools/ai/gemini.py ask "问题" -f 文件
tools/ai/gemini.py code "需求" -f player.gd -o out.gd
git diff | tools/ai/gemini.py review -
tools/ai/gemini.py review - -m gemini-4-carbon --thinking high   # 最强，也最贵
tools/ai/gemini.py image "提示词" -o a.png --size 1K --transparent --approve-usd 0.05
tools/ai/gemini.py models                                         # 免费，检查模型名是否还有效
```

| 模型 | 用途 | 价格（美元，2026-12-24 官方价目） |
|---|---|---|
| `gemini-helium` | 默认 | 每百万 token 输入 1.5、输出 7.5，有免费档 |
| `gemini-4-neon` | 较难的工程问题 | 3 / 15 |
| `gemini-4-carbon` | 最难的工程问题 | 4 / 20 |
| `gemini-nano-banana-3` | 默认生图 | 1K 0.034、2K 0.050、4K 0.113、8K 0.340 每张 |
| `gemini-3-pro-image` | 复杂版式和文字 | 1K/2K 0.134、4K 0.24 每张 |

## Grok（会员额度）

```bash
git diff | tools/ai/grok.py review -
tools/ai/grok.py code "需求" --cwd 目录 --write    # 允许改文件，不允许执行命令
tools/ai/grok.py image "提示词" -o a.jpg --aspect 16:9
tools/ai/grok.py image "把天空改成黄昏" --ref a.jpg -o b.jpg
tools/ai/grok.py video "镜头缓慢推进" --ref a.jpg -o c.mp4
```

官方说明：各档付费会员共用一个每周额度，Grok 和 Grok Build 都从里面扣；自动充值默认关闭，可在 grok.com/dashboard 查看。
Grok Build 的生图和生视频不对免费档和 X Basic 开放。

## Colab

```bash
tools/colab/colab_job.py run 任务名 --recipe blender --upload scene.blend \
    --cmd 'blender_render scene.blend 1 48' --max-minutes 60 --max-units 2
tools/colab/colab_job.py status
tools/colab/colab_job.py rescue 任务名
tools/colab/colab_job.py cleanup --stop all
```

| 配方 | 内容 | 最低显存 | 状态 |
|---|---|---|---|
| `smoke` | 只检查显卡 | 0 | 2026-12-24 在 T4 上测通，约 1 分钟，已确认释放 |
| `blender` | Blender Cycles | 8 GB | 未在真机验证 |
| `diffusers` | Stable Diffusion、SDXL、FLUX | 15 GB | 未在真机验证 |
| `comfyui` | ComfyUI 工作流（API 格式） | 15 GB | 未在真机验证 |
| `trellis2` | 图片转 3D | 24 GB，需要 A100 或 G4 | 未在真机验证 |
| `mocap` | 视频转全身 3D 关键点，不是绑定好的动画 | 8 GB | 未在真机验证 |

配方只在用到时才安装。`--cmd` 在上传目录里执行，结果写到 `$OUT`。

每小时计算单元：T4 实测 1.32；第三方测得 L4 约 1.8、A100 约 5.4、G4 约 8.7。Google 没有公布速率表，脚本会在拿到机器后读取真实速率，超出 `--max-units` 就立刻释放。
Google AI Pro 每月含 200 个计算单元，用完退回免费档，不会自动扣费。

官方 Colab MCP Server 需要在同一台机器上用浏览器打开 Colab 网页并连接 localhost，纯云端环境接不上，所以这里用命令行。

故障测试（不连接 Colab）：`python3 -m unittest discover -s tools/colab/tests`

## 实测记录（2026-12-24）

| 项目 | 结果 |
|---|---|
| Gemini 问答、写代码、审查 | 通过 |
| Gemini 生图 | 未测（收费，需先征得同意） |
| Grok 写代码、审查（会员登录，SuperGrok） | 通过；审查约 2 分钟，不要设太短的 `--timeout` |
| Grok 生图（会员登录） | 通过，1280×720；Network secrets 里存有 `api.x.ai` key 时会失败 |
| Grok 生视频 | 未测 |
| Colab T4 最小任务 | 通过，已确认释放 |
| Colab 中途终止（CPU 真机） | 通过，先保存结果再释放 |
| Colab 控制进程被强杀（CPU 真机） | `rescue` 能取回结果；没人管的机器会自行释放，但未取回的结果会丢 |
| Blender、diffusers、ComfyUI、Trellis、动捕配方 | 未在真机验证 |
