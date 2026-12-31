<p align="center">
  <img src="assets/coco-glance.png" alt="Coco Glance" width="112">
</p>

# Coco Glance · 基于 Coco 的主动助手改造版，使用 Rust 加速屏幕感知

[English](README.md) · **简体中文**　 |　 [下载 Apple 芯片版](https://github.com/Babylonehy/coco-glance/releases/latest) · [从源码启动](#从源码启动) · [配置建议](#配置建议)

**Coco Glance 可以在你提问前给出下一步建议。** 它根据操作和画面变化判断你在做什么。有帮助的提示直接显示在当前窗口上，能确定目标时会用箭头指向对应的控件或代码行。你可以复制提示、继续聊天，或点赞、点踩后让它自动收起。

![透明建议用箭头指向 Python 代码中需要转换类型的输入语句](assets/screenshots/proactive.png)

*示例中的计时器在第 4 行报错，原因出在第 2 行。Python 的 input() 返回字符串，需要先转换为数字。截图由发行版的真实叠加层渲染，使用示例代码和预设建议。*

## 主动建议如何触发

1. **发现任务变化。** 获得授权后，Glance 结合键鼠活动和画面变化判断何时观察。电脑空闲、画面没变或上次观察尚未结束时，都可能跳过本轮。
2. **判断是否值得打断。** 屏幕理解模型分析当前任务，Tutor 判断建议是否有用。没有合适建议时，Glance 会保持安静。
3. **由你决定下一步。** 可以直接使用浮层，也可以点头像打开聊天。macOS 上按 **⌘ ⇧ Space** 可带截图提问。启用语音后，唤醒词仍是 “Hey Coco”。

<details>
<summary>查看新头像和首次使用界面</summary>

![Coco Glance 的欢迎页介绍主动建议和聊天入口](assets/screenshots/welcome.png)

</details>

## 与[原版 Coco](https://github.com/collaborative-agents/coco) 有什么不同

| 你关心的体验 | Glance 的改动 |
| --- | --- |
| 桌面头像和提示 | 头像可在 28–128 px 之间调整。macOS 26 及以上使用原生液态玻璃，旧版系统使用柔化背景。标题为 15 px，正文为 14 px。 |
| 建议位置 | 箭头指向目标，文字优先避开目标、鼠标和内容密集的区域。同一条自动建议只在一个位置展示，10 分钟内去重。 |
| 阅读时间 | 自动建议默认显示 20 秒。鼠标停在定位建议上或选中文字时暂停计时。点赞或点踩后立即收起。 |
| 更快发现变化 | 定时观察的最短间隔从 5 秒降到 **1 秒**，默认仍为 60 秒。上一次观察还没完成时跳过本轮，避免截图排队。 |
| 减少后台内存 | 可搜索的截图历史改为**默认关闭**。聊天和即时建议可以独立使用。菜单和气泡等辅助窗口按需创建，隐藏 30 秒后释放。 |
| 处理高频画面 | 本分支用 Rust 扩展计算画面变化、处理遮罩和编码 JPEG。未安装扩展时，自动使用 NumPy 和 Pillow。 |
| 兼容模型网关 | Health 检查的输出预算从 8 调到 64 tokens，减少兼容接口因参数过小而拒绝测试请求的情况。 |
| 本机升级 | Apple Silicon 本地构建可复用独立钥匙串中的签名。更新前核验应用标识、证书和后台服务，身份不符时停止，替换失败时回滚。 |

## 在 macOS 安装

从[发布页](https://github.com/Babylonehy/coco-glance/releases/latest)下载 **arm64 DMG** 和 `SHA256SUMS.txt`。在下载目录执行 `shasum -a 256 -c SHA256SUMS.txt`，结果为 OK 后打开镜像，把 **Coco Glance** 拖到“应用程序”。v0.2.3 公开包使用临时签名，未经过 Apple 公证。macOS 可能要求确认。

**已使用本机签名的 coco Fixed？** 请按[本机升级步骤](#macos-签名与更新)保留已有身份。公开 DMG 的签名身份不同，直接替换可能需要重新授权。

在 **Settings → Models** 选择支持图片的屏幕理解模型、Tutor 模型和服务地址。主动建议需要屏幕录制和辅助功能权限。录屏可读取画面，辅助功能可监测输入并控制应用，请只给信任的版本授权。打开 **Settings → Health**，核对两项服务和模型的连接状态。检查会发送少量测试请求，其中包含一张测试图片。

## 配置建议

| 目标 | 设置位置 | 建议 |
| --- | --- | --- |
| 调整桌面头像大小 | 右键头像 → **Avatar size**，或打开 **Settings → General → Avatar size** | 拖动滑块或头像右下角的手柄。默认 52 px，重启后保留上次设置。 |
| 快速试用 | Settings → General → Timing intervals → Observer check interval | 设为 `1` 秒并保存。可选范围为 1–600 秒。切换任务或进行实际操作后观察提示。 |
| 控制模型调用成本 | 同上 | 先保留默认的 `60` 秒。间隔越短，活跃时可能发送的图像请求越多。 |
| 节省内存 | Settings → Memory → Save searchable screenshot history | 保持关闭。已有用户会沿用保存过的选择，升级时请核对开关。 |
| 搜索之前的屏幕内容 | 同上 | 打开后，StreamEmbed 会对采样截图建立索引。默认每 5 秒采样一次，本地索引模型可能占用数 GB 内存。 |

**1 秒是检查间隔。** 实际响应耗时取决于模型和网络，一次检查也可能没有建议。空闲、画面未变或上一次请求仍在执行时，观察器可以跳过本轮。屏幕采集、主动观察、历史采样是三个独立设置。

屏幕历史工作进程在没有新画面或查询时会退出，等待时长取 90 秒和两次采样间隔中的较大值。新画面或搜索可重新启动它。macOS 每 2 秒检查一次进程的物理内存占用，连续 3 次超过 7.5 GiB 时暂停索引。短时峰值可能超过这个值。要重试，请关掉历史开关再打开，或重启感知服务。详见[屏幕历史说明](lib/screen_history/README.md)。

直接运行后端时可用以下环境变量。桌面端已有的历史开关设置优先。

| 变量 | 用途 |
| --- | --- |
| `COCO_TIMING_CONFIG_PATH` | 指定各服务共享的时间参数 JSON 文件，详见[观察与休眠机制](lib/sensing/README.md)。 |
| `COCO_SCREEN_HISTORY_ENABLED=1` | 为直接启动的服务启用可搜索截图历史。 |
| `COCO_SCREEN_HISTORY_DIR` | 指定截图与索引的保存位置。 |
| `COCO_REQUIRE_NATIVE_ACCEL=1` | 打包时要求 Rust 扩展可用，缺失或构建失败就停止。 |
| `COCO_SKIP_NATIVE_ACCEL=1` | 跳过本地原生模块构建。不要与强制启用选项同时设置。 |

**隐私提醒。** 关闭截图历史后，即时屏幕理解仍可能向所选模型服务发送截图。如需在本机处理画面，请使用本地模型。详见[隐私说明](PRIVACY.md)、[本地部署](lib/personalization/README.md)和[数据迁移接口](lib/proactive_tutor/proactive_tutor/data_transfer.py)。

## 从源码启动

准备 [uv](https://docs.astral.sh/uv/)、Python 3.12 和 [Node.js 22](https://nodejs.org/)。要启用原生感知加速，再安装 [Rust 稳定版和 Cargo](https://rustup.rs/)。下列命令从本分支安装，原版发布包不包含本分支的全部改动。

```bash
git clone https://github.com/Babylonehy/coco-glance.git
cd coco-glance
uv sync --locked

# 可选。安装并验证 Rust 模块。没有 Rust 时跳过这两行。
uv pip install --no-deps --force-reinstall lib/sensing/native
uv run --no-sync python -m sensing.native_smoke

cd desktop
uv run --no-project npm ci
uv run --no-project npm --prefix release/app ci
uv run --no-project npm start
```

## Rust 加速

[`_sensing_native`](lib/sensing/native/) 是通过 PyO3 接入 Python 的 Rust 扩展。它在 64 × 36 的灰度网格上比较相邻帧，排除配置的遮罩区域，并将 BGRA 或 RGB 画面编码成 JPEG。计算时释放 Python GIL。聊天、模型请求与桌面界面仍由 Python 和 Electron 负责。

如需更新 Rust 工具链，可在通过 rustup 安装的环境中执行 `rustup update stable`。修改 Rust 源码后，重新运行上方的安装和验证命令。验证输出应包含 `backend=rust`。打包 Apple Silicon 服务时，在 `desktop/` 目录执行以下命令。

```bash
COCO_REQUIRE_NATIVE_ACCEL=1 uv run --no-project npm run build:services
uv run --no-project ./service-dist/coco-services/sensing-server --native-smoke-test
```

## macOS 签名与更新

首次构建请按[本机签名与安装步骤](desktop/README.md#updating-coco-glance-on-apple-silicon)创建并保存专用钥匙串。升级时先退出应用，把已签名的 `coco Fixed.app` 或 `Coco Glance.app` 留在仓库目录旁，在 `desktop/` 运行 `uv run --no-project npm run update:fixed`。如果 Python 或 Rust 有改动，先重建服务。

更新工具会核对原证书、应用标识和后台服务，沿用已有数据目录，以 `Coco Glance.app` 的名称安装，保留可回退的副本。签名身份不符时更新会停止。从临时签名迁移、更换密钥或重置隐私设置后，macOS 可能要求重新授权。升级后请在 **Settings → Health** 复核权限。

## 致谢与许可

本项目是 [Coco](https://github.com/collaborative-agents/coco) 的独立改造版。感谢 Long Lin 设计原版头像。浮层的文字定位与箭头几何逻辑改自 [MiniSkydive](desktop/assets/licenses/MiniSkydive.txt)。电脑与浏览器任务使用 [pi](https://github.com/earendil-works/pi)。项目采用 [Apache 2.0 许可证](LICENSE)。

[研究博客](https://nvlabs.github.io/deep-personalization/) · [论文](https://arxiv.org/abs/2611.13457) · [本地引擎](https://github.com/mit-han-lab/cti-engine) · [数据](https://huggingface.co/collaborative-agents) · [GUM](https://github.com/GeneralUserModels/gum) · [引用格式](README.md#citation)
