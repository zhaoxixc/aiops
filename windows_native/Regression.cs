#if ITEXE_TEST
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Net;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace WindowsAIAssistant.Native
{
    internal sealed partial class MainWindow
    {
        private static void Require(bool condition,string message){if(!condition)throw new InvalidOperationException(message);}
        private static async Task Until(Func<bool> predicate,int milliseconds=30000){var sw=Stopwatch.StartNew();while(sw.ElapsedMilliseconds<milliseconds){if(predicate())return;await Task.Delay(100);}throw new TimeoutException("等待测试结果超时");}
        private void RequireRealCheck(string device)
        {
            var records=J.Serializer().DeserializeObject(File.ReadAllText(Path.Combine(backend.DataDir,"report.json"))) as System.Collections.IEnumerable;
            var check=records.Cast<object>().Select(J.Obj).LastOrDefault(r=>J.Str(r,"kind")=="check");Require(check!=null,"没有保存实测记录");var value=J.Map(check,"result");
            Require(J.Str(J.Map(value,"device"),"id")==device,"实际体检目标错误");var evidence=J.List(value,"evidence");Require(evidence.Count>=3&&evidence.Any(r=>J.Str(r,"item")=="操作系统"&&!String.IsNullOrWhiteSpace(J.Str(r,"value"))),"体检缺少实际系统数据");
        }
        private async Task RunTestIfRequested()
        {
            string planPath=Environment.GetEnvironmentVariable("ITEXE_NATIVE_TEST_PLAN");if(String.IsNullOrEmpty(planPath))return;
            var plan=J.Parse(File.ReadAllText(planPath));string result=J.Str(plan,"result"), progress=J.Str(plan,"progress");
            Action<string> log=message=>{File.AppendAllText(progress,message+"\n",Encoding.UTF8);};
            try
            {
                Require(DirectCanvas.SuccessfulFrames>0,"Direct2D/DirectWrite 未成功绘制");Require(modules.Count==10,"体检列表数量异常");
                Require(checkList.Items[0].Id=="overview"&&checkList.Items[1].Id=="host_info","收集主机信息顺序异常");log("PASS Direct2D/DirectWrite、首屏和十项体检模块顺序");
                if(J.Str(plan,"mode")=="stress")await StressTest(plan,log);else if(J.Str(plan,"mode")=="visual")await VisualTest(plan,log);else if(J.Str(plan,"mode")=="dialogs")await DialogTest(plan,log);else await FunctionalTest(plan,log);
                File.WriteAllText(result,J.Dump(J.Make("ok",true,"d2d_frames",DirectCanvas.SuccessfulFrames,"feed_chars",feed.TextLength)));
            }
            catch(Exception ex){File.WriteAllText(result,J.Dump(J.Make("ok",false,"error",ex.ToString(),"feed_tail",feed.Text.Length>2000?feed.Text.Substring(feed.Text.Length-2000):feed.Text)));}
            finally{ExitWindow();}
        }

        private void CaptureLayout(string path)
        {
            DirectCanvas.CaptureBitmap=true;
            feed.SyncOverlays();
            var tableShots=new List<Tuple<IFeedOverlayCard,Control,Point>>();
            foreach(Control control in chatViewport.Controls)
            {
                IFeedOverlayCard card=control as IFeedOverlayCard;
                if(card!=null&&control.Visible&&control.Width>0)
                {
                    // DrawToBitmap misplaces nested custom controls relative to the root; hide overlay
                    // cards during capture and paint them explicitly after the RichEdit print pass.
                    tableShots.Add(Tuple.Create(card,control,root.PointToClient(control.PointToScreen(Point.Empty))));control.Visible=false;
                }
            }
            try
            {
                using(var bitmap=new Bitmap(root.Width,root.Height))
                {
                    root.DrawToBitmap(bitmap,new Rectangle(0,0,bitmap.Width,bitmap.Height));
                    if(!welcome&&feed.Visible)
                    {
                        CaptureRichEdit(bitmap);
                        Point vp=root.PointToClient(chatViewport.PointToScreen(Point.Empty));
                        using(var g=Graphics.FromImage(bitmap))
                        {
                            var clipState=g.Save();
                            g.SetClip(new Rectangle(vp.X,vp.Y,chatViewport.Width,chatViewport.Height),System.Drawing.Drawing2D.CombineMode.Intersect);
                            foreach(var shot in tableShots) shot.Item1.DrawTo(g,new Rectangle(shot.Item3.X,shot.Item3.Y,shot.Item2.Width,shot.Item2.Height));
                            g.Restore(clipState);
                        }
                    }
                    bitmap.Save(path,System.Drawing.Imaging.ImageFormat.Png);
                }
            }
            finally{foreach(var shot in tableShots)shot.Item2.Visible=true;DirectCanvas.CaptureBitmap=false;root.Invalidate(true);}
        }
        [StructLayout(LayoutKind.Sequential)]private struct PrintRect{internal int Left,Top,Right,Bottom;}
        [StructLayout(LayoutKind.Sequential)]private struct PrintRange{internal IntPtr DC,Target;internal PrintRect Area,Page;internal int Start,End;}
        [DllImport("user32.dll",EntryPoint="SendMessageW")]private static extern IntPtr PrintRich(IntPtr handle,int msg,IntPtr wparam,ref PrintRange range);
        [DllImport("user32.dll",EntryPoint="SendMessageW")]private static extern IntPtr ReleaseRichPrint(IntPtr handle,int msg,IntPtr wparam,IntPtr lparam);
        private void CaptureRichEdit(Bitmap bitmap)
        {
            Point p=root.PointToClient(feed.PointToScreen(Point.Empty));using(var g=Graphics.FromImage(bitmap))
            {
                using(var fill=new SolidBrush(feed.BackColor))g.FillRectangle(fill,p.X,p.Y,feed.Width-18,feed.Height);
                var rect=new PrintRect{Left=(int)(p.X*1440/g.DpiX),Top=(int)(p.Y*1440/g.DpiY),Right=(int)((p.X+feed.Width-18)*1440/g.DpiX),Bottom=(int)((p.Y+feed.Height)*1440/g.DpiY)};
                var page=new PrintRect{Right=(int)(bitmap.Width*1440/g.DpiX),Bottom=(int)(bitmap.Height*1440/g.DpiY)};IntPtr dc=g.GetHdc();
                try{var range=new PrintRange{DC=dc,Target=dc,Area=rect,Page=page,Start=0,End=-1};PrintRich(feed.Handle,0x0439,new IntPtr(1),ref range);ReleaseRichPrint(feed.Handle,0x0439,IntPtr.Zero,IntPtr.Zero);}finally{g.ReleaseHdc(dc);}
            }
        }
        private async Task VisualTest(Dictionary<string,object> plan,Action<string> log)
        {
            await Task.Delay(300);CaptureLayout(J.Str(plan,"welcome_preview"));StartFeed();
            feed.Add(Rtf.UserMessage("电脑最近很卡，请帮我检查一下。"));feed.Add(Rtf.Paragraph("Windows AI助手  ·  本机",3,true,21));
            feed.Add(Rtf.Paragraph("✓ 系统健康总览 · 已完成",3,true,19,6));feed.AddMarkdown("## 一句话结论\n\n目前内存占用处于正常范围，系统盘有一些可清理的缓存。\n\n## 实测证据\n\n| 检查项 | 结果 |\n| --- | --- |\n| 内存 | 16 GB / 使用 42% |\n| 磁盘 | C: 可用 28 GB |\n| 网络 | 连通  ·  正常 |\n\n## 建议\n\n1. 优先检查不常用的启动项。\n2. 使用以下命令查看系统内存：\n\n```powershell\nGet-CimInstance Win32_OperatingSystem\n```");
            string p=J.Str(plan,"visual_image");if(!String.IsNullOrEmpty(p))AddImageToFeed(p,"设备截图 · 预览");await Task.Delay(300);feed.Select(0,0);feed.ScrollToCaret();CaptureLayout(J.Str(plan,"chat_preview"));log("PASS 原生首屏与真实富文本布局位图（测试专用 GDI 捕获）");
        }

        private async Task FunctionalTest(Dictionary<string,object> plan,Action<string> log)
        {
            Require(J.Str(J.Map(config,"llm"),"model")=="mock-model","旧模型配置未读取");Require(hideThinking.Checked,"旧界面偏好未读取");
            Require(File.ReadAllText(Path.Combine(backend.DataDir,"history.json")).Contains("旧版用户消息"),"原历史未保留");
            await Task.Run(delegate{try{var request=(HttpWebRequest)WebRequest.Create(new Uri(backend.Origin,"api/config"));request.Proxy=null;using(var response=request.GetResponse()){}throw new InvalidOperationException("未认证 API 请求成功");}catch(WebException ex){using(var r=ex.Response as HttpWebResponse)Require(r!=null&&r.StatusCode==HttpStatusCode.Forbidden,"未认证 API 未拒绝");}});
            var value=J.Map(config,"llm");value["temperature"]=0.0;Require(J.Bool(await TestModel(J.Make("llm",value)),"ok"),"模型测试失败");await SaveModel(J.Make("llm",value));Require(Convert.ToDouble(J.Get(J.Map(config,"llm"),"temperature"))==0,"温度 0 保存失败");
            hideThinking.Checked=false;await Until(()=>!J.Bool(J.Parse(File.ReadAllText(Path.Combine(backend.DataDir,"ui_state.json"))),"hide_thinking",true));
            leftButton.PerformClick();Require(leftClosed,"左栏未折叠");leftButton.PerformClick();Require(!leftClosed,"左栏未展开");await ClearConversation(false);Require(File.ReadAllText(Path.Combine(backend.DataDir,"history.json")).Trim()=="[]","清屏后历史未重置");log("PASS 旧配置、历史、隐藏思考、清屏、模型测试温度 0 与 API 隔离");
            checkCategoryButtons[1].PerformClick();Require(checkList.Items.Count>0&&checkList.Items.Count<10,"体检分类失败");Require(checkList.Items[0].Id=="overview"&&checkList.Items[1].Id=="host_info","常用体检顺序失败");checkCategoryButtons[0].PerformClick();Require(checkList.Items.Count==10,"全部体检分类失败");
            SwitchTab(true);cmdInput.Text="Write-Output 'native local command ok'";await RunCommand();Require(cmdOutput.Text.Split('\n').Any(line=>line.Trim()=="native local command ok"),"本机命令没有真实输出");SwitchTab(false);await RunCheck("overview");Require(feed.Text.Contains("健康度"),"本机体检未显示结果");RequireRealCheck("local");await ClearConversation(false);log("PASS 本机命令真实输出、串行只读 PowerShell 体检实测证据及体检分类");
            CopyClient(J.Str(plan,"client_copy"));await backend.Download("api/remote/script",J.Str(plan,"script_copy"));Require(new FileInfo(J.Str(plan,"client_copy")).Length>1000000,"客户端复制失败");
            var device=await ConnectDevice(J.Str(plan,"address"),J.Str(plan,"code"),"回归测试电脑");string id=J.Str(device,"id");Require(activeId==id&&ActiveDevice!=null,"远程设备选择失败");search.Text="回归测试";Require(deviceList.Items.Count==1,"设备搜索失败");search.Text="";
            string group=await CreateGroup("测试分组");await RenameGroup(group,"测试分组改名");await AssignGroup(id,group);Require(J.Str(ActiveDevice,"group_name")=="测试分组改名","设备分组失败");await DeviceConnection(id,false);Require(J.Bool(ActiveDevice,"disconnected"),"断开失败");await DeviceConnection(id,true);Require(!J.Bool(ActiveDevice,"disconnected"),"重连失败");log("PASS 客户端和脚本另存、远程连接、搜索、分组、重命名、断开重连");
            await RunCheck("overview");Require(feed.Text.Contains("健康度"),"体检内容未渲染");RequireRealCheck(id);SwitchTab(true);
            cmdInput.Text="Write-Output 'native command ok'";
            Task remoteCommandConfirm=ClosePopup("远程命令确认","执行",null,delegate(Form f){Require(f.Text.Contains("远程命令确认")&&Descendants(f).OfType<Label>().Any(l=>l.Text.Contains("执行目标")&&l.Text.Contains("权限")),"远程命令确认缺少目标与权限说明");ToggleCheckBox opt=Descendants(f).OfType<ToggleCheckBox>().SingleOrDefault(c=>c.Text=="本次连接不再提示");Require(opt!=null&&!opt.Checked,"远程命令确认缺少未勾选的「本次连接不再提示」复选框");});
            await RunCommand();await remoteCommandConfirm;Require(cmdOutput.Text.Contains("执行目标")&&cmdOutput.Text.Split('\n').Any(line=>line.Trim()=="native command ok"),"远程命令没有真实输出");
            cmdInput.Text="Write-Output 'native command second'";
            Task remoteCommandAgain=ClosePopup("远程命令确认","执行",null,delegate(Form f){ToggleCheckBox opt=Descendants(f).OfType<ToggleCheckBox>().SingleOrDefault(c=>c.Text=="本次连接不再提示");Require(opt!=null&&!opt.Checked,"第二次远程命令确认复选框状态异常");});
            await RunCommand();await remoteCommandAgain;Require(cmdOutput.Text.Split('\n').Any(line=>line.Trim()=="native command second"),"第二次远程命令没有真实输出");
            cmdInput.Text="Write-Output 'native command third'";
            Task remoteCommandThird=ClosePopup("远程命令确认","执行",null,delegate(Form f){ToggleCheckBox opt=Descendants(f).OfType<ToggleCheckBox>().Single(c=>c.Text=="本次连接不再提示");opt.Checked=true;});
            await RunCommand();await remoteCommandThird;Require(cmdOutput.Text.Split('\n').Any(line=>line.Trim()=="native command third"),"第三次远程命令没有真实输出");
            cmdInput.Text="Write-Output 'native command fourth'";
            await RunCommand();Require(!Application.OpenForms.Cast<Form>().Any(f=>f.Text=="远程命令确认"&&f.Visible)&&cmdOutput.Text.Split('\n').Any(line=>line.Trim()=="native command fourth"),"勾选本次连接不再提示后仍弹出远程命令确认");
            await DeviceConnection(id,false);await DeviceConnection(id,true);
            SwitchTab(true);cmdInput.Text="Write-Output 'native command after reconnect'";
            Task remoteCommandReconnect=ClosePopup("远程命令确认","执行",null,delegate(Form f){ToggleCheckBox opt=Descendants(f).OfType<ToggleCheckBox>().SingleOrDefault(c=>c.Text=="本次连接不再提示");Require(opt!=null,"重连后远程命令确认缺少复选框");});
            await RunCommand();await remoteCommandReconnect;Require(cmdOutput.Text.Split('\n').Any(line=>line.Trim()=="native command after reconnect"),"重连后远程命令没有真实输出");SwitchTab(false);
            await AddFile(J.Str(plan,"document"),"diagnostic.txt");await AddFile(J.Str(plan,"image"),"sample.png");Require(attachments.Count==2,"附件添加失败");input.Text="请检查并给出测试修复建议";await SendChat();Require(gotFinal&&feed.Text.Contains("一句话结论"),"最终 Markdown 内容未渲染");Require(feed.Text.Contains("修改方案")&&feed.Text.Contains("sample.png"),"建议或图片未显示");
            var fixWait=Stopwatch.StartNew();while(fixWait.ElapsedMilliseconds<15000&&fixes.Count!=1){await RefreshFixes(true);await Task.Delay(120);}
            Require(fixes.Count==1,"修改方案数量异常: "+fixes.Count);log("PASS 远程体检、命令、原图与文档、多轮工具调用、Markdown 渲染");
            string fixId=J.Str(fixes[0],"id");ShowProposal(fixId);Require(approveButton.Enabled,"审批按钮不可用");await FixAction("approve",false);
            var watch=Stopwatch.StartNew();while(watch.ElapsedMilliseconds<120000&&J.Str(fixes.Find(f=>J.Str(f,"id")==fixId),"status")!="done"){await Task.Delay(350);await RefreshFixes(true);}Require(J.Str(fixes.Find(f=>J.Str(f,"id")==fixId),"status")=="done","审批未成功");showOps=true;RenderFixes();fixList.SelectId(fixId);await FixAction("rollback",false);
            watch.Restart();while(watch.ElapsedMilliseconds<120000&&J.Str(fixes.Find(f=>J.Str(f,"id")==fixId),"rollback_status")!="done"){await Task.Delay(350);await RefreshFixes(true);}Require(J.Str(fixes.Find(f=>J.Str(f,"id")==fixId),"rollback_status")=="done","还原未成功");
            await ExportReport("current",J.Str(plan,"report")); Require(File.ReadAllText(J.Str(plan,"report")).Contains("已还原"),"导出报告异常");Require(Directory.Exists(Path.Combine(backend.DataDir,"backups")),"备份不存在");log("PASS 审批、备份、还原、报告文件");
            string feedBeforeClear=feed.Text;Task clearPopup=ClosePopup("清空操作记录","清空记录");var clearTask=ClearFixHistory();await clearPopup;await clearTask;await RefreshFixes(true);
            Require(fixes.Count==0,"清空操作记录后仍有残留记录");Require(feed.Text==feedBeforeClear,"清空操作记录改变了对话内容");Require(Directory.Exists(Path.Combine(backend.DataDir,"backups")),"清空操作记录误删了备份");log("PASS 操作记录手动清空（待确认方案与备份文件保留）");
            string content=feed.Text;for(int i=0;i<3;i++){WindowState=FormWindowState.Minimized;await Task.Delay(100);WindowState=FormWindowState.Normal;await Task.Delay(100);Require(feed.Text==content,"窗口恢复丢失内容");}await DeleteGroup(group);log("PASS 三次任务栏恢复、设备分组删除及原有数据状态");
        }

        private async Task StressTest(Dictionary<string,object> plan,Action<string> log)
        {
            StartFeed();var md=new StringBuilder();for(int i=1;i<=80;i++){if(i>1)md.Append("\n\n");md.AppendFormat("## 检查结果 {0}\n**设备状态：** 正常，检查信息已记录。\n\n| 检查项 | 结果 |\n| --- | --- |\n| 驱动 | 正常 |\n| 网络 | 正常 |\n\n```powershell\nGet-Date\n```",i);}
            string markdown=md.ToString();var timer=Stopwatch.StartNew();for(int round=1;round<=5;round++){
                streamPart=null;streamText.Clear();gotFinal=false;timer.Restart();for(int p=0;p<markdown.Length;p+=16)eventQueue.Enqueue(J.Make("type","assistant_delta","text",markdown.Substring(p,Math.Min(16,markdown.Length-p))));eventQueue.Enqueue(J.Make("type","final","content",markdown));DrainEvents();feed.Refresh();Require(gotFinal,"长回复最终事件未渲染");log("TEXT "+round+" "+timer.ElapsedMilliseconds);await Task.Delay(1200);}
            Require(feed.Text.Contains("检查结果 80"),"长回复最后内容缺失");feed.Select(0,0);feed.ScrollToCaret();await Task.Delay(200);feed.Select(feed.TextLength,0);feed.ScrollToCaret();
            string longContent=feed.Text;WindowState=FormWindowState.Minimized;await Task.Delay(150);WindowState=FormWindowState.Normal;await Task.Delay(150);Require(feed.Text==longContent&&feed.Visible,"长回复窗口恢复异常");log("PASS 长对话最小化恢复完整");
            var imagePaths=J.Get(plan,"images") as System.Collections.IEnumerable;int index=0;foreach(var path in imagePaths){AddImageToFeed(Convert.ToString(path),"4K 图片 "+(++index));if(index%4==0){feed.Refresh();log("IMAGE "+index);await Task.Delay(1200);}}
            string first=Convert.ToString(imagePaths.Cast<object>().First());using(var bitmap=ImageFiles.Fit(first,1200,780)){Require(bitmap.Width<=1200&&bitmap.Height<=780,"图片预览缩放异常");log("PREVIEW "+bitmap.Width+"x"+bitmap.Height);await Task.Delay(1000);}
            Require(WicDecoder.SuccessfulImages>=13,"WIC 图片缩放未成功使用");log("PASS WIC 缩略图与窗口尺寸预览");
            string webp=J.Str(plan,"webp");if(webp.Length>0){using(var decoded=WicDecoder.Fit(webp,320,180))log(decoded==null?"WEBP WIC decoder unavailable":"PASS WebP WIC 原图缩略预览");}
            feed.ClearFeed();reasons.Clear();RenderWelcome();feed.Refresh();log("CLEARED");await Task.Delay(1200);
        }
    }
}
#endif
