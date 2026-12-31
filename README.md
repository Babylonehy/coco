<p align="center">
  <img src="assets/coco-glance.png" alt="Coco Glance" width="112">
</p>

# Coco Glance · A proactive fork of Coco with Rust-accelerated screen sensing

**English** · [简体中文](README.zh-CN.md)　 |　 [Download for Apple silicon](https://github.com/Babylonehy/coco-glance/releases/latest) · [Run from source](#run-from-source) · [Configuration](#configuration)

Coco Glance watches for changes in your task and can suggest the next step **before you ask**. A short hint appears beside your work. When Glance can locate the relevant line or control, an arrow points to it. Copy the hint, continue in chat, or rate it to dismiss it.

![A transparent suggestion points to the Python input call responsible for a type error.](assets/screenshots/proactive.png)

*Example task in the packaged overlay. A timer fails because Python reads the minutes as text. The arrow points to the input that needs converting, even though the exception appears several lines later. The example uses a scripted suggestion and sample code.*

## How proactive help works

1. **Notice a change.** With your permission, Glance uses keyboard and mouse activity and changes on screen to decide when to check your task. It can skip an idle desktop, an unchanged screen or a check that is still running.
2. **Decide whether to speak up.** The screen model interprets the current task. The tutor decides whether a suggestion would help. Many checks finish quietly.
3. **Act on your terms.** Use the transparent overlay or open chat from the avatar. On macOS, press **⌘ ⇧ Space** to include a screenshot. The optional voice wake phrase remains “Hey Coco”.

<details>
<summary>See the new desktop avatar and first-run walkthrough</summary>

![Coco Glance’s welcome screen explains proactive suggestions and chat.](assets/screenshots/welcome.png)

</details>

## What changed from [Coco](https://github.com/collaborative-agents/coco)

| Area | Coco Glance |
| --- | --- |
| Desktop | Resize the avatar from 28 to 128 px. Suggestions use Liquid Glass on macOS 26 and later, with a softened backdrop on earlier versions. Titles are 15 px and body text is 14 px. |
| Placement | The arrow points to the target while the text favors open space away from the target and pointer. Each action appears in one place. Repeats are suppressed for 10 minutes. |
| Reading time | Passive hints fade after 20 seconds. Hover or select text in a positioned hint to pause. Rating a hint closes it immediately. |
| Response time | The shortest observation interval changed from 5 seconds to **1 second**. Busy checks skip a tick instead of queuing screenshots. |
| Screen processing | A [Rust extension](lib/sensing/native/) compares frames, applies masks and encodes JPEGs. NumPy and Pillow handle these tasks if the extension is unavailable. |
| Memory | Searchable screenshot history is opt-in for new profiles. Transient windows are created on demand and released after 30 seconds hidden. |
| Model compatibility | Health checks allow 64 output tokens, up from 8, to accommodate providers with a higher minimum. |
| Local updates | The Apple silicon updater checks the existing certificate and app identifier, keeps the profile and saves a rollback copy. |

## Install on macOS

Download the **arm64 DMG** and `SHA256SUMS.txt` from [Releases](https://github.com/Babylonehy/coco-glance/releases/latest). In the download folder, run `shasum -a 256 -c SHA256SUMS.txt`. Open the image and drag **Coco Glance** to Applications. The v0.2.3 DMG is ad-hoc signed. macOS may ask for approval because it lacks Apple notarization.

**Already using a locally signed coco Fixed build?** Follow [local updates](#local-updates) to keep the signing identity. The public DMG uses a separate identity.

1. Choose a provider and a vision-capable screen model under **Settings → Models**. Configure the tutor model as well.
2. For proactive help, allow **Screen Recording** and **Accessibility** on macOS. Only grant these privileges to a build you trust. Screen Recording can capture visible information. Accessibility can observe input and control apps.
3. Open **Settings → Health**. Verify the service and model connections for both screen understanding and the tutor. This check sends test requests including a sample image.

## Configuration

| Goal | Setting | What to expect |
| --- | --- | --- |
| Resize the desktop avatar | Right-click the avatar → **Avatar size**, or open **Settings → General → Avatar size** | Set the slider or drag the avatar’s lower-right handle. The default is 52 px. Glance remembers your size after restart. |
| Try faster checks | **General → Timing intervals → Observer check interval** | Set `1` second and save. Switch tasks or make a visible edit. The interval controls how often Glance checks. The model determines whether to suggest anything and how long it takes. |
| Limit requests | Same setting | Choose 1–600 seconds. The default is `60`. Short intervals can increase image requests while you work. |
| Keep memory use down | **Memory → Save searchable screenshot history** | Leave it off. Chat and live suggestions work independently. Upgrades retain an existing preference. |
| Search past screens | Same setting | Enable the local StreamEmbed indexer. It samples every 5 seconds by default and can use several GB of memory. |

The [history worker](lib/screen_history/README.md) exits after 90 seconds or two sampling intervals of inactivity, whichever is longer. A new frame or query can restart it. On macOS, three consecutive 2-second samples above 7.5 GiB of physical memory pause indexing. Peaks may exceed this threshold. Toggle history off and on, or restart sensing, to retry.

**Privacy.** Live screen understanding can send screenshots to the configured provider even when history is off. Choose a local model for local processing. See the [privacy policy](PRIVACY.md), [local deployment](lib/personalization/README.md) and [data transfer API](lib/proactive_tutor/proactive_tutor/data_transfer.py).

## Run from source

Install [uv](https://docs.astral.sh/uv/), Python 3.12 and [Node.js 22](https://nodejs.org/). [Stable Rust and Cargo](https://rustup.rs/) are optional for development.

```bash
git clone https://github.com/Babylonehy/coco-glance.git
cd coco-glance
uv sync --locked

# Optional Rust acceleration. Skip both commands if using the Python fallback.
uv pip install --no-deps --force-reinstall lib/sensing/native
uv run --no-sync python -m sensing.native_smoke

cd desktop
uv run --no-project npm ci
uv run --no-project npm --prefix release/app ci
uv run --no-project npm start
```

### Rust acceleration and service settings

The PyO3 extension compares adjacent frames on a 64 × 36 grayscale grid, excludes masked regions and encodes BGRA or RGB frames as JPEGs. It releases the Python GIL during computation. Python services coordinate model calls. Electron and React render the desktop. After editing Rust, repeat the install and smoke test above and look for `backend=rust`.

To require native acceleration in an Apple silicon service bundle, run these commands in `desktop/`.

```bash
COCO_REQUIRE_NATIVE_ACCEL=1 uv run --no-project npm run build:services
uv run --no-project ./service-dist/coco-services/sensing-server --native-smoke-test
```

| Variable | Effect |
| --- | --- |
| `COCO_TIMING_CONFIG_PATH` | Sets the shared [timing JSON](lib/sensing/README.md) path. |
| `COCO_SCREEN_HISTORY_ENABLED=1` | Enables history for a standalone service. A saved desktop preference takes priority. |
| `COCO_SCREEN_HISTORY_DIR` | Sets the screenshot and index location. |
| `COCO_REQUIRE_NATIVE_ACCEL=1` | Stops packaging if the Rust extension cannot be built or loaded. |
| `COCO_SKIP_NATIVE_ACCEL=1` | Skips the native build. Use independently of the required-acceleration flag. |

### Local updates

For the first build, follow the [Apple silicon signing guide](desktop/README.md#updating-coco-glance-on-apple-silicon). Keep the dedicated signing keychain. To update a locally signed copy, quit the app, leave it beside the repository and run `uv run --no-project npm run update:fixed` from `desktop/`. Rebuild services first if Python or Rust changed.

The updater recognizes the former `coco Fixed.app` name and installs `Coco Glance.app` with the existing identity. It stops if the certificate or identifier differs. Replacing the key, migrating from an ad-hoc identity or resetting privacy settings may require approval again. Verify access in **Settings → Health**.

## Credits and license

Coco Glance is an independent adaptation of [Coco](https://github.com/collaborative-agents/coco). Long Lin designed the original Coco avatar. The overlay adapts label and arrow geometry from [MiniSkydive](desktop/assets/licenses/MiniSkydive.txt). Computer and browser tasks use [pi](https://github.com/earendil-works/pi). See the [Apache 2.0 license](LICENSE).

[Research blog](https://nvlabs.github.io/deep-personalization/) · [Paper](https://arxiv.org/abs/2611.13457) · [On-device engine](https://github.com/mit-han-lab/cti-engine) · [Data](https://huggingface.co/collaborative-agents) · [GUM](https://github.com/GeneralUserModels/gum)

## Citation

If you use Coco in your research, please cite the original work.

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
