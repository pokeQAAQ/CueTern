"""The compact bar shows a brief local objective, not a task transcript."""
import unittest

from dialog import Conversation
from pace import caption


class TaskCaptions(unittest.TestCase):
    def test_compound_requests_name_the_destination(self):
        cases={
            "请打开 Edge 浏览器，然后搜索 Python 文档，告诉我版本号":"查阅 Python 文档",
            "搜索并打开微软官网，读取标题":"打开微软官网",
            "找到并打开记事本":"打开记事本",
            "打开计算器和画图，最后打开记事本":"打开计算器、画图、记事本",
            "搜索教程，把页面标题写到记事本":"查阅资料并做笔记",
            "帮我打开 MuMu 模拟器，进去以后找到 FGO 并打开":"MuMu · 启动 FGO",
            "打开MuMu模拟器并启动FGO":"MuMu · 启动 FGO",
            "打开浏览器，搜索扫雷并开始游玩":"查找并启动扫雷",
            "阅读归档里的南方组的最终报告，告诉我报告编号":"查看南方组编号",
            "往下滑动直到找到设置然后点开它":"找到并打开设置",
            "点击搜索框，输入示例，然后回车搜索，点开第一个结果":"搜索并打开结果",
            "刚才的不对，我说的是 FGO":"改为 FGO",
        }
        for instruction,title in cases.items():
            with self.subTest(instruction=instruction):
                self.assertEqual(caption(instruction),title)

    def test_body_before_or_after_verb_is_hidden(self):
        for message in ("把「示例正文」写到记事本","输入示例正文到搜索框","把示例正文输入到搜索框",
                        "把示例正文复制下来","粘贴示例正文","把示例正文发送给同事",
                        "给示例正文发消息","请在记事本里填写示例正文","不要发送示例正文"):
            self.assertNotIn("示例正文",caption(message))
        self.assertEqual(caption("不要发送示例正文"),"暂不发送消息")
        self.assertIn("输入法",caption("打开输入法设置"))

    def test_sensitive_strings_and_direction_controls(self):
        for item in ("密\u200b码是示例","用户名是示例","令牌 token","电子邮箱","手机号",
                     "１２３４５６７８","1234 5678","https://example.org/","用户的聊天记录"):
            self.assertEqual(caption("查看"+item),"处理当前任务")
        self.assertEqual(caption("打开\u202e计算器"),"打开计算器")
        self.assertLessEqual(len(caption("查阅"+"a b "*100)),28)

    def test_resume_preserves_title_and_retarget_changes_it(self):
        dialog=Conversation()
        for line in ("在浏览器搜索 Python 文档，然后告诉我版本号","","继续啊"):
            dialog.submit(dict(live=True,text=line,spoken=True))
            self.assertEqual(dialog.caption,"查阅 Python 文档")
            dialog.complete("paused","已暂停")
            dialog=Conversation.from_snapshot(dialog.snapshot())
            self.assertEqual(dialog.caption,"查阅 Python 文档")
        dialog.submit(dict(live=True,text="不要打开浏览器了，改为打开计算器",spoken=True))
        self.assertEqual(dialog.caption,"打开计算器")
