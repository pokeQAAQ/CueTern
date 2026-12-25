<p align="center"><img src="assets/cuetern.png" width="92" alt="CueTern"></p>
<h1 align="center">CueTern</h1>
<p align="center">An open-source, voice-first desktop assistant for Windows.</p>
<p align="center"><a href="https://github.com/pokeQAAQ/CueTern/releases/latest/download/CueTern-Setup-x64.exe"><b>Download for Windows x64</b></a> · <a href="README.md">中文</a> · <a href="SECURITY.md">Privacy</a> · <a href="CONTRIBUTING.md">Build from source</a></p>

<p align="center"><img src="docs/images/motion.gif" width="800" alt="Light and dark panels switch modes, start a call, display a waveform and expand the task list side by side"></p>
<p align="center"><a href="https://github.com/pokeQAAQ/CueTern/releases/download/v0.7.0/CueTern-motion.mp4">Download full-size demo · MP4 · 11.6 s</a> · <a href="docs/brand.md">Still images</a> · <a href="https://github.com/pokeQAAQ/CueTern/releases/tag/v0.7.0">Release notes for 0.7.0</a><br>
<sub>Both animations use the actual CueTern interface rendered offline with sample tasks and simulated audio levels.</sub></p>

Start a call once. Speak a task, interrupt it, change your mind, or answer a question without pressing Send. You can also type a follow-up at any time. The current interface and command vocabulary focus on Mandarin Chinese.

Click the bird for the full panel or drag it to dock the overlay on either side. Click or drag the mode switch to choose preview or live control. CueTern reads your Windows app theme at startup.

<p align="center"><img src="docs/images/compact-progress.png" width="400" alt="An active task with a short title, elapsed time and current action"></p>

The overlay summarizes your request locally and shows elapsed time and the current step. Ask **现在做到哪一步了** during a call to hear progress and let the task carry on. New, verified progress extends the planning window automatically. An explicit pause or stop stays in effect.

## Quick start

