"""No real window activation, process creation, user data or external calls."""
import asyncio
from pathlib import Path
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock,patch

import app_windows as apps


FILE=Path(r"C:\Apps\Sample Tool\Sample.exe")
OTHER=Path(r"C:\Other\Sample.exe")


def job(text="打开 Sample，查看列表",mode="new"):
    work=NS(mode=mode,goal=text,utterance=text)
    return NS(kill=NS(stopped=False),live=True,demo=False,point=None,
              dialog=NS(restored=False,work=work),focus_target=Mock())


class AppIdentity(unittest.TestCase):
    def test_shallow_popup_does_not_hide_the_minimized_work_window(self):
        g=apps.win32gui
        j=job("打开云舟台给春日小组发一个晚安")
        with (patch.object(g,"GetWindowText",return_value="云舟台") as title,
              patch.object(g,"IsIconic",side_effect=lambda h:h==22),
              patch.object(g,"GetWindowRect",return_value=(0,0,311,442)) as rect,
              patch.object(g,"GetWindowPlacement",return_value=((0,0,1030,690),))):
            self.assertEqual(apps.work_window(j,"云舟台",[11,22]),22)
            self.assertEqual(apps.work_window(job("打开云舟台"),"云舟台",[11,22]),11)
            rect.return_value=(0,0,870,545)
            self.assertEqual(apps.work_window(j,"云舟台",[11,22]),11)
            rect.return_value=(0,0,311,442)
            title.side_effect=lambda h:"云舟台" if h==11 else "其他账号"
            self.assertEqual(apps.work_window(j,"云舟台",[11,22]),11)

    def test_registry_values_are_paths_not_commands(self):
        self.assertEqual(apps._file('"'+str(FILE)+'",-1',icon=True),FILE)
        for value in (r"relative.exe",r"\\server\share\app.exe",r"C:\Test\..\App.exe",
                      r"C:\Apps\App.exe /test",r"C:\Apps\App.exe target.exe",r"C:\Apps\run.ps1",
                      r"C:\Apps\setup.exe",r"C:\Apps\update.exe",r"C:\Temp\app.exe",
                      r"C:\Apps\Tool.exe:alt.exe",r'"C:\App.exe" --run "another.exe"'):
            self.assertIsNone(apps._file(value,icon=True),value)

    def test_terminals_and_management_targets_never_reach_enumeration(self):
        with patch.object(apps.win32gui,"EnumWindows",side_effect=AssertionError("unexpected enumeration")):
            for text in ("",None,"cmd.exe","CMD","Windows Terminal","PowerShell 7","powershell_ise",
                         "wscript","mshta","regedit","pythonw.exe","任务管理器","控制面板","软件安装程序",
                         "删除脚本","每月更新","net","shell:run","脚本","示例/命令","run.bat|pause",
                         "custom.exe --flag","tool.cmd","installer","unins000","service.msc"):
                self.assertFalse(apps.windows(text),text)

    def test_exact_process_alias_and_signature(self):
        with (patch.object(apps,"_stamp",return_value=(1,2,3,4)),
              patch.object(apps,"_metadata",return_value=("sample","sampletool")),
              patch.object(apps,"_catalog",return_value={FILE:{"sample","样例"}}),
              patch.object(apps,"_signed",return_value=True) as signed):
            self.assertTrue(apps._identity(FILE,"sampletool"))
            self.assertTrue(apps._identity(FILE,"样例",starting=True))
            self.assertFalse(apps._identity(FILE,"sam"))
            self.assertFalse(apps._identity(FILE,"sampletool",starting=True))
            signed.return_value=False
            self.assertFalse(apps._identity(FILE,"sample"))
            self.assertFalse(apps._identity(FILE,"样例",starting=True))

    def test_local_junctions_are_checked_before_use(self):
        old=Path(r"C:\Apps")
        def info(p):
            return NS(st_file_attributes=apps.stat.FILE_ATTRIBUTE_REPARSE_POINT if p==old else 0,
                      st_reparse_tag=apps.stat.IO_REPARSE_TAG_MOUNT_POINT,st_mode=apps.stat.S_IFREG)
        with (patch.object(apps,"_drive",return_value=3),patch.object(Path,"lstat",info),
              patch.object(Path,"readlink",return_value=Path(r"\\?\E:\Moved")) as link):
            self.assertEqual(apps._local(FILE),Path(r"E:\Moved\Sample Tool\Sample.exe"))
            link.return_value=Path(r"\\?\UNC\host\share")
            self.assertIsNone(apps._local(FILE))
            link.return_value=old
            self.assertIsNone(apps._local(FILE))

    def test_size_and_foreground_rank_only_eligible_windows(self):
        def enum(visit,arg):
            for h in range(1,7):
                visit(h,arg)
        g=apps.win32gui
        with (patch.object(g,"EnumWindows",side_effect=enum),
              patch.object(g,"GetForegroundWindow",return_value=1),
              patch.object(g,"IsWindow",return_value=True),
              patch.object(g,"IsWindowVisible",side_effect=lambda h:h!=3),
              patch.object(g,"GetWindow",return_value=0),
              patch.object(g,"GetWindowLong",side_effect=lambda h,k:0x80 if h==5 and k==-20 else 0),
              patch.object(g,"IsIconic",side_effect=lambda h:h==4),
              patch.object(g,"GetWindowRect",side_effect=lambda h:(0,0,h*270,190)),
              patch.object(g,"GetWindowPlacement",return_value=(0,0,(0,0,840,620))),
              patch.object(g,"GetWindowText",side_effect=AssertionError("never inspect titles")),
              patch.object(apps,"_dwm",return_value=0),
              patch.object(apps.launch,"identity",side_effect=lambda h:OTHER if h==6 else FILE),
              patch.object(apps,"_identity",side_effect=lambda path,name:path==FILE and name=="sample")):
            self.assertEqual(apps.windows("Sample"),[1,2,4])
            self.assertFalse(apps.matches(5,"Sample"))
            self.assertTrue(apps.matches(4,"Sample"))
            self.assertFalse(apps.matches(6,"Sample"))


