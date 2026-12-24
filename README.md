<p align="center"><img src="assets/cuetern.png" width="92" alt="声燕标志"></p>

<h1 align="center">CueTern · 声燕</h1>

<p align="center">一款专为 Windows 设计的开源实时语音电脑助手。</p>
<p align="center"><a href="https://github.com/pokeQAAQ/CueTern/releases/latest/download/CueTern-Setup-x64.exe"><b>下载 Windows x64 安装器</b></a>　·　<a href="README_EN.md">English</a>　·　<a href="docs/getting-started.md">使用指南</a>　·　<a href="SECURITY.md">隐私与安全</a></p>

<p align="center"><img src="docs/images/compact-ready.png" width="294" alt="常驻屏幕边缘的声燕输入条"></p>

点一次麦克风，接下来直接说。你可以在任务执行中随时改口，回答完提问后，声燕会接着做。也可以随时切回打字。

> **你**　打开浏览器，新建一个标签页，然后搜索杭州天气。<br>
> **你**　等一下，改成上海。<br>
> **你**　现在做到哪一步了？

## 怎么用

1. 下载 [最新安装器](https://github.com/pokeQAAQ/CueTern/releases/latest)，在 Windows 11 x64 上运行。首次安装需要联网下载约 520 MB 的 Python、运行库和模型，请预留至少 2 GB 空间。安装器未做商业代码签名，请核对发布页上的 SHA-256。
2. 打开桌面的 **CueTern**。可以先用本机功能，也可以在欢迎页填写自己的 DeepSeek API Key。密钥只在当前 Windows 账户下加密保存。
3. 点麦克风开始通话，或在浮条中打字按 Enter。**实操会操作真实桌面。** 初次尝试建议先展开面板，选择「预演」。预演需要用到云端规划，也会发送画面。
4. 说「暂停」保留上下文，说「停止任务」停止当前任务，说「挂断」结束通话。紧急情况下快速双按 Esc。

<p align="center"><img src="docs/images/calling.png" width="330" alt="连续通话和文字输入">　<img src="docs/images/plan.png" width="330" alt="展开查看多步任务进度"></p>

## 能做什么

| 直接说 | 工作方式 |
| --- | --- |
| 打开记事本，再打开计算器 | 调用已知程序，核对每一步的前台窗口 |
| 新建标签页，然后搜索杭州天气 | 在受支持的 Edge 或 Chrome 窗口中核对地址栏和搜索词，再发出回车 |
| 搜索 Python 文档，打开第一条，在站内搜索 pathlib，再在页内查找 Path | 在独立浏览器中核实结果、页面、站内搜索和正文位置。可以接着说「下翻一页」 |
| 搜索扫雷，打开一个自己玩到赢 | 打开支持的单机初级棋盘，根据可见数字逐格推理。要求获胜时最多尝试五局 |
| 点右边的「预览」 | 优先查找可访问控件，遇到重名目标时用方向、名称或序号选择 |
| 打开 MuMu 模拟器并启动 FGO | 使用本机 MuMu 管理工具核实安卓设备和已安装游戏，不代装游戏 |
| 关闭游戏公告、点左上角的关闭按钮 | 在目标窗口找控件或文字，排除系统标题栏的关闭按钮，不需要再说「确认关闭」 |
| 关闭模拟器 | 仅针对已识别的单台 MuMu 安卓设备。多台运行时先询问，关闭前可说取消 |
| 这一步我点好了，继续 | 重新核对当前状态，保留任务进度 |
| 显卡温度是多少 | 在支持的 NVIDIA 设备上读取本机状态 |
| 我说的是第二个、把选项再说一遍、收起侧栏 | 通话内直接处理，无需重新按麦克风 |

## 它如何工作

- **本机语音。** Silero VAD 检测说话，X-ASR 提供实时字幕。SenseVoiceSmall 利用语句停顿做第二遍识别。旧结果会在改口、静音或挂断后失效。播报时用 LocalVQE 抑制回声。
- **任务连续性。** 已完成的步骤会留下记录。页面移动时重新定位，输入后在原搜索框核对内容，按回车前再核对一次。遇到多个同名控件时可以说「右边那个」。
- **连续网页任务。** 支持的指令会新开独立 Edge 或 Chrome 窗口，通过必应搜索公开网页。浏览器接收搜索词，目标网站接收正常访问请求。关闭声燕也会关闭这个独立窗口。需要当前登录状态时，请明确说「在当前窗口」。详见[网页操作说明](docs/getting-started.md#连续网页操作)。
- **屏幕定位。** 优先使用 Windows UI Automation 和 NVIDIA NOCA 的 Windows 控件能力。必要时使用本机 OCR 或局部视觉复核，再核对窗口与实际落点。
- **可选云端。** 复杂看屏任务使用 [DeepSeek API](https://api-docs.deepseek.com/) 的 `deepseek-flash` 别名。供应商可能更新对应版本。支持省量、均衡和精细三档，保留实际用量统计。
- **直接执行。** 声燕不弹操作确认框，也不要求复述口令。目标确实有多个时可以说「第二个」。识别到任务外的敏感步骤时跳过，继续可独立完成的部分。跳过的步骤不计为完成。
- **自动排障。** 找不到入口时会换方法。已配置云端规划时，支持的常见问题还可查阅微软、Google 或 MuMu 官方帮助，回到原窗口核对。网页无法直接下发操作。查询范围见[使用指南](docs/getting-started.md)。

## 边界与隐私

语音音频在本机处理。云端看屏时，任务文本、识别出的文字、上下文和屏幕图像可能发送给 DeepSeek，并产生费用。请先关闭含有个人信息的窗口。语音识别无法区分所有旁人说话或视频声音。没有登录密钥也可以试用本地语音和部分确定性操作。

这是早期版本，不能保证所有游戏画面、遮挡窗口、高权限界面或自绘控件都能正确识别。请在自己有权操作的环境中使用，遵守软件和游戏的使用条款。详见 [数据流与安全说明](SECURITY.md) 和 [测试方法](docs/validation.md)。

## 开发与参与

[从源码构建](CONTRIBUTING.md) · [架构](docs/architecture.md) · [发行记录](CHANGELOG.md) · [第三方声明](THIRD_PARTY_NOTICES.md) · [问题反馈](https://github.com/pokeQAAQ/CueTern/issues)

## 致谢与项目来源

本项目最初基于 [Freefall](https://github.com/walidboulanouar/freefall) 开源项目进行二次开发，感谢原作者及社区贡献者提供基础电脑操作框架。

在此基础上，CueTern 围绕 Windows 桌面环境进行了独立设计与功能扩展，包括实时语音交互、任务连续性、中文语义理解、屏幕精确定位及本地自动化执行。本项目独立维护，与原项目及所使用的第三方技术提供商没有官方隶属关系。

CueTern 新增代码采用 [Apache License 2.0](LICENSE)。Freefall 原始代码保留 [MIT 许可证和原版权声明](licenses/Freefall-LICENSE)。其他组件各自适用原有条款。
