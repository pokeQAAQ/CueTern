---
name: cuetern-apple
description: Design or review CueTern (声燕), a Windows WPF voice overlay. Use for its frosted glass surface, expanded panel, compact bar, motion, Chinese typography, icon, call controls, keyboard interaction, preferences and installer. Applies Apple HIG principles with Windows-native APIs.
---

# 声燕的界面和交互

先选出要检查的状态。用户在浮条上直接说话、打字或看任务进度。侧栏提供完整对话和设置。对照 `src/ui/Panel.xaml`、`PanelView.cs` 和 `PanelMotion.cs` 找到两种尺寸下的同一动作。

## 用 Apple 的规范判断取舍

- 阅读[材质](https://developer.apple.com/design/human-interface-guidelines/materials)和[布局](https://developer.apple.com/design/human-interface-guidelines/layout)。只让最外层玻璃采样桌面背景。正文和工具栏共用表面，内部用间距、低饱和色和同心圆角分组。检查纯白、高饱和和黑色桌面下的文字。
- 按[动效](https://developer.apple.com/design/human-interface-guidelines/motion)和[玻璃控件的分合](https://developer.apple.com/documentation/swiftui/applying-liquid-glass-to-custom-views)表达控件关系。分合前后保持位置连续，允许随时反向。动画只改变绘制，命令立即生效，挂断和停止始终可用。单独测试关闭系统动画、关闭透明和高对比模式。
- 参考[字体层级](https://developer.apple.com/design/human-interface-guidelines/typography)。在 `Glass.xaml` 使用 BodyFace 和 DisplayFace。中文标题从 24、正文从 14、状态从 12 个设备无关单位起步。在缺少 Noto Sans SC 的环境检查回退字形。计时数字等宽，长标题省略并提供全文提示。
- 参考[应用图标](https://developer.apple.com/design/human-interface-guidelines/app-icons)。桌面和安装器用 `assets/cuetern.png`，浮条和待机画面用 `assets/flight.png`。动作图标使用 20 单位的原创矢量路径，保留中文可访问名称、键盘焦点和独立点击区域。检查 16、24、32 和 256 像素文件图标。

## 在 Windows 上落地

- 在 `GlassTheme.cs` 定义浅色、深色和高对比度画刷。在 `Backdrop.cs` 让 [Windows 合成器](https://learn.microsoft.com/en-us/uwp/api/windows.ui.composition.compositor.createhostbackdropbrush)处理背景。保持背景窗口禁用、无焦点，跟随主窗移动，退出时销毁。透明效果不可用时显示实色底板。禁止为界面材质截屏或访问模型。
- 在 `PanelMotion.cs` 中复用可中断的过渡。只在有活动过渡时订阅渲染回调。浮条缩放沿着停靠边缘，滑块拖出应取消。通过组合键、语音或鼠标切换同一状态时保持一致。用本机音量事件驱动波形。
- 静音保留任务，停止保留通话，挂断结束两者。点示例只填入草稿。不要让滑块拖动、关闭设置、点麦克风互相误触。用长标题、长问题和打字草稿检查通话控件仍然可用。

## 交付检查

在仓库根目录运行 `./scripts/check-layout.ps1 -Render`。检查 `.build/layouts` 内四档缩放、明暗两套画面和短屏状态。需要核对动画时运行 `./scripts/check-layout.ps1 -Motion all`，检查 `.build/motion` 里的中间帧与最终位置。两个命令都使用虚构任务。

把新断言加到 `tests/PanelLayouts.cs` 或 `tests/PanelMotionChecks.cs`。通话和打包改动再运行 `./scripts/test.ps1`。参照 `docs/validation.md` 分别记录离线界面、真实系统合成、录音回放和真人试用的结果。