class Mentioned(unittest.TestCase):
    def setUp(self):
        self.visible=self.enterContext(patch.object(apps,"_visible",return_value=[(17,FILE)]))
        self.catalog=self.enterContext(patch.object(apps,"_catalog",return_value={FILE:{"青岚台","jk"}}))
        self.enterContext(patch.object(apps,"_metadata",return_value=("sample","sampletool")))
        self.enterContext(patch.object(apps,"_stamp",return_value=(1,2,3,4)))
        self.trust=self.enterContext(patch.object(apps,"_signed",return_value=True))
        self.enterContext(patch.object(apps.subprocess,"Popen",side_effect=AssertionError("no launch")))

    def test_only_return_the_users_own_spelling(self):
        for text,expected in (("给我JK春季读书小组里查内容","JK"),
                              ("在青岚台项目表上找任意记录","青岚台"),
                              ("在青岚台写下「明天在JK讨论吗？」","青岚台"),
                              ("给我 J K 项目表查资料","J K"),
                              ("请在ＪＫ里查阅今天的资料","ＪＫ"),
                              ("打开 Sample Tool，看看第一页","Sample Tool"),
                              ("在Sample上查看列表然后打开青岚台","Sample")):
            with self.subTest(text=text):
                j=job(text)
                self.assertEqual(apps.mentioned(j),expected)
                j.focus_target.assert_not_called()

    def test_no_untrusted_incidental_or_negative_target(self):
        for text in ("别在青岚台项目表操作","查询文章“在青岚台项目表上查找”","打开JK --console",
                     "打开JK /run","打开JK还是别的软件","搜索JK的最新版本","在企业青岚台里查表",
                     "打开JKStudio，查看详情","写入「打开JK」","从项目表中查找 JK","给我无关应用的内容"):
            self.assertEqual(apps.mentioned(job(text)),"",text)
        self.trust.return_value=False
        self.assertEqual(apps.mentioned(job("在青岚台项目表上找记录")),"")

    def test_collision_or_absent_window_cannot_expand_authority(self):
        self.visible.return_value=[(17,FILE),(18,OTHER)]
        self.assertEqual(apps.mentioned(job("打开 Sample Tool")),"")
        self.catalog.return_value={FILE:{"jk"},OTHER:{"jk工作台"}}
        self.assertEqual(apps.mentioned(job("给我JK工作台里的示例")),"JK工作台")
        self.visible.return_value=[]
        self.assertEqual(apps.mentioned(job("给我JK春季小组查看消息")),"")
        self.assertEqual(apps.mentioned(job("打开JK")),"JK")
        self.assertEqual(apps.mentioned(job("打开JK",mode="continue")),"")


