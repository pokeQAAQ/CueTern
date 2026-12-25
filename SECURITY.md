# 安全与隐私 · Security and privacy

## 数据去哪儿了

| 内容 | 处理方式 |
| --- | --- |
| 麦克风音频 | 点击通话或测试麦克风才采集。声燕在内存中识别，桌面应用不把录音发往云端，不默认录音到文件。二次识别最多保留当前话语 24 秒的音频，未完成的复核可能在失效后短暂运行。 |
| 任务文字 | 浮条的短标题由本机生成，可能含有目标名称。输入的文字、语音识别结果、执行上下文在需要模型规划时可能发给 DeepSeek。 |
| 任务拆解 | 复杂要求可能先触发一次纯文字的 DeepSeek 请求。包含任务文字、任务范围和必要的应用名或上次查询。此请求会替换识别出的引号内容。后续执行请求仍可能包含原文和截图。 |
| 连续网页操作 | 实操时，支持的公开搜索把提取的搜索词发给必应。查找官方站点、文档或单机网页版时可能追加固定的类别词。网页和站内查询会访问相应站点及其子资源。单机扫雷访问 nifkit.com。网站能看到访问 IP、搜索词或页面请求等常规联网数据。 |
| 编辑框核对 | Windows 辅助进程在本机检查焦点、窗口、控件身份，以及文字是否和预期一致。受支持的普通编辑框会在进程内读取字段值，比对接口只返回匹配结果。密码框和无法判断保护状态的控件不提供比对。 |
| 网页模型规划 | 复杂任务可把剩余目标、原搜索词、站点域名、页面标题、部分可见文字、候选控件名称和近期操作摘要发给 DeepSeek。网页规划器按编号选择入口。搜索表单的内容、浏览器连接信息以及候选链接的完整地址不作为模型参数。页面文字本身可能含敏感信息。 |
| 桌面选择 | 规划请求可能包含前台画面中可见的控件名、角色、相对位置、开关或选中状态、任务和最近操作。控件内部标识、进程号、读取的输入框值不用作候选项。屏幕上的文字仍可能通过截图被看到。 |
| 模型联网 | 明确要求查证的公开问题、受支持的排障主题或公开网页查找词可经 DeepSeek 的联网工具查询。联网通道仅接收独立纯文字问题。请勿在公开查询中加入私人内容。来源可能包含错误。网页查询服务的账单和数据处理规则单独适用。 |
| 单机挑战 | 明确要求在红警 2 中获胜时，声燕可访问 Bing、RA2WEB 门户及 game.ra2web.com。开局后仅把生产、资金、可见兵力和进度等摘要发给决策模型。网页在独立浏览器中运行。对局使用客户端公开玩家接口，不附带游戏资源。 |
| 独立窗口 | 使用临时资料目录、专用进程管道和独立浏览会话。无需浏览器插件或远程调试端口。正常退出声燕时关闭该窗口并尝试清理临时目录。异常退出或文件占用可能留下文件。 |
| 屏幕 | 本机应用控制可免截图。屏幕定位可能截取当前显示器的画面。使用云端规划时，屏幕图像及局部放大图可能被发送，包含同屏无关内容。预演也可能发送图像。 |
| 在线排障 | 实操中两次找不到入口时，已启用云端规划的助手可向 support.microsoft.com、support.google.com 或 www.mumuplayer.com 查询。请求只使用内置应用名称和通用主题词或固定文章编号。对方可获知 IP 地址和查询主题。不会把任务原文、截图、录音、路径或密钥附在查询中。 |
| 密钥 | 只在设置的密码框填写。保存到当前账户的 `%LOCALAPPDATA%\CueTern\key.dpapi`。不要在聊天、Issue、截图或日志里粘贴密钥。 |
| 最近任务 | `%LOCALAPPDATA%\CueTern\previous.dpapi` 保存加密的任务文字、进度、答复、有限的动作信息及最近 12 条运行统计。统计只含数字和状态码，包括执行阶段、中断来源、本地步数和定位次数。统计不额外记录姓名、正文、录音或截图。点击「新任务」清除。恢复只加载状态，需要新的用户指令。 |
| 安装 | 安装器联网下载 Python、运行库与模型。清单在 [assets.lock.json](scripts/assets.lock.json) 和 [wheels.lock.json](scripts/wheels.lock.json)。它按文件大小和 SHA-256 核对下载内容。 |

