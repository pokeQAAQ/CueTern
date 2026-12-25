---
name: cuetern-fluent
description: Use when designing or reviewing CueTern (声燕) on Windows, including WPF floating controls, voice and keyboard interaction, task progress, settings, installer, and product icons. Applies Fluent 2 to this app's two window sizes and offline layout tests.
---

# 声燕的桌面界面

先确定用户现在是在发指令、通话、查看进度还是回答问题。把常用动作留在浮条，把步骤和低频选项放进侧栏。改动前先看 `src/ui/Panel.xaml` 和 `PanelView.cs`，确认同一动作在两种尺寸下的状态。

## 采用微软 Fluent 2 的设计依据

- 按[间距与布局](https://fluent2.microsoft.design/layout)处理组内和组间关系。声燕的页面主要使用 4、8、12、16、24 个 WPF 设备无关单位。让相关控件靠近，用留白分组。
- 按[Windows 文字层级](https://fluent2.microsoft.design/typography)选择正文和说明字号。以 14 为正文、12 为次要信息的起点，中文和中英混排实测行高、回退字体与换行。不要靠缩字硬塞任务标题。
- 按[图标规范](https://fluent2.microsoft.design/iconography)区分动作和产品标志。沿用 `Fluent.xaml` 里的 20 单位线性图标，选中或危险操作可加重，按钮另设点击区域、键盘焦点、中文名称和提示。产品标志用 `assets/cuetern.png`，更换时检查实际打包的 16、24、32 和 256 像素图标。
- 参考[颜色](https://fluent2.microsoft.design/color)和[层级](https://fluent2.microsoft.design/elevation)。在 `Fluent.cs` 为明暗与高对比环境指定语义颜色。新增控件先复用现有画刷，浮窗外缘用细描边，内部避免层层阴影。

## 声燕特有的交互约定

- 点一次麦克风开启持续通话。允许插话和打字。静音只关麦，停止结束当前任务，挂断同时结束通话和任务。动作符号、可访问名称、状态文字同步变化。声纹只响应真实音量事件。
- 优先给计时、当前步骤和停止控件留位置，长标题可以省略。提问编号与可说出的选择顺序一致。输入草稿时保留发送和通话控制。隐藏的设置或对话控件不应再接收焦点。
- 预演与实操要清楚可辨。云端看屏、密钥存储与本机语音的说明要符合实际行为。示例只填入草稿。

## 验证

在仓库根目录运行 `./scripts/check-layout.ps1 -Render`。检查 `.build/layouts` 中受影响的浅色与深色窗口，特别看浮条输入、长标题、静音接续、提问和正在执行时的布局。新状态在 `tests/PanelLayouts.cs` 增加实际控件尺寸、可见性或交互断言。布局测试使用合成数据，无需真实麦克风和外部账户。

涉及包装或通话行为时再运行 `./scripts/test.ps1`。按 `docs/validation.md` 区分离线窗口测试、录音回放和真人通话。示例图只用合成数据，避免含真实任务或个人路径的画面。