class EnsureApp(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.launch=self.enterContext(patch.object(apps.subprocess,"Popen"))
        self.visible=self.enterContext(patch.object(apps,"windows",return_value=[]))
        self.verify=self.enterContext(patch.object(apps,"matches",return_value=True))
        self.path=self.enterContext(patch.object(apps.launch,"identity",return_value=FILE))
        self.front=self.enterContext(patch.object(apps.win32gui,"GetForegroundWindow",return_value=17))
        self.iconic=self.enterContext(patch.object(apps.win32gui,"IsIconic",return_value=False))
        self.catalog=self.enterContext(patch.object(apps,"_catalog",return_value={FILE:{"sample"}}))
        self.stamp=self.enterContext(patch.object(apps,"_stamp",return_value=(1,2,3,4)))
        self.signed=self.enterContext(patch.object(apps,"_identity",return_value=True))
        self.sleep=self.enterContext(patch.object(apps.asyncio,"sleep",return_value=None))

    async def test_minimized_window_requires_foreground_receipt(self):
        j=job("在 Sample 里搜索示例")
        self.visible.return_value=[17]
        self.iconic.side_effect=[True,False]
        self.assertEqual(await apps.ensure(j,"Sample"),17)
        j.focus_target.assert_called_once_with(17)
        self.launch.assert_not_called()

    async def test_running_app_precedes_free_form_object_without_a_pause(self):
        for text,name in (("给我JK春季读书小组里发一个明早见","JK"),
                          ("请给我 J K 春季读书小组查一下时间","JK"),
                          ("在青岚台项目表上找任意记录","青岚台"),
                          ("用青岚台 年度销量报表 查找南方分部","青岚台")):
            with self.subTest(text=text):
                self.visible.return_value=[17]
                self.assertEqual(await apps.ensure(job(text),name),17)
                self.visible.return_value=[]
                self.catalog.return_value={FILE:{apps._name(name)}}
                self.assertEqual(await apps.ensure(job(text),name),0)
                self.launch.assert_not_called()

    async def test_unrelated_prefix_or_quoted_app_cannot_take_focus(self):
        self.visible.return_value=[17]
        self.catalog.return_value={FILE:{"jk"},OTHER:{"jk工作台"}}
        self.front.return_value=10
        for text in ("给我JK工作台里找记录","给我JKstudio里面找记录","在另一个JK里找记录",
                     "“给我JK春季小组查看消息”","输入在JK里查看列表","如何在JK里查看消息"):
            self.assertEqual(apps._requested(job(text),"JK"),(False,False),text)
        self.launch.assert_not_called()

    async def test_hidden_or_closed_target_launched_once_without_arguments(self):
        j=job()
        self.visible.side_effect=[[],[],[],[17]]
        self.assertEqual(await apps.ensure(j,"Sample"),17)
        self.launch.assert_called_once()
        self.assertEqual(self.launch.call_args.args,([str(FILE)],))
        self.assertEqual(self.launch.call_args.kwargs["cwd"],str(FILE.parent))
        self.assertFalse(self.launch.call_args.kwargs["shell"])

    async def test_refuse_unbound_name_or_implicit_launch(self):
        for text in ("在 Sample 里打开文件","打开 SamplePro","不要打开 Sample","打开 Sample 吗",
                     "搜索打开 Sample 的方法","在文档里输入打开 Sample","打开其他程序","打开 Sample 教程"):
            j=job(text)
            self.assertEqual(await apps.ensure(j,"Sample"),0,text)
            j.focus_target.assert_not_called()
        self.assertEqual(await apps.ensure(job(mode="continue"),"Sample"),0)
        j=job()
        j.dialog.restored=True
        self.assertEqual(await apps.ensure(j,"Sample"),0)
        self.launch.assert_not_called()

    async def test_no_guess_between_products_or_replaced_binary(self):
        self.catalog.return_value={FILE:{"sample"},OTHER:{"sample"}}
        self.assertEqual(await apps.ensure(job(),"Sample"),0)
        self.catalog.return_value={FILE:{"sample"}}
        self.stamp.side_effect=[(1,2,3,4),(1,2,3,5)]
        self.assertEqual(await apps.ensure(job(),"Sample"),0)
        self.visible.return_value=[17,18]
        self.path.side_effect=[FILE,OTHER]
        j=job()
        self.assertEqual(await apps.ensure(j,"Sample"),0)
        self.launch.assert_not_called()
        j.focus_target.assert_not_called()

    async def test_cancel_after_discovery_and_before_launch(self):
        j=job()
        def interrupted(*args,**kwargs):
            j.kill.stopped=True
            return True
        self.signed.side_effect=interrupted
        with self.assertRaises(asyncio.CancelledError):
            await apps.ensure(j,"Sample")
        self.launch.assert_not_called()
        j.focus_target.assert_not_called()

    async def test_cancel_after_focus_request(self):
        j=job()
        self.visible.return_value=[17]
        self.front.return_value=10
        j.focus_target.side_effect=lambda h:setattr(j.kill,"stopped",True)
        with self.assertRaises(asyncio.CancelledError):
            await apps.ensure(j,"Sample")
        self.launch.assert_not_called()
