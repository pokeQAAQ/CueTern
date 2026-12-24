<p align="center"><img src="assets/cuetern.png" width="92" alt="CueTern"></p>
<h1 align="center">CueTern</h1>
<p align="center">An open-source, voice-first desktop assistant for Windows.</p>
<p align="center"><a href="https://github.com/pokeQAAQ/CueTern/releases/latest/download/CueTern-Setup-x64.exe"><b>Download for Windows x64</b></a> · <a href="README.md">中文</a> · <a href="SECURITY.md">Privacy</a> · <a href="CONTRIBUTING.md">Build from source</a></p>

<p align="center"><img src="docs/images/compact-ready.png" width="294" alt="The compact overlay with an input field and a microphone"></p>

Start a call once. Speak a task, interrupt it, change your mind, or answer a question without pressing Send. You can also type a follow-up at any time. The current interface and command vocabulary focus on Mandarin Chinese.

## Quick start

1. Run [CueTern-Setup-x64.exe](https://github.com/pokeQAAQ/CueTern/releases/latest) on Windows 11 x64. The unsigned per-user installer downloads about 520 MB of pinned components. Allow 2 GB of free disk space and verify the published SHA-256.
2. Open CueTern from your desktop. Skip cloud setup to try local features, or enter your own DeepSeek API key. The application protects it with Windows DPAPI for the current user.
3. Click the microphone. Try **打开记事本** (open Notepad), **暂停** (pause), **继续** (continue), or **现在做到哪一步了** (progress). If asked to choose, say **第二个** (the second one). Type and press Enter at any time.
4. **实操** controls the real desktop. **预演** previews a model plan without injecting actions. Cloud-assisted preview also sends screen images. Double-tap Esc for an emergency stop. Say **挂断** to end the call.

<p align="center"><img src="docs/images/calling.png" width="330" alt="Continuous voice session"> <img src="docs/images/plan.png" width="330" alt="Task progress"></p>

## Capabilities

* Local speech detection, live captions, a bounded second recognition pass, and echo cancellation. New speech can interrupt an ongoing action. Muting or ending a call invalidates pending audio results.
* Explicit local sequences for known Windows apps, common browser commands and accessible controls. A verified window is required before acting. Uncertain targets can be disambiguated by voice.
* Multi-step web navigation in a dedicated Edge or Chrome window. Try **搜索 Python 文档，打开第一条，在站内搜索 pathlib，然后告诉我标题**. Supported searches contact Bing and the destination site and can run without a model call. Closing CueTern closes this private window.
* **搜索扫雷，打开一个自己玩到赢** searches and opens a supported solo beginner board at [Nifkit](https://nifkit.com/zh/minesweeper/). CueTern reads visible clues and checks the result after every reveal. A request to win allows up to five rounds. Some positions require guessing.
* Local Windows UI Automation, NVIDIA NOCA semantic controls, OCR and target verification. Repeated clicks and short alternating loops are detected.
* Optional [DeepSeek](https://api-docs.deepseek.com/) visual planning through the `deepseek-flash` alias. Model aliases can change. Detailed usage is available in settings.
* Optional integrations with installed MuMu Player devices and supported NVIDIA GPUs. No game, emulator or commercial service credential is included.

Speech is processed on the device. When cloud planning is needed, recognized text, task context and screen images may be sent to DeepSeek and billed to your account. Live actions can run immediately without a second approval. You can still choose between ambiguous targets. The assistant skips detected out-of-scope actions and tries independent remaining steps.

When a control cannot be located after a retry, CueTern can consult Microsoft, Google or MuMu help for supported applications and topics. Only fixed product names and topic terms or fixed article IDs are used in these requests. The original task, credentials and screenshots stay out of help queries. See [the data flow](SECURITY.md). Keep sensitive material and unrelated windows out of view. Use only software you are authorized to control. Recognition can fail on custom-drawn, protected or elevated windows.

See [security and privacy](SECURITY.md), [validation](docs/validation.md), [project structure](docs/architecture.md) and [changes](CHANGELOG.md).

## Acknowledgments and origins

CueTern started as a derivative of [Freefall](https://github.com/walidboulanouar/freefall). We thank its original authors and contributors for the underlying computer control framework.

The project independently develops its Windows overlay, live voice interaction, Chinese intent handling, task continuity, screen targeting and native automation integrations. It is independently maintained and has no official affiliation with Freefall or the providers of its third-party technologies.

New CueTern code is available under [Apache License 2.0](LICENSE). Freefall retains [its MIT copyright and license](licenses/Freefall-LICENSE). See the [third-party notices](THIRD_PARTY_NOTICES.md) for all other components.
