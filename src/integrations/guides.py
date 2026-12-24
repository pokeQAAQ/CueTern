"""On-demand first-party help. No user or screen strings cross the HTTP boundary."""
import asyncio
from dataclasses import dataclass
from html.parser import HTMLParser
import re
import time
from urllib.parse import urlencode

import httpx
import launch
from decisions import game_window

_MUMU="https://www.mumuplayer.com/help/win/emulator-function-shortcuts.html"
_MS="https://support.microsoft.com/zh-cn/search/results?"
_GOOGLE="https://support.google.com/chrome/answer/"
_CHROME={
    "关闭弹窗":95472, "深色模式":9275525, "放大缩小":96810, "缩放":96810,
    "管理收藏夹书签":188842, "查看历史记录":95589, "查找下载的文件":95759,
    "隐私浏览":95464, "语言和翻译":173424, "通知设置":3220216,
}
_APPS={
    "explorer.exe":"Windows", "systemsettings.exe":"Windows", "notepad.exe":"Windows 记事本",
    "msedge.exe":"Microsoft Edge", "chrome.exe":"Chrome", "excel.exe":"Excel",
    "winword.exe":"Word", "powerpnt.exe":"PowerPoint", "outlook.exe":"Outlook",
    "mspaint.exe":"Windows 画图", "ms-teams.exe":"Teams", "onenote.exe":"OneNote",
}
# Search keys and every returned term are constants. A result can select a
# known navigation hint, never contribute arbitrary words, URLs or commands.
_TOPICS=(
    ("公告|弹窗|弹框|广告|遮挡|关掉提示|返回游戏|关闭按钮","关闭弹窗","关闭 稍后 取消 返回 跳过"),
    ("夜间|深色|暗色|黑暗模式|深浅|浅色|主题|外观","深色模式","设置 个性化 颜色 模式 外观 主题 浅色 深色"),
    ("放大|缩小|缩放|大小比例","缩放","设置 显示 缩放 布局 视图 放大 缩小"),
    ("全屏|退出全屏","全屏","视图 全屏 退出全屏 工具栏"),
    ("切换标签|选项卡|标签页|新标签","切换标签页","新建 选项卡 标签页 切换 标签组"),
    ("地址栏|网址栏|输入网址","地址栏","地址栏 搜索框 快捷键"),
    ("浏览记录|历史记录|历史页面","查看历史记录","历史记录 浏览数据 记录"),
    ("书签|收藏夹|加入收藏","管理收藏夹书签","收藏夹 书签 管理器 导入 侧边栏"),
    ("无痕|隐身|隐私浏览","隐私浏览","新建 窗口 无痕 隐身 InPrivate"),
    ("下载记录|下载列表|下载目录","查找下载的文件","下载 文件夹 设置 下载位置"),
    ("扩展名|文件后缀|隐藏的文件|隐藏文件","显示文件扩展名和隐藏文件","查看 显示 文件扩展名 隐藏的项目 选项"),
    ("目录|资源管理器|新建文件夹|文件位置","文件资源管理器","文件 主页 文件夹 查看 此电脑 快速访问 新建"),
    ("显示器|屏幕分辨率|多屏|分屏|多任务|贴靠","多显示器布局","系统 显示 多任务处理 贴靠窗口 分辨率 排列"),
    ("投屏|投影|无线显示","无线显示投影","设置 系统 投影 无线显示 连接"),
    ("输入法|简体中文|繁体中文|键盘布局","更改输入法","设置 时间和语言 语言和区域 语言选项 键盘 常规"),
    ("截图|截屏|屏幕截图|截图工具","截图工具","截图工具 截图 屏幕截图 捕获 窗口"),
    ("快捷键|键位|按键映射|键盘映射","键盘快捷方式","快捷键 键盘 设置 工具栏"),
    ("声音|音量|扬声器|麦克风|音频|耳机","声音设置","设置 系统 声音 输出 输入 音量混合器"),
    ("蓝牙|设备连接","蓝牙设备","设置 蓝牙 设备 添加设备 配对"),
    ("字幕|翻译|语言设置","语言和翻译","设置 语言 翻译 字幕 首选语言"),
    ("壁纸|桌面背景","更改桌面背景","设置 个性化 背景 图片 浏览"),
    ("通知中心|通知设置|免打扰","通知设置","系统 通知 免打扰 专注 设置"),
    ("剪贴板","剪贴板历史","剪贴板 历史记录 系统 设置"),
    ("查找替换|替换文字|查找内容|页内查找|搜索框","查找和替换","查找 搜索 替换 编辑 主页 导航"),
    ("字体|字号|行距|加粗|居中","格式字体段落","开始 字体 段落 对齐 格式 行距"),
    ("页码|页眉|页脚|页面布局|页边距","页面布局","插入 布局 页码 页边距 页眉 页脚"),
    ("筛选|排序|冻结窗格|冻结首行","筛选排序冻结窗格","数据 筛选 排序 视图 冻结窗格 冻结首行"),
    ("透视表|表格|图表|柱状图|折线图","创建图表和表格","插入 表格 图表 数据 推荐的图表 数据透视表"),
    ("另存|导出|转为pdf|转成pdf|保存为","另存为 PDF","文件 保存 另存为 PDF 导出 格式 浏览"),
    ("打印|分页预览","打印预览","文件 打印 预览 设置 布局"),
    ("返回|上一级|上一页|上个页面","返回上一级","返回 上一级 上一页"),
    ("设置|工具栏|工具箱|菜单|偏好","打开设置菜单","设置 菜单 选项 常规 工具栏 工具箱"),
)
_MU_KEYS={
    "关闭弹窗":("Return","ESC","若仍处于游戏内遮挡层，返回键为 Esc，仅一次。不得退出应用。"),
    "返回上一级":("Return","ESC","返回键是 Esc。"),
    "全屏":("Full screen","F11","全屏开关是 F11，已处于目标状态时不再切换。"),
    "键盘快捷方式":("Keyboard mapping","ALT+1","按键映射入口是 Alt+1。"),
    "切换标签页":("Switch to the next tab","CTRL+TAB","可用 Ctrl+Tab 切到下一标签。"),
    "打开设置菜单":("Toolbox","ALT+2","工具箱可通过 Alt+2 打开。"),
    "截图工具":("Screenshot","ALT+Q","模拟器截图快捷键是 Alt+Q。"),
}
_LIMIT=2*1024*1024
_cache={}


