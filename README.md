# Coco Glance · Coco 功能改造版｜Rust 加速、透明指引与可调观察间隔

**Coco Glance（一瞥）** 是基于 [Coco](https://github.com/collaborative-agents/coco) 的独立分支。它在你操作电脑时观察任务变化，需要提示时，把一句建议和指向目标的箭头放在当前窗口上。你可以复制建议、给出反馈，或把问题带进聊天继续处理。

**An independent fork of Coco** with Rust-accelerated screen processing, transparent on-screen guidance, tunable observation timing and opt-in screenshot indexing. The desktop runs on Electron and React, with Python services for sensing and assistance.

[从源码启动](#从源码启动) · [配置建议](#配置建议) · [Rust 加速](#rust-加速) · [macOS 签名与更新](#macos-签名与更新) · [English guide](#english-guide)

## 与原版有什么不同

| 你关心的体验 | Glance 的改动 |
| --- | --- |
| 找到操作位置 | 透明浮层只显示提示文字、操作按钮和可用的定位箭头。坐标缺失、箭头过短或与标签重叠时省略箭头。点赞或点踩后，提示自动收起。 |
| 更快发现变化 | 定时观察的最短间隔从 5 秒降到 **1 秒**，默认仍为 60 秒。上一次观察还没完成时跳过本轮，避免截图排队。 |
| 减少后台内存 | 可搜索的截图历史改为**默认关闭**。聊天和即时建议可以独立使用。菜单和气泡等辅助窗口按需创建，隐藏 30 秒后释放。 |
| 处理高频画面 | 本分支用 Rust 扩展计算画面变化、处理遮罩和编码 JPEG。未安装扩展时，自动使用 NumPy 和 Pillow。 |
| 兼容模型网关 | Health 检查的输出预算从 8 调到 64 tokens，减少兼容接口因参数过小而拒绝测试请求的情况。 |
| 本机升级 | Apple Silicon 本地构建可复用独立钥匙串中的签名。更新前核验应用标识、证书和后台服务，身份不符时停止，替换失败时回滚。 |

Rust 感知模块和打包支持已在本分支的 [感知改造](https://github.com/Babylonehy/coco/commit/7f8356256b8ed1da6a891602f392cdabd08ff15c) 与 [原生模块打包](https://github.com/Babylonehy/coco/commit/ebe7741d815c572c6cf597ff2b8ec4227d56b187) 中引入。本次在此基础上调整了观察调度、提示交互、内存管理和签名流程。

## 从源码启动

准备 [uv](https://docs.astral.sh/uv/)、Python 3.12 和 [Node.js 22](https://nodejs.org/)。要启用原生感知加速，再安装 [Rust 稳定版和 Cargo](https://rustup.rs/)。下列命令从本分支安装，原版发布包不包含本分支的全部改动。

```bash
git clone https://github.com/Babylonehy/coco.git
cd coco
uv sync --locked

# 可选。安装并验证 Rust 模块。没有 Rust 时跳过这两行。
uv pip install --no-deps --force-reinstall lib/sensing/native
uv run --no-sync python -m sensing.native_smoke

cd desktop
uv run --no-project npm ci
uv run --no-project npm --prefix release/app ci
uv run --no-project npm start
```

首次启动时，在 **Settings → Models** 选择模型和服务地址。屏幕理解模型需要支持图片输入。打开 **Settings → Health**，检查屏幕理解和 Tutor 两项的服务与模型是否都能连接。健康检查会发送测试请求，其中包含一张测试图片。

## 配置建议

| 目标 | 设置位置 | 建议 |
| --- | --- | --- |
| 快速试用 | Settings → General → Timing intervals → Observer check interval | 设为 `1` 秒并保存。可选范围为 1–600 秒。切换任务或进行实际操作后观察提示。 |
| 控制模型调用成本 | 同上 | 先保留默认的 `60` 秒。间隔越短，活跃时可能发送的图像请求越多。 |
| 节省内存 | Settings → Memory → Save searchable screenshot history | 保持关闭。已有用户会沿用保存过的选择，升级时请核对开关。 |
| 搜索之前的屏幕内容 | 同上 | 打开后，StreamEmbed 会对采样截图建立索引。默认每 5 秒采样一次，本地索引模型可能占用数 GB 内存。 |

**1 秒是检查间隔。** 它不保证每秒都产生建议，也不保证模型在 1 秒内返回。空闲、画面未变或上一次请求仍在执行时，观察器可以跳过本轮。屏幕采集、主动观察、历史采样是三个独立设置。

屏幕历史工作进程在没有新画面或查询时会退出，等待时长取 90 秒和两次采样间隔中的较大值。新画面或搜索可重新启动它。macOS 每 2 秒检查一次进程的物理内存占用，连续 3 次超过 7.5 GiB 时暂停索引。短时峰值可能超过这个值。要重试，请关掉历史开关再打开，或重启感知服务。详见[屏幕历史说明](lib/screen_history/README.md)。

直接运行后端时可用以下环境变量。桌面端已有的历史开关设置优先。

| 变量 | 用途 |
| --- | --- |
| `COCO_TIMING_CONFIG_PATH` | 指定各服务共享的时间参数 JSON 文件，详见[观察与休眠机制](lib/sensing/README.md)。 |
| `COCO_SCREEN_HISTORY_ENABLED=1` | 为直接启动的服务启用可搜索截图历史。 |
| `COCO_SCREEN_HISTORY_DIR` | 指定截图与索引的保存位置。 |
| `COCO_REQUIRE_NATIVE_ACCEL=1` | 打包时要求 Rust 扩展可用，缺失或构建失败就停止。 |
| `COCO_SKIP_NATIVE_ACCEL=1` | 跳过本地原生模块构建。不要与强制启用选项同时设置。 |

## Rust 加速

[`_sensing_native`](lib/sensing/native/) 是通过 PyO3 接入 Python 的 Rust 扩展。它在 64 × 36 的灰度网格上比较相邻帧，排除配置的遮罩区域，并将 BGRA 或 RGB 画面编码成 JPEG。计算时释放 Python GIL。聊天、模型请求与桌面界面仍由 Python 和 Electron 负责。

如需更新 Rust 工具链，可在通过 rustup 安装的环境中执行 `rustup update stable`。修改 Rust 源码后，重新运行上方的安装和验证命令。验证输出应包含 `backend=rust`。打包 Apple Silicon 服务时，在 `desktop/` 目录执行以下命令。

```bash
COCO_REQUIRE_NATIVE_ACCEL=1 uv run --no-project npm run build:services
uv run --no-project ./service-dist/coco-services/sensing-server --native-smoke-test
```

## macOS 签名与更新

本地签名版沿用 **coco Fixed.app** 的应用名。首次签名使用独立的 `Coco-Fixed-Signing` 钥匙串。新装使用通用标识，已有本地副本升级时沿用原标识。该渠道关闭上游自动更新，以免被不同签名的包覆盖。

- **首次打包**请按[本地签名与安装步骤](desktop/README.md#updating-the-local-coco-fixed-build-on-apple-silicon)创建签名并安装。请保留钥匙串和密码。
- **后续更新**先退出应用，在 `desktop/` 运行 `uv run --no-project npm run update:fixed`。如果 Python 或 Rust 有改动，先重建服务。
- 从临时签名迁移、丢失密钥或重置系统隐私设置后，macOS 可能要求重新授权。签名一致性检查无法替代实际权限检查，请在 **Settings → Health** 核对。此本机签名流程不提供 Apple Developer ID 公证。

## English guide

Clone **`Babylonehy/coco`** and follow the [source setup](#从源码启动) with Python 3.12, uv and Node.js 22. The two optional Rust commands install the PyO3 extension and verify frame comparison and JPEG encoding. The Python fallback runs without Cargo.

1. Choose a vision-capable model in **Settings → Models**. Check the model and service connections in **Settings → Health**.
2. Set **General → Timing intervals → Observer check interval** to 1–600 seconds. The default is 60 seconds. A busy observer skips a tick. The interval does not set model latency.
3. Leave **Memory → Save searchable screenshot history** off for live suggestions without the local indexer. Turn it on to search past screenshots. See [memory limits](lib/screen_history/README.md) and [local signing](desktop/README.md#updating-the-local-coco-fixed-build-on-apple-silicon).

Click the avatar to chat, press **Command + Shift + Space** to include a screenshot on macOS, or enable voice activation to say “Hey Coco”. The observer identifies opportunities to help. The execution agent uses [pi](https://github.com/earendil-works/pi) for computer and browser tasks.

## 数据与隐私 · Privacy

屏幕录制允许读取画面，辅助功能可以监测输入和控制应用。仅向你信任的构建授予这些权限。关闭历史索引后，即时屏幕理解仍可能向所选模型服务发送截图。若要让画面留在本机，请配置本地模型。

Screen understanding sends screenshots to the configured model provider even when searchable history is off. For local processing, use a local model. See [Privacy](PRIVACY.md), [local deployment](lib/personalization/README.md) and [desktop development](desktop/README.md). The [v2 export and import API](lib/proactive_tutor/proactive_tutor/data_transfer.py) supports preview, merge and overwrite operations.

## Credits and license

Coco Glance is an independent adaptation of [Coco](https://github.com/collaborative-agents/coco). Thanks to Long Lin for the avatar design. The overlay adapts label and arrow geometry from [MiniSkydive](desktop/assets/licenses/MiniSkydive.txt). The repository is licensed under [Apache 2.0](LICENSE).

[Original research blog](https://nvlabs.github.io/deep-personalization/) · [Paper](https://arxiv.org/abs/2611.13457) · [On-device engine](https://github.com/mit-han-lab/cti-engine) · [Data](https://huggingface.co/collaborative-agents) · [GUM](https://github.com/GeneralUserModels/gum)


## Citation

If you use Coco in your research, please cite:

```bibtex
@article{shao2026deep,
  title={Deep Personalization: Continuous Context Observation for Local Proactive Agents},
  author={Shao, Yijia and Bian, Song and Guo, Junxian and Jiang, Jindong and Dong, Zhen and Mao, Huizi and Yang, Diyi and Han, Song},
  journal={arXiv preprint arXiv:2611.13457},
  year={2026}
}

@software{coco2026,
  title        = {Coco: Proactive Co-Assistant Through Continuous Context Observation},
  author       = {Shao, Yijia and Wang, Yihan, Wang, Haowen, and Yang, Diyi},
  year         = {2026},
  url          = {https://github.com/collaborative-agents/coco},
  note         = {Proactive co-assistant that senses computer-use context and offers timely help, running fully on-device.}
}
```