DPAPI 不能阻止同一 Windows 账户下的其他进程读取和解密文件。移除本机密钥不会撤销云端凭据。如果密钥曾泄露，请在 [DeepSeek 平台](https://platform.deepseek.com/api_keys) 撤销并创建新密钥。服务商数据处理与账单受其条款约束。

## 使用边界

前台应用的短期关联和待补全的应用名只在内存中有效。三分钟内明确说出新对象和内容，可能沿用刚才核实过的前台窗口。控件齐全时，这类任务可以在本机执行。若必须借助云端规划，任务文字和画面仍可能上传。请勿在涉及隐私的窗口中依赖本机路径一定可用。

正式客户端不保存对局录像。开发用的在线验收脚本需要显式运行，写入指定的新目录。启用 `--record` 时只截取该脚本建好的独立游戏浏览器，从搜索开始，无音轨、无桌面录像。正常结算后只保留核实获胜且通过视频检查的 MP4。测试日志单独保留。断电或进程被强制终止时可能留下临时文件。不要上传私人诊断目录。

- 对明确要求在指定应用、指定对象下发送的短文字，声燕可能直接操作真实的发送按钮。需要核对目标标题、空编辑框、输入原文和按钮。操作已发出但结果不明时不自动重发。屏幕出现内容不能证明对方已收到。请只在有权操作的环境中使用。
- 遇到同名匹配项，只有当前任务能使用这次选择。候选控件标识、位置和头像缩略图的摘要只在内存中用于复核，重启后失效。问题和用户回答仍可能出现在本机加密任务历史中。「随便选一个」会选最上面的已核实匹配项，重要消息请明确指定对象。

- 部分自绘窗口会使用本机截图和文字识别，检查时可能读到聊天历史。核对用的局部图像只在内存中使用。恢复记录含用户指令、应用名、触发时间和结果标记，使用当前 Windows 用户的 DPAPI 加密。另行要求核对上次发送结果时，仅检查近期记录与可见窗口，不会打开应用或发送。请勿分享恢复记录。

- 先在没有敏感信息的窗口里预演。使用低权限的普通用户账户。实操能真实点击、输入和切换窗口，明确的操作会直接执行。声燕不弹二次确认框。按两次 Esc 可紧急停止。
- 不建议在支付、签名、账号管理、密码管理器、医疗、生产系统或其他高风险界面使用。敏感动作保护存在误判可能，不能替代人工复核。
- 网页、文档和图片可能包含诱导模型操作的恶意指令。不要授权助手执行屏幕上出现的不明命令，也不要在无人监督时保持通话。
- 独立窗口仅用于普通公开网页。请勿在里面登录、付款或编辑需要保留的资料。明确要求打开的搜索结果也可能是仿冒网站。网站验证、登录流程和不支持的交互可能使任务停在中途。
- 任何被麦克风捕获的人声都可能触发行为。回声消除不等同于声纹验证。耳机可减少串音。
- 快速双按 Esc 紧急停止，挂断会结束通话。停止不能撤回已经发出的系统事件、网络请求或设备关机请求。静音会关掉语音输入，进行中的任务可以继续。
- 「关闭模拟器」会结束目标安卓实例中的应用，可能丢失没有保存的进度。程序不强杀进程，也不关 Windows。请先保存。

## 报告问题

发现安全问题时，请在 GitHub 仓库的 Security 页面使用私密报告功能。如该功能不可用，请先联系维护者安排私密沟通。公开 Issue 只写脱敏复现步骤和版本号。不要公开漏洞利用细节、任务存档、真实屏幕内容或账户信息。

## English summary

Same-name choices expire after two minutes. Control identities, list positions and avatar fingerprints stay in memory. The question and reply may appear in encrypted task history. Saying **随便选一个** selects the top verified match and can lead to a real submission.

The desktop app processes microphone audio and generates short task titles locally. Recognized text, context and screenshots may be sent to DeepSeek for visual tasks, including preview. Keep unrelated and sensitive material off screen. Use your own key. Windows DPAPI protects the key and the latest checkpoint at rest for the current account. A process running under that account can still decrypt them. Remove a key in settings and separately revoke exposed keys with the provider.

An initial text-only planning request may include the user task, app name or earlier query. Quoted spans are masked for this call. Later actions can include the original text or images. Editor comparisons run locally. A supported explicit message request can press a real send button after checking the app, heading, body and target. An on-screen result does not establish delivery.

Public browser tasks can contact Bing, selected sites and their subresources. A search may use a fixed qualifier for official sources, documentation or browser games. The supported solo puzzle can visit nifkit.com. Website operators see ordinary request data. Complex navigation may send the search phrase, remaining task, site names, page titles, visible excerpts, candidate labels and a short action history to DeepSeek. A visual fallback can also send images. Keep private data out of this window.

Live mode performs actions without an additional confirmation dialog. Stop with two quick presses of Esc. After failed attempts in supported apps, CueTern may request official Microsoft, Google or MuMu help using fixed topics or article links. These providers see your network address and the requested topic. The lookup omits raw user instructions, images, credentials and local paths. The app extracts only recognized terms and verifies the foreground window again.

Keep a human present. Voice detection is not speaker authentication. Other voices or untrusted content on screen can influence actions. Double-tap Esc to stop. Already dispatched actions cannot be undone by stopping. Please report vulnerabilities privately using the Security tab and omit secrets and personal data.