@dataclass(frozen=True)
class Guide:
    app:str
    topic:str

    @property
    def url(self):
        if self.topic not in {t for _,t,_ in _TOPICS}:
            return ""
        if self.app=="MuMu":
            return _MUMU if self.topic in _MU_KEYS else ""
        if self.app=="Chrome":
            return _GOOGLE+str(_CHROME.get(self.topic,157179))+"?hl=zh-Hans"
        if self.app in _APPS.values():
            return _MS+urlencode({"query":self.app+" "+self.topic})
        return ""


def select(hwnd,goal,label):
    if not hwnd:
        return None
    if game_window(hwnd):
        app="MuMu"
    else:
        try:
            app=_APPS.get(launch.identity(hwnd).name.lower())
        except Exception:
            return None
    if not app:
        return None
    for text in (goal,label):
        for pattern,topic,_ in _TOPICS:
            if re.search(pattern,text[:600],re.I):
                entry=Guide(app,topic)
                if entry.url:
                    return entry
    return None


class Visible(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts=[]
        self.depth=0

    def handle_starttag(self,tag,attrs):
        if tag in ("script","style","template","noscript","svg"):
            self.depth+=1

    def handle_endtag(self,tag):
        if tag in ("script","style","template","noscript","svg"):
            self.depth=max(0,self.depth-1)

    def handle_data(self,data):
        if not self.depth:
            self.parts.append(data)


def extract(entry,source):
    reader=Visible()
    reader.feed(source)
    text=re.sub(r"\s+","", "".join(reader.parts)).lower()
    if entry.app=="MuMu" and entry.topic in _MU_KEYS:
        label,keys,hint=_MU_KEYS[entry.topic]
        return hint if (label+":"+keys).lower().replace(" ","") in text else ""
    for _,topic,terms in _TOPICS:
        if topic==entry.topic:
            hits=[s for s in terms.split() if s.lower() in text]
            if len(hits)>=2:
                return "在当前画面核对候选入口："+ "、".join(hits[:6])+"。只使用实际存在、与目标相符的入口。"
    return ""


async def _read(url):
    async with httpx.AsyncClient(timeout=3,follow_redirects=False) as client:
        async with client.stream("GET",url,headers={"Accept":"text/html","Accept-Language":"zh-CN,zh;q=0.9"}) as r:
            if r.status_code!=200 or "text/html" not in r.headers.get("content-type","").lower():
                return ""
            buf=bytearray()
            async for part in r.aiter_bytes(32768):
                if len(buf)+len(part)>_LIMIT:
                    return ""
                buf.extend(part)
            return buf.decode("utf-8",errors="replace")


async def lookup(entry):
    if not entry or not entry.url:
        return ""
    # Memory only. Negative cache prevents a failed request on every retry.
    cachekey=entry
    old=_cache.get(cachekey)
    if old and time.monotonic()<old[0]:
        return old[1]
    try:
        async with asyncio.timeout(4):
            source=await _read(entry.url)
            result=await asyncio.to_thread(extract,entry,source) if source else ""
    except (TimeoutError,httpx.HTTPError,OSError,ValueError,AssertionError):
        result=""
    if len(_cache)>=64:
        _cache.pop(next(iter(_cache)))
    _cache[cachekey]=(time.monotonic()+(1800 if result else 60),result)
    return result