1. Run [CueTern-Setup-x64.exe](https://github.com/pokeQAAQ/CueTern/releases/latest) on Windows 11 x64. The unsigned per-user installer downloads about 520 MB of pinned components. Allow 2 GB of free disk space and verify the published SHA-256.
2. Open CueTern from your desktop. Skip cloud setup to try local features, or enter your own DeepSeek API key. The application protects it with Windows DPAPI for the current user.
3. Click the microphone. Try **打开记事本** (open Notepad), **暂停** (pause), **继续** (continue), or **现在做到哪一步了** (progress). If asked to choose, say **第二个** (the second one). Type and press Enter at any time.
4. **实操** controls the real desktop. **预演** previews a model plan without injecting actions. Cloud-assisted preview also sends screen images. Double-tap Esc for an emergency stop. Say **挂断** to end the call.

<p align="center"><img src="docs/images/call-controls.gif" width="440" alt="The call button splits into mute and hang-up controls on connection and merges again when the call ends"><br>
<sub>Muting keeps the task running. Stopping a task leaves the call open. Hanging up ends both.</sub></p>

## Capabilities

For a two-part request, try **打开云舟台** followed by **给春日小组发一句『晚安』**. These names are fictional. The second instruction names both a recipient and a short message. CueTern checks the same foreground application, looks for a unique result, verifies the heading and preserves an existing draft. On supported controls this can complete locally. Live mode can actually send the text. A new entry on screen does not prove delivery to the recipient.

When CueTern asks about matching names, say or type **第二个** to choose the second match or **随便选一个** to use the top verified match. The answer is valid for two minutes. CueTern checks the foreground window, query and ordered candidates again. A plain **继续** leaves the choice open.

Some chat apps expose only a search field to Windows. CueTern can continue with local screen recognition on supported layouts, check the full draft after a suggestion list disappears, then look for a new outgoing bubble and an empty editor. The phrase **核对云舟台上次发送结果** inspects a recent result in an already visible window. It never opens the app, types or sends anything.

Try **搜索潮汐成因，分别打开前两条结果，比较它们的解释，用两句话告诉我**. This asks for a two-sentence comparison of the first two results about tides. CueTern sends the topic to search, keeps the remaining instructions in the task and checks which documents it actually read. Two excerpts from one page count as one source.

The same planner handles desktop work. For example, **在当前窗口找到下周安排，在备注里填入『下午三点』，不要提交** asks it to find next week’s schedule and fill a note as a draft. On supported Windows controls it checks the exact value locally. Custom controls can limit that check.

For an unfamiliar menu, describe the outcome and what should stay unchanged. **在显示设置里打开行号，自动换行保持原样，然后进入预览** asks for line numbers on, word wrap unchanged, then a preview. CueTern can use visible headings, relative positions and the current state of accessible switches. It can also look for labels and icons in a drawn interface. Support depends on what the app exposes and what is visible.

* Local speech detection, live captions, a bounded second recognition pass, and echo cancellation. New speech can interrupt an ongoing action. Muting or ending a call invalidates pending audio results.
* Explicit local sequences for known Windows apps, common browser commands and accessible controls. A verified window is required before acting. Uncertain targets can be disambiguated by voice.
* Try **往下滑直到看到使用说明** to scroll to a label or **点击查看详情** to find and click a button. CueTern checks visibility and relocates the target after scrolling. It can scroll supported Windows controls directly and search nested or virtualized lists in its browser.
* For requests such as **搜索 Python 文档，找到标准库参考的入口并进入，告诉我页面标题**, the planner selects from numbered entries, checks each destination and can backtrack from a broken link. Local scrolling and matching need no model call per screen.
* Multi-step web navigation in a dedicated Edge or Chrome window. Try **搜索 Python 文档，打开第一条，在站内搜索 pathlib，然后告诉我标题**. Supported searches contact Bing and the destination site and can run without a model call. Closing CueTern closes this private window.
* **搜索扫雷，打开一个自己玩到赢** searches and opens a supported solo beginner board at [Nifkit](https://nifkit.com/zh/minesweeper/). CueTern reads visible clues and checks the result after every reveal. A request to win allows up to five rounds. Some positions require guessing.
* Local Windows UI Automation, NVIDIA NOCA semantic controls, OCR and target verification. Repeated clicks and short alternating loops are detected.
* Optional [DeepSeek](https://api-docs.deepseek.com/) visual planning through the `deepseek-flash` alias. Model aliases can change. Detailed usage is available in settings.
* Longer reasoning for difficult decisions and short, numbered choices for controls visible in the active window. A separate text channel can look up public information. Try **请联网查一下 Windows 11 怎么切换虚拟桌面，只告诉我快捷键** for a sourced answer. Search tools may incur additional charges.
* **联网搜索红警2网页版，选择单人遭遇战，自己打赢一局** starts a single attempt against one easy computer on the supported two-player RA2WEB map. Flash sets strategy from summaries. Local code executes orders through the site's [public player interface](https://github.com/ra2web/ra2web.github.io/blob/main/docs/player-console-api.md) and checks the outcome. Losses are possible. The app does not record video. See the [benchmark](docs/validation.md#single-player-benchmark).
* Optional integrations with installed MuMu Player devices and supported NVIDIA GPUs. No game, emulator or commercial service credential is included.

Speech is processed on the device. Cloud planning may send recognized text, task context, public website titles, visible text excerpts, hostnames and control labels to DeepSeek. Visual tasks may also send screenshots. Usage is billed to your account. Live actions can run immediately without a second approval. You can still choose between ambiguous targets. The assistant skips detected out-of-scope actions and tries independent remaining steps.

When a control cannot be located after a retry, CueTern can consult Microsoft, Google or MuMu help for supported applications and topics. Only fixed product names and topic terms or fixed article IDs are used in these requests. The original task, credentials and screenshots stay out of help queries. See [the data flow](SECURITY.md). Keep sensitive material and unrelated windows out of view. Use only software you are authorized to control. Recognition can fail on custom-drawn, protected or elevated windows.

See [security and privacy](SECURITY.md), [validation](docs/validation.md), [project structure](docs/architecture.md) and [changes](CHANGELOG.md).

## Acknowledgments and origins

CueTern started as a derivative of [Freefall](https://github.com/walidboulanouar/freefall). We thank its original authors and contributors for the underlying computer control framework.

The project independently develops its Windows overlay, live voice interaction, Chinese intent handling, task continuity, screen targeting and native automation integrations. It is independently maintained and has no official affiliation with Freefall or the providers of its third-party technologies.

New CueTern code is available under [Apache License 2.0](LICENSE). Freefall retains [its MIT copyright and license](licenses/Freefall-LICENSE). See the [third-party notices](THIRD_PARTY_NOTICES.md) for all other components.
