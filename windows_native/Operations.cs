using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace WindowsAIAssistant.Native
{
    internal sealed class Choice
    {
        internal readonly string Id, Name;
        internal Choice(string id, string name) { Id = id; Name = name; }
        public override string ToString() { return Name; }
    }

    internal sealed partial class MainWindow
    {
        private Dictionary<string, object> ActiveDevice { get { return devices.Find(d => J.Str(d,"id") == activeId); } }
        private Dictionary<string, object> SelectedDevice { get { return devices.Find(d => J.Str(d,"id") == deviceList.SelectedId); } }
        private string TargetId { get { return ActiveDevice == null ? "local" : activeId; } }
        private static string EscKey(string value) { return Uri.EscapeDataString(value ?? ""); }
        private static string DeviceState(Dictionary<string, object> d)
        {
            if (J.Bool(d,"busy")) return "执行中"; if (J.Bool(d,"disconnected")) return "已断开";
            if (!J.Bool(d,"online",true)) { string kind = J.Str(d,"error_kind"); return kind == "auth" ? "配对码已变更" : (kind == "pair_denied" ? "对方已移除信任" : "离线"); }
            return "在线";
        }
        private static string DeviceCodeHint(Dictionary<string,object> d) { return J.Str(d,"code_type") == "mac" ? "MAC: " + J.Str(d,"code_mac") : J.Str(d,"code_type") == "random" ? "随机配对码" : ""; }
        // 设备卡片上的传输加密状态（由最近一次成功连接协商出的协议决定）
        private static string DeviceTransportText(Dictionary<string,object> d)
        {
            string t = J.Str(d,"transport").ToLowerInvariant();
            if (t == "v4") return "加密 v4";
            if (t == "v3") return "加密 v3";
            if (t == "v2") return "未加密 v2";
            return "";
        }
        private static string JoinDeviceCardInfo(string group, string transport, string code)
        {
            string text = group ?? "";
            if (!String.IsNullOrEmpty(transport)) text += (text.Length > 0 ? "·" : "") + transport;
            if (!String.IsNullOrEmpty(code)) text += (text.Length > 0 ? "·" : "") + code;
            return text;
        }
        private static bool DeviceCardDetailFits(string text, int maxWidth)
        {
            if (String.IsNullOrEmpty(text)) return true;
            Size size = TextRenderer.MeasureText(text, Theme.Small, new Size(2000, 100),
                TextFormatFlags.NoPadding | TextFormatFlags.NoPrefix | TextFormatFlags.SingleLine);
            return size.Width <= maxWidth;
        }
        // v3.0.58：设备卡片第三行不再显示「分组：」前缀，按 分组名 · 加密状态 · MAC 的顺序紧凑排版；
        // 分组名较长时先省略「MAC: 」标签，再截断分组名并保留省略号，确保传输加密状态与 MAC 始终完整显示。
        private static string DeviceCardDetail(Dictionary<string,object> d, int maxWidth)
        {
            string group = J.Str(d,"group_name");
            string transport = DeviceTransportText(d);
            string code = DeviceCodeHint(d);
            if (group.Length == 0 && transport.Length == 0 && code.Length == 0) return J.Str(d,"os");
            string codeCompact = code.StartsWith("MAC: ", StringComparison.Ordinal) ? code.Substring(5) : code;
            string candidate = JoinDeviceCardInfo(group, transport, code);
            if (DeviceCardDetailFits(candidate, maxWidth)) return candidate;
            candidate = JoinDeviceCardInfo(group, transport, codeCompact);
            if (DeviceCardDetailFits(candidate, maxWidth)) return candidate;
            if (group.Length > 0)
            {
                for (int len = group.Length - 1; len >= 2; len--)
                {
                    candidate = JoinDeviceCardInfo(group.Substring(0, len) + "…", transport, codeCompact);
                    if (DeviceCardDetailFits(candidate, maxWidth)) return candidate;
                }
                candidate = JoinDeviceCardInfo("…", transport, codeCompact);
                if (DeviceCardDetailFits(candidate, maxWidth)) return candidate;
            }
            candidate = JoinDeviceCardInfo("", transport, codeCompact);
            if (DeviceCardDetailFits(candidate, maxWidth)) return candidate;
            return JoinDeviceCardInfo("", transport, "");
        }
        private static string DeviceCardTooltip(Dictionary<string,object> d)
        {
            string group = J.Str(d,"group_name");
            string transport = DeviceTransportText(d);
            string code = DeviceCodeHint(d);
            var parts = new List<string>();
            if (group.Length > 0) parts.Add("分组：" + group);
            if (code.Length > 0) parts.Add(code);
            if (transport.Length > 0) parts.Add(transport);
            if (parts.Count == 0) parts.Add(J.Str(d,"os"));
            return String.Join(" · ", parts.ToArray());
        }
        private static string ShortOs(string value){var m=Regex.Match(value??"",@"Windows[-\s]?(\d+)",RegexOptions.IgnoreCase);return m.Success?"Windows "+m.Groups[1].Value:value??"";}
        private static bool MatchDevice(Dictionary<string,object> d, string query)
        {
            string hay = String.Join(" ", new[]{"name","host","port","hostname","os","user","group_name","code_mac","id","code_type","transport"}.Select(k=>J.Str(d,k))) + " " + J.Str(d,"code_mac").Replace(":","") + " " + DeviceCodeHint(d) + " " + DeviceTransportText(d);
            return Regex.Split(query.Trim(),@"\s+").All(t => hay.IndexOf(t,StringComparison.OrdinalIgnoreCase)>=0);
        }

        private void ApplyDevices(Dictionary<string,object> result)
        {
            devices = J.List(result,"devices"); groups = J.List(result,"groups");
            var liveIds = new HashSet<string>(devices.Select(x => J.Str(x, "id")));
            cmdConfirmSuppressed.RemoveWhere(id => !liveIds.Contains(id));
            bool activeLost = false;
            if (activeId != "local" && ActiveDevice == null) { activeId = "local"; activeLost = true; if (ready) SavePreference(J.Make("active_device",activeId)); }
            var chosen = groupFilter.SelectedItem as Choice; string filter = chosen == null ? "all" : chosen.Id;
            groupBinding = true;
            var groupChoices = new List<object>(); groupChoices.Add(new Choice("all","全部分组")); groupChoices.Add(new Choice("","未分组")); foreach(var g in groups) groupChoices.Add(new Choice(J.Str(g,"id"),J.Str(g,"name")));
            int index = 0; for(int i=0;i<groupChoices.Count;i++) if(((Choice)groupChoices[i]).Id==filter) index=i; groupFilter.SetItems(groupChoices, index); groupBinding=false;
            RenderDevices(); UpdateTarget();
            // v3.0.54：当前选中的远程设备已不在列表时，同步回本机并加载本机独立的对话历史
            if (activeLost && ready && !chatBusy && checksRunning.Count == 0) { lastChatDevice = "local"; ShowChatHistory(null); Observe(LoadChatHistory("local")); }
            if (activeLost) Observe(LoadCheckSummary("local"));
        }
        private void RenderDevices()
        {
            string query=search.Text; string filter=groupFilter.SelectedItem is Choice ? ((Choice)groupFilter.SelectedItem).Id : "all";
            var list = new List<Card>(); var local = J.Make("name","本机自助","host",J.Str(status,"hostname"),"hostname",J.Str(status,"hostname"),"os",J.Str(status,"os"),"user",J.Str(status,"user"),"id","local");
            if (filter=="all" && MatchDevice(local,query)) list.Add(new Card("local","本机自助",J.Str(status,"hostname","本机"),ShortOs(J.Str(status,"os"))+" · "+(J.Bool(status,"is_admin")?"管理员":"标准用户"),"当前本机"));
            foreach(var d in devices)
            {
                if ((filter!="all" && J.Str(d,"group_id")!=filter) || !MatchDevice(d,query)) continue;
                string state=DeviceState(d);
                int maxDetailWidth = deviceList != null && deviceList.ClientSize.Width > 80 ? Math.Max(120, deviceList.ClientSize.Width - 41) : 197;
                string detail = DeviceCardDetail(d, maxDetailWidth);
                if(detail.Trim().Length==0) detail=J.Str(d,"os");
                var card = new Card(J.Str(d,"id"),J.Str(d,"name"),J.Str(d,"host")+":"+J.Str(d,"port"),detail,state)
                {
                    BadgeColor = state=="在线"?Theme.Green:(state=="执行中"?Theme.InfoText:(state=="已断开"?Theme.Amber:Theme.Red)),
                    Tooltip = DeviceCardTooltip(d)
                };
                list.Add(card);
            }
            deviceList.SetCards(list,activeId); deviceCount.Text="诊断设备  ·  "+(query.Trim().Length>0||filter!="all"?"匹配 ":"")+list.Count+" 台";
            if(leftStack!=null){leftStack.SuspendLayout();leftStack.RowStyles[4].Height=Math.Min(220,Math.Max(84,list.Count*77+5));leftStack.RowStyles[5].Height=devices.Count>0?34:0;leftStack.ResumeLayout(true);}
        }
        private async Task RefreshDevices(bool ping)
        {
            if (devicePolling || closing) return; devicePolling=true;
            try { var result=await backend.Get("api/devices"+(ping?"?ping=1":"")); string json=J.Dump(result); if(json!=lastDeviceJson){lastDeviceJson=json;ApplyDevices(result);} }
            finally { devicePolling=false; }
        }
        private async Task ReloadDevices()
        {
            // A user action must refresh after any pre-existing probe has completed.
            while(devicePolling && !closing) await Task.Delay(35); lastDeviceJson=""; await RefreshDevices(false);
        }
        private void SelectDevice(string id, bool persist)
        {
            if(id!="local"&&!devices.Any(d=>J.Str(d,"id")==id)) id="local";
            bool changed = id != activeId;
            if (changed && (chatBusy || checksRunning.Count > 0)) { SetStatus("当前正在排查或检测中，请先停止或等待完成后再切换主机", true); return; }
            activeId=id; RenderDevices(); UpdateTarget(); if(persist) SavePreference(J.Make("active_device",id));
            // v3.0.54：切换主机时先清空上一台主机的对话视图，再读取该主机自己的独立对话历史
            if (changed) { lastChatDevice = id; ShowChatHistory(null); Observe(LoadChatHistory(id)); }
            if (changed) Observe(LoadCheckSummary(id));
        }
        private void UpdateTarget()
        {
            var d=ActiveDevice; hostLabel.Text=d==null?J.Str(status,"hostname","本机")+" · 本机":J.Str(d,"name")+" · 远程";
            string stateText = d == null ? "" : DeviceState(d);
            string transportTag = d == null ? "" : DeviceTransportText(d);
            osLabel.Text=d==null?ShortOs(J.Str(status,"os"))+" · "+(J.Bool(status,"is_admin")?"管理员":"标准用户"):J.Str(d,"host")+":"+J.Str(d,"port")+" · "+stateText+(transportTag.Length>0?" · "+transportTag:"");
            osLabel.ForeColor = d != null && stateText != "在线" ? (stateText == "离线" || stateText == "配对码已变更" || stateText == "对方已移除信任" ? Theme.Red : Theme.Amber) : Theme.Muted;
            string priv = d == null ? ("权限：" + (J.Bool(status,"is_admin")?"管理员":"标准用户（勾选管理员将弹出 UAC）"))
                : ("权限：" + (J.Bool(d,"elevated") ? "管理员（远程设备当前权限）" : "标准用户（远程设备当前权限）"));
            commandTarget.Text=(d==null?"执行目标：本机 "+J.Str(status,"hostname"):"执行目标：远程电脑 "+J.Str(d,"name")+"（"+J.Str(d,"host")+":"+J.Str(d,"port")+"）")+" · "+priv;
            elevate.Visible=d==null; if(d!=null)elevate.Checked=false;
        }
        private bool RequireOnline()
        {
            var d=ActiveDevice; if(d==null||DeviceState(d)=="在线"||DeviceState(d)=="执行中")return true;
            string state = DeviceState(d);
            if (state == "配对码已变更") SetStatus("远程设备「" + J.Str(d,"name") + "」的配对码已变更，请重连或重新填写连接信息。", true);
            else if (state == "对方已移除信任") SetStatus("对方已在客户端移除了对本机的信任（" + J.Str(d,"name") + "）：需对方在「信任管理」中恢复允许后重连。", true);
            else if (state == "已断开") SetStatus("远程设备「" + J.Str(d,"name") + "」已断开连接，请先重连或切换本机。", true);
            else SetStatus("远程设备未在线，请先重连或切换本机。", true);
            return false;
        }
        private async Task<Dictionary<string,object>> ConnectDevice(string address,string code,string name)
        {
            if(String.IsNullOrWhiteSpace(address)||String.IsNullOrWhiteSpace(code))throw new ArgumentException("请填写连接地址和配对码");
            var result=await backend.Post("api/devices",J.Make("host",address.Trim(),"code",code.Trim(),"name",name.Trim())); var d=J.Map(result,"device");
            cmdConfirmSuppressed.Remove(J.Str(d, "id"));
            await ReloadDevices(); SelectDevice(J.Str(d,"id"),true); SetStatus("已连接远程设备「"+J.Str(d,"name")+"」"); return d;
        }
        private async Task DeviceConnection(string id,bool reconnect)
        {
            if(id=="local"||String.IsNullOrEmpty(id))return;
            string error = null;
            try { await backend.Post("api/devices/"+EscKey(id)+(reconnect?"/reconnect":"/disconnect"),J.Make()); }
            catch (Exception ex) { error = ex.Message; }
            if (error != null)
            {
                await ReloadDevices();
                SetStatus("重连失败：" + error, true);
                return;
            }
            // 每次重连/断开都视为新的连接：下一次远程命令需要重新确认。
            cmdConfirmSuppressed.Remove(id);
            await ReloadDevices();
            if(reconnect)SelectDevice(id,true); SetStatus(reconnect?"远程设备已重连":"远程设备已断开");
        }
        private Task ToggleConnection() { var d=SelectedDevice; return d==null?Task.FromResult(0):DeviceConnection(J.Str(d,"id"),DeviceState(d)!="在线"&&DeviceState(d)!="执行中"); }
        private async Task RemoveDevice()
        {
            var d=SelectedDevice;if(d==null)return;if(ShowNotice(this,"删除设备","删除远程设备「"+J.Str(d,"name")+"」的连接记录？","确定删除",true,true)!=DialogResult.Yes)return;
            cmdConfirmSuppressed.Remove(J.Str(d, "id"));
            await backend.Delete("api/devices/"+EscKey(J.Str(d,"id")));await ReloadDevices();SetStatus("设备记录已删除");
        }
        private async Task<string> CreateGroup(string name) { var r=await backend.Post("api/groups",J.Make("name",name.Trim()));await ReloadDevices();return J.Str(J.Map(r,"group"),"id"); }
        private async Task RenameGroup(string id,string name) { await backend.Post("api/groups/"+EscKey(id)+"/rename",J.Make("name",name.Trim()));await ReloadDevices(); }
        private async Task DeleteGroup(string id) { await backend.Delete("api/groups/"+EscKey(id));await ReloadDevices(); }
        private async Task AssignGroup(string device,string group) { await backend.Post("api/devices/"+EscKey(device)+"/group",J.Make("group_id",group??""));await ReloadDevices();SetStatus("设备分组已更新"); }

        private void RenderChecks()
        {
            // v3.0.58 增补：每个模块显示最近一次健康度徽标；收起时仅显示名称 + 分数 + 摘要，不再铺开说明
            string filter=checkCategory; var cards=new List<Card>();
            foreach(var m in modules)
            {
                if(filter!="全部"&&J.Str(m,"category")!=filter)continue;
                string id=J.Str(m,"id"),badge="";string subtitle=J.Str(m,"desc");Color badgeColor=Theme.Green;
                if(checksRunning.Contains(id)){badge="检测中…";badgeColor=Theme.InfoText;}
                else
                {
                    Dictionary<string,object> last;
                    if(checkLast.TryGetValue(id,out last))
                    {
                        int score=J.Int(last,"score",0),issues=J.Int(last,"issue_count",0);
                        badge=score.ToString(CultureInfo.InvariantCulture)+" 分"+(issues>0?" · "+issues.ToString(CultureInfo.InvariantCulture)+" 项":"");
                        badgeColor=score>=85?Theme.Green:(score>=65?Theme.Amber:Theme.Red);
                        if(checkCollapsed){string sm=J.Str(last,"summary");if(sm.Length>0)subtitle=sm.Length>34?sm.Substring(0,34)+"…":sm;}
                    }
                }
                cards.Add(new Card(id,J.Str(m,"name"),subtitle,"",badge){BadgeColor=badgeColor});
            }
            checkList.SetCards(cards,checkList.SelectedId);
            if(checkToggleButton!=null){string want=checkCollapsed?"展开":"收起";if(checkToggleButton.Text!=want)checkToggleButton.Text=want;checkToggleButton.Invalidate();}
        }
        private void ToggleCheckCollapsed()
        {
            checkCollapsed=!checkCollapsed;RenderChecks();
            SavePreference(J.Make("check_collapsed",checkCollapsed));
        }
        private async Task LoadCheckSummary(string deviceId)
        {
            if(closing)return;
            string did=String.IsNullOrEmpty(deviceId)?"local":deviceId;
            try
            {
                var summary=await backend.Get("api/checks/summary?device_id="+EscKey(did));
                if(closing||did!=TargetId)return;
                checkLast.Clear();
                foreach(var item in J.List(summary,"items")){string cid=J.Str(item,"id");if(cid.Length>0&&J.Bool(item,"ran"))checkLast[cid]=item;}
                RenderChecks();
            }
            catch { }
        }
        private static Dictionary<string,object> BuildCheckSummaryCard(Dictionary<string,object> result,string id)
        {
            int errors=0,warns=0,infos=0,oks=0;var keyList=new List<object>();
            foreach(var f in J.List(result,"findings"))
            {
                string lv=J.Str(f,"level");
                if(lv=="error")errors++;else if(lv=="warn")warns++;else if(lv=="info")infos++;else if(lv=="ok")oks++;
                if((lv=="error"||lv=="warn")&&keyList.Count<3)keyList.Add(J.Make("level",lv,"title",J.Str(f,"title"),"detail",J.Str(f,"detail")));
            }
            return J.Make("id",id,"name",J.Str(result,"name"),"score",J.Int(result,"score",0),"summary",J.Str(result,"summary"),
                "error_count",errors,"warn_count",warns,"info_count",infos,"ok_count",oks,"issue_count",errors+warns,
                "key_findings",keyList.ToArray(),"evidence_count",J.List(result,"evidence").Count,"finding_count",J.List(result,"findings").Count,"ran",true);
        }
        private void SelectCheckCategory(string category){checkCategory=category;foreach(var button in checkCategoryButtons){button.Primary=button.Text==category;button.Invalidate();}RenderChecks();}
        private async Task RunCheck(string id)
        {
            if(!ready||checksRunning.Contains(id)||!RequireOnline())return; var module=modules.Find(m=>J.Str(m,"id")==id);if(module==null)return;
            string target=TargetId;chatReloadSeq++;SwitchTab(false);StartFeed();checksRunning.Add(id);activeWork++;RenderChecks();
            var block=feed.Add(Rtf.Para(Rtf.Chip("正在检测",3,4)+" "+Rtf.Span(J.Str(module,"name"),3,true),22,70,60,120)+Rtf.Para(Rtf.Span("正在只读采集设备数据，请稍候…",2),19,80,0,120));
            try
            {
                var response=await backend.Post("api/checks/"+EscKey(id)+"/run",J.Make("device_id",target));var result=J.Map(response,"result");
                string savedPath=J.Str(result,"saved_path");
                var card=J.Map(response,"summary_card");if(card.Count==0)card=BuildCheckSummaryCard(result,id);
                int score=J.Int(card,"score",J.Int(result,"score",0)),issues=J.Int(card,"issue_count",0);
                // 体检摘要卡：模块名 + 健康度（保留「健康度」文案供回归测试与界面识别）+ 问题计数 + 关键发现（不铺开全部日志）
                var builder=new StringBuilder(Rtf.Para(Rtf.Chip("体检摘要",3,4)+" "+Rtf.Span(J.Str(result,"name"),1,true)+"  "+Rtf.Chip("健康度 "+score.ToString(CultureInfo.InvariantCulture),score>=85?3:(score>=65?7:11),score>=85?4:(score>=65?12:15)),20,60,105,140,140,8));
                builder.Append(Rtf.Para(Rtf.Span("执行设备：",2)+Rtf.Span(J.Str(J.Map(result,"device"),"name","本机"),1),18,45,6,140,140,8));
                string summaryText=J.Str(card,"summary",J.Str(result,"summary"));
                if(summaryText.Length>0)builder.Append(Rtf.Para(Rtf.Span(summaryText,1),20,55,14,140,140,8));
                builder.Append(Rtf.Para(
                    Rtf.Chip("严重 "+J.Int(card,"error_count",0).ToString(CultureInfo.InvariantCulture),11,15)+" "+
                    Rtf.Chip("注意 "+J.Int(card,"warn_count",0).ToString(CultureInfo.InvariantCulture),7,12)+" "+
                    Rtf.Chip("提示 "+J.Int(card,"info_count",0).ToString(CultureInfo.InvariantCulture),3,6)+" "+
                    Rtf.Chip("正常 "+J.Int(card,"ok_count",0).ToString(CultureInfo.InvariantCulture),3,4),17,55,8,140,140,0));
                bool hasKey=false;
                foreach(var kf in J.List(card,"key_findings"))
                {
                    if(!hasKey){builder.Append(Rtf.Para(Rtf.Span("关键发现",2,true),18,35,12,140,140,0));hasKey=true;}
                    builder.Append(Rtf.Finding(J.Str(kf,"level","warn"),J.Str(kf,"title"),J.Str(kf,"detail")));
                }
                feed.Replace(block,builder.ToString());
                if(savedPath.Length>0)AddSavedReportCard(savedPath,"主机信息报告","已收集并保存到管理端");
                var findings=J.List(result,"findings");var evidence=J.List(result,"evidence");
                bool expanded=false;FeedSection detailBlock=null;
                string detailLabel="查看完整结果（发现 "+findings.Count.ToString(CultureInfo.InvariantCulture)+" 项 · 实测证据 "+evidence.Count.ToString(CultureInfo.InvariantCulture)+" 项）";
                detailBlock=feed.Add(Rtf.EvidenceToggle(detailLabel,false),delegate{
                    expanded=!expanded;var b=new StringBuilder(Rtf.EvidenceToggle(detailLabel,expanded));
                    if(expanded)
                    {
                        foreach(var finding in findings)
                        {
                            string level=J.Str(finding,"level"),detail=J.Str(finding,"detail");
                            if(savedPath.Length>0&&detail.StartsWith("保存位置：",StringComparison.Ordinal))detail="";
                            b.Append(Rtf.Finding(level,J.Str(finding,"title"),detail));
                        }
                        foreach(var item in evidence)b.Append(Rtf.EvidenceRow(J.Str(item,"item"),J.Str(item,"value")));
                    }
                    feed.Replace(detailBlock,b.ToString());
                });
                card["id"]=id;card["ran"]=true;checkLast[id]=card;
                feed.Add(Rtf.ActionParagraph("重新检测"),()=>Observe(RunCheck(id)));SetStatus("体检完成："+J.Str(result,"name"));
            }
            catch(Exception ex){feed.Replace(block,Rtf.Para(Rtf.Span("检测失败："+ex.Message,11,true),20,80,45,0));throw;}
            finally{activeWork--;checksRunning.Remove(id);RenderChecks();}
        }

        private static string FixStatus(Dictionary<string,object> f)
        {
            string status=J.Str(f,"status");string rollback=J.Str(f,"rollback_status");if(rollback=="done")return "已还原";if(rollback=="running")return "还原中";if(rollback=="failed")return "还原失败";
            switch(status){case "pending":return "待确认";case "running":return "执行中";case "done":return "已执行成功";case "failed":return "执行失败";case "skipped":return "已跳过";default:return status;}
        }
        internal static Color FixBadgeColor(Dictionary<string,object> f)
        {
            // 与 Tk / Web 端语义保持一致：待确认=琥珀、执行中/还原中=蓝、成功/已还原=绿、失败/还原失败=红、已跳过=灰
            string status=J.Str(f,"status"),rollback=J.Str(f,"rollback_status");
            if(rollback=="running")return Color.FromArgb(37,99,235);
            if(rollback=="failed")return Theme.Red;
            if(rollback=="done")return Theme.Green;
            switch(status){case "pending":return Theme.Amber;case "running":return Color.FromArgb(37,99,235);case "done":return Theme.Green;case "failed":return Theme.Red;case "skipped":return Theme.Muted;default:return Theme.Muted;}
        }
        private static bool IsOpenFix(Dictionary<string,object> f)
        {
            string status=J.Str(f,"status");return status=="pending"||status=="running"||J.Str(f,"rollback_status")=="running";
        }
        private string fixRevision="";
        private void ApplyFixes(Dictionary<string,object> result)
        {
            var next = J.List(result, "fixes");
            NotifyFixTransitions(next);
            fixes = next; lastFixJson = J.Dump(result); RenderFixes();
        }
        // v3.0.58 第 7 项：方案执行完成 / 失败、一键还原完成 / 失败时弹出系统托盘通知
        private void NotifyFixTransitions(List<Dictionary<string,object>> next)
        {
            if (fixes == null || fixes.Count == 0 || next == null) return;
            var before = new Dictionary<string,string>();
            foreach (var f in fixes) before[J.Str(f,"id")] = J.Str(f,"status") + "|" + J.Str(f,"rollback_status");
            foreach (var f in next)
            {
                string id = J.Str(f,"id"), prev;
                if (id.Length == 0 || !before.TryGetValue(id, out prev)) continue;
                if (prev == J.Str(f,"status") + "|" + J.Str(f,"rollback_status")) continue;
                string title = J.Str(f,"title","修改方案");
                string status = J.Str(f,"status"), rollback = J.Str(f,"rollback_status");
                if (status == "done") NotifyTray("修改方案已执行完成", "「" + title + "」执行完成");
                else if (status == "failed") NotifyTray("修改方案执行失败", "「" + title + "」执行失败，详情见操作记录");
                else if (rollback == "done") NotifyTray("一键还原已完成", "「" + title + "」已还原");
                else if (rollback == "failed") NotifyTray("一键还原失败", "「" + title + "」还原失败，详情见操作记录");
            }
        }
        private void NotifyTray(string title, string message)
        {
            try
            {
                if (tray == null || !tray.Visible) return;
                tray.ShowBalloonTip(4000, title, message, ToolTipIcon.Info);
            }
            catch { }
        }
        private async Task RefreshFixes(bool force)
        {
            if(closing)return;
            // v3.0.58：强制刷新（批准/还原/弹窗操作后）若遇到轮询在途，等待其结束后再拉取，避免被静默丢弃
            if(fixPolling&&force){for(int i=0;i<100&&fixPolling&&!closing;i++)await Task.Delay(20);}
            if(fixPolling||closing)return;fixPolling=true;
            try
            {
                // v3.0.58：携带上一次 revision 条件轮询，操作记录未变化时服务端只返回 unchanged 小响应
                string path=(!force&&fixRevision.Length>0)?("api/fixes?since="+Uri.EscapeDataString(fixRevision)):"api/fixes";
                var result=await backend.Get(path);
                string rev=J.Str(result,"revision");
                if(rev.Length>0)fixRevision=rev;
                if(!force&&J.Bool(result,"unchanged"))return;
                if(force||J.Dump(result)!=lastFixJson)ApplyFixes(result);
            }
            finally{fixPolling=false;}
        }
        private void RenderFixes()
        {
            var list=new List<Card>();
            IEnumerable<Dictionary<string,object>> visible;
            if (showOps)
            {
                string q = opsSearch == null ? "" : (opsSearch.Text ?? "").Trim();
                string st = opsStatusFilter == null || opsStatusFilter.SelectedIndex <= 0 ? "" : Convert.ToString(opsStatusFilter.SelectedItem);
                string[] tokens = q.Length == 0 ? new string[0] : Regex.Split(q, @"\s+");
                visible = fixes.Where(f => J.Str(f,"status")!="pending")
                    .Where(f => st.Length == 0 || FixStatus(f) == st)
                    .Where(f =>
                    {
                        if (tokens.Length == 0) return true;
                        string hay = String.Join(" ", new[]{"title","problem","solution","commands","device_name","device_id","id","rollback_instructions","rollback_commands"}.Select(k => J.Str(f,k)));
                        return tokens.All(t => hay.IndexOf(t, StringComparison.OrdinalIgnoreCase) >= 0);
                    })
                    .Reverse();
            }
            else visible = fixes.Where(f=>new[]{"pending","running"}.Contains(J.Str(f,"status"))||J.Str(f,"rollback_status")=="running");
            foreach(var f in visible)
            {
                string dur = FixDurationText(f);
                string subtitle = (J.Str(f,"device_name","本机")) + " · " + J.Str(f,"created_at") + (dur.Length > 0 ? " · 耗时 " + dur : "");
                list.Add(new Card(J.Str(f,"id"),J.Str(f,"title"),subtitle,J.Str(f,"problem"),FixStatus(f)){BadgeColor=FixBadgeColor(f)});
            }
            bool opsFiltered = !String.IsNullOrWhiteSpace(opsSearch == null ? "" : opsSearch.Text) || (opsStatusFilter != null && opsStatusFilter.SelectedIndex > 0);
            bool opsEmpty = showOps && list.Count == 0;
            if (opsFilterBar != null) { opsFilterBar.Visible = showOps; }
            if (listDetailPanel != null && listDetailPanel.RowStyles.Count >= 3)
            {
                listDetailPanel.RowStyles[0] = new RowStyle(SizeType.Absolute, showOps ? 32 : 0);
                if (opsEmpty)
                {
                    listDetailPanel.RowStyles[1] = new RowStyle(SizeType.Percent, 100);
                    listDetailPanel.RowStyles[2] = new RowStyle(SizeType.Absolute, 0);
                }
                else
                {
                    listDetailPanel.RowStyles[1] = new RowStyle(SizeType.Percent, 38);
                    listDetailPanel.RowStyles[2] = new RowStyle(SizeType.Percent, 62);
                }
                listDetailPanel.PerformLayout();
            }
            if (fixDetail != null) fixDetail.Visible = !opsEmpty;
            fixList.MultiSelect=showOps;fixList.EmptyText=showOps?(opsFiltered ? "没有符合条件的操作记录" : "暂无操作记录"):"暂无待确认的修改方案";fixList.SetCards(list);fixesButton.Text="修改确认与还原 "+fixes.Count(f=>J.Str(f,"status")=="pending");
            if(clearHistoryButton!=null)clearHistoryButton.Enabled=fixes.Any(f=>!IsOpenFix(f));
            pendingTab.SelectedStyle=!showOps;opsTab.SelectedStyle=showOps;pendingTab.Invalidate();opsTab.Invalidate();
            if (emptyFixView != null)
            {
                emptyFixView.ShowingOps = showOps;
                emptyFixView.Visible = !showOps && list.Count == 0;
                emptyFixView.Invalidate();
            }
            // 操作记录筛选无匹配时仍保留筛选栏、列表空态和底部操作按钮（只隐藏详情区），不再整块切到空态覆盖层
            if (fixContent != null) fixContent.Visible = showOps || list.Count > 0;
            if (emptyFixView != null && emptyFixView.Visible) emptyFixView.BringToFront();
            RenderFixDetail();
        }
        private Dictionary<string,object> SelectedFix { get { return fixes.Find(f=>J.Str(f,"id")==fixList.SelectedId); } }
        private static string FixDurationText(Dictionary<string,object> f)
        {
            if (f == null) return "";
            string a = J.Str(f, "approved_at"), b = J.Str(f, "finished_at");
            if (a.Length == 0 || b.Length == 0) return "";
            DateTime da, db;
            if (!DateTime.TryParse(a, out da) || !DateTime.TryParse(b, out db) || db < da) return "";
            double ms = (db - da).TotalMilliseconds;
            return ms >= 1000 ? (ms / 1000.0).ToString("0.0", CultureInfo.InvariantCulture) + " 秒" : ((int)ms) + " ms";
        }
        private static List<string> LintMessages(Dictionary<string,object> f)
        {
            var messages = new List<string>();
            var lint = J.Get(f, "lint_violations") as System.Collections.IEnumerable;
            if (lint != null) foreach (object value in lint) { string message = Convert.ToString(value); if (!String.IsNullOrEmpty(message)) messages.Add(message); }
            return messages;
        }
        private static string FixText(Dictionary<string,object> f)
        {
            if(f==null)return "当 AI 判断需要改动系统时，会在这里生成方案，由你决定批准或跳过。";
            var text=new StringBuilder();text.AppendLine(J.Str(f,"title")).AppendLine(FixStatus(f)+" · 执行设备："+J.Str(f,"device_name","本机"));
            string dur = FixDurationText(f); if (dur.Length > 0) text.AppendLine("耗时：" + dur);
            foreach(var pair in new[]{new[]{"problem","故障说明"},new[]{"solution","修复思路"},new[]{"commands","修改指令"},new[]{"rollback_commands","可自动还原命令"},new[]{"rollback_instructions","还原说明"},new[]{"stdout","执行输出"},new[]{"stderr","执行错误"},new[]{"rollback_stdout","还原输出"},new[]{"rollback_stderr","还原错误"}}){string value=J.Str(f,pair[0]);if(value.Length>0)text.AppendLine().AppendLine(pair[1]+"：").AppendLine(value);}
            string backupPath = J.Str(f, "backup_path");
            if (backupPath.Length > 0) text.AppendLine().AppendLine("执行前快照：").AppendLine(backupPath).AppendLine("（方案、机器信息与设备状态清单，不含注册表/文件本体）");
            if(J.Get(f,"exit_code")!=null)text.AppendLine("退出码："+J.Str(f,"exit_code")+(J.Bool(f,"elevated")?"（已提权）":"（标准用户）"));if(J.Get(f,"rollback_exit_code")!=null)text.AppendLine("还原退出码："+J.Str(f,"rollback_exit_code"));
            var risks=LintMessages(f);if(risks.Count>0)text.AppendLine("高风险操作提醒（继续批准需二次确认）："+String.Join("；",risks.ToArray()));
            return text.ToString();
        }
        private void RenderFixDetail()
        {
            // v3.0.58：方案详情文字与底色跟随当前主题 token（修复黑夜主题下黑字黑底不可读）
            fixDetail.BackColor = Theme.Surface1; fixDetail.ForeColor = Theme.TextPrimary;
            var f=SelectedFix;fixDetail.Text=FixText(f);string statusText=J.Str(f,"status"), rollback=J.Str(f,"rollback_status");
            approveButton.Enabled=f!=null&&statusText=="pending";skipButton.Enabled=f!=null&&statusText=="pending";rollbackButton.Enabled=f!=null&&(statusText=="done"||statusText=="failed")&&rollback!="done"&&rollback!="running"&&!String.IsNullOrWhiteSpace(J.Str(f,"rollback_commands"));detailsButton.Enabled=f!=null;
        }
        private static string FixFilePart(string value)
        {
            string part = Regex.Replace(value ?? "", @"[\\/:*?""<>|\r\n\t]+", "_").Trim(' ', '.', '_');
            if (part.Length > 36) part = part.Substring(0, 36).TrimEnd(' ', '.', '_');
            return part.Length == 0 ? "修改方案" : part;
        }
        private static string FixExportFileName(Dictionary<string,object> f)
        {
            return "修改方案_" + FixFilePart(J.Str(f, "title", "修改方案")) + "_" + DateTime.Now.ToString("yyyyMMdd_HHmm") + ".md";
        }
        private static void AppendFixSection(StringBuilder sb, string title, string value, string language = null)
        {
            if (String.IsNullOrWhiteSpace(value)) return;
            sb.AppendLine().Append("## ").AppendLine(title).AppendLine();
            if (language != null)
                sb.Append("```").AppendLine(language).AppendLine(value.TrimEnd()).AppendLine("```");
            else
                sb.AppendLine(value.Trim());
        }
        private static string FixExportMarkdown(Dictionary<string,object> f)
        {
            if (f == null) return "";
            var sb = new StringBuilder();
            sb.Append("# 修改方案：").AppendLine(J.Str(f, "title", "未命名方案")).AppendLine();
            sb.Append("- 状态：").AppendLine(FixStatus(f));
            sb.Append("- 执行设备：").AppendLine(J.Str(f, "device_name", "本机"));
            foreach (var pair in new[] { new[] { "created_at", "创建时间" }, new[] { "approved_at", "批准时间" }, new[] { "finished_at", "完成时间" }, new[] { "rollback_finished_at", "还原时间" } })
            {
                string stamp = J.Str(f, pair[0]);
                if (!String.IsNullOrWhiteSpace(stamp)) sb.Append("- ").Append(pair[1]).Append("：").AppendLine(stamp);
            }
            string duration = FixDurationText(f);
            if (duration.Length > 0) sb.Append("- 耗时：").AppendLine(duration);
            if (J.Get(f, "exit_code") != null) sb.Append("- 执行退出码：").AppendLine(J.Str(f, "exit_code") + (J.Bool(f, "elevated") ? "（已提权）" : "（标准用户）"));
            if (J.Get(f, "rollback_exit_code") != null) sb.Append("- 还原退出码：").AppendLine(J.Str(f, "rollback_exit_code"));
            AppendFixSection(sb, "故障说明", J.Str(f, "problem"));
            AppendFixSection(sb, "修复思路", J.Str(f, "solution"));
            AppendFixSection(sb, "修改指令", J.Str(f, "commands"), "powershell");
            AppendFixSection(sb, "可自动还原命令", J.Str(f, "rollback_commands"), "powershell");
            AppendFixSection(sb, "还原说明", J.Str(f, "rollback_instructions"));
            string backup = J.Str(f, "backup_path");
            if (!String.IsNullOrWhiteSpace(backup))
            {
                sb.AppendLine().AppendLine("## 执行前快照").AppendLine();
                sb.Append("`").Append(backup.Trim()).AppendLine("`").AppendLine();
                sb.AppendLine("快照仅包含方案、机器信息与设备状态清单，不包含注册表或文件本体；还原依赖方案的还原命令。");
            }
            var risks = LintMessages(f);
            if (risks.Count > 0) AppendFixSection(sb, "高风险操作提醒（继续批准需二次确认）", String.Join("\r\n", risks.Select(m => "- " + m).ToArray()));
            AppendFixSection(sb, "执行输出", J.Str(f, "stdout"), "text");
            AppendFixSection(sb, "执行错误", J.Str(f, "stderr"), "text");
            AppendFixSection(sb, "还原输出", J.Str(f, "rollback_stdout"), "text");
            AppendFixSection(sb, "还原错误", J.Str(f, "rollback_stderr"), "text");
            return sb.ToString().Replace("\r\n", "\n").Replace("\n", "\r\n");
        }
        private void ExportFixDetail(Dictionary<string,object> f, string destination)
        {
            File.WriteAllText(destination, FixExportMarkdown(f), new UTF8Encoding(true));
        }
        private void SaveFixDetail(Dictionary<string,object> f)
        {
            using (var dialog = new SaveFileDialog
            {
                FileName = FixExportFileName(f), Filter = "Markdown 文件 (*.md)|*.md|文本文件 (*.txt)|*.txt",
                AddExtension = true, DefaultExt = "md", OverwritePrompt = true
            })
            {
                if (dialog.ShowDialog(this) != DialogResult.OK) return;
                ExportFixDetail(f, dialog.FileName);
                SetStatus("完整方案已导出：" + dialog.FileName);
            }
        }
        private void ShowFixDetail()
        {
            var f=SelectedFix;if(f==null)return;
            using(var dlg=SurfaceDialog("修改方案 · "+J.Str(f,"title"),820,582))
            {
                var layout=Stack(24,-100,44);
                var hero=DialogHero("案","修改方案","查看完整方案内容，可导出为 Markdown 文件；批准、跳过与还原请在右侧操作");
                Place(layout,0,hero);
                var txt=new RichTextBox{Dock=DockStyle.Fill,ReadOnly=true,Text=FixText(f),Font=Theme.Normal,BorderStyle=BorderStyle.None,BackColor=Theme.Surface1,ForeColor=Theme.TextPrimary,ScrollBars=RichTextBoxScrollBars.Vertical};
                var card=DialogCard(txt);card.Margin=new Padding(0,0,0,6);Place(layout,1,card);
                var export=Btn("导出方案",null,true);
                export.Click+=delegate{try{SaveFixDetail(f);}catch(Exception ex){ShowNotice(dlg,"导出失败",ex.Message);}};
                var close=Btn("关闭",(s,e)=>dlg.Close());
                Place(layout,2,DialogActions(close,export));
                dlg.CancelButton=close;dlg.Controls.Add(layout);dlg.ShowDialog(this);
            }
        }
        private void ShowProposal(string id){rightClosed=false;automaticallyCollapsed=false;LayoutColumns();showOps=false;RenderFixes();fixList.SelectId(id);RenderFixDetail();}
        private void CopySelectedFixDetail()
        {
            var f = SelectedFix; if (f == null) return;
            try { Clipboard.SetText(FixText(f)); SetStatus("已复制操作记录详情"); }
            catch (Exception ex) { SetStatus("复制失败：" + ex.Message, true); }
        }
        private void CopySelectedFixCommand()
        {
            var f = SelectedFix; if (f == null) return;
            string cmds = J.Str(f, "commands");
            if (cmds.Length == 0) { SetStatus("该记录没有修改指令", true); return; }
            try { Clipboard.SetText(cmds); SetStatus("已复制修改指令"); }
            catch (Exception ex) { SetStatus("复制失败：" + ex.Message, true); }
        }
        private void OpenSelectedFixSnapshot()
        {
            var f = SelectedFix; if (f == null) return;
            string id = J.Str(f, "id");
            if (id.Length > 0) Observe(OpenFixSnapshot(id));
        }
        private async Task OpenFixSnapshot(string id)
        {
            try { var r = await backend.Post("api/fixes/" + EscKey(id) + "/open-backup", J.Make()); SetStatus("已打开快照文件夹：" + J.Str(r, "path")); }
            catch (Exception ex) { SetStatus("打开快照文件夹失败：" + ex.Message, true); }
        }
        private async Task ClearFixHistory()
        {
            int count=fixes.Count(f=>!IsOpenFix(f));
            if(count<=0){SetStatus("暂无操作记录");return;}
            if(ShowNotice(this,"清空操作记录","确定清空 "+count+" 条已结束的操作记录吗？\r\n待确认、执行中和还原中的方案及已保存的执行前快照会保留。","清空记录",true,true)!=DialogResult.Yes)return;
            activeWork++;
            try
            {
                var result=await backend.Delete("api/fixes/history");int removed=J.Int(result,"removed",count);
                fixList.ClearMultiSelection();showOps=true;await RefreshFixes(true);SetStatus("已清空 "+removed+" 条操作记录");
            }
            finally{activeWork--;}
        }
        private async Task DeleteSelectedHistory()
        {
            var chosen=fixList.SelectedCards;var ids=chosen.Select(c=>c.Id).Distinct().ToList();
            if(ids.Count==0){SetStatus("请先选择要删除的操作记录",true);return;}
            string action=ids.Count>1?"确定删除选中的 "+ids.Count+" 条操作记录吗？":"确定删除选中的操作记录吗？";
            if(ShowNotice(this,"删除操作记录",action+"\r\n待确认、执行中和还原中的记录及已保存的执行前快照会保留。","删除记录",true,true)!=DialogResult.Yes)return;
            activeWork++;
            try
            {
                var result=await backend.Post("api/fixes/history/delete",J.Make("ids",ids));
                int removed=J.Int(result,"removed",0),skipped=J.Int(result,"skipped",0);
                fixList.ClearMultiSelection();showOps=true;await RefreshFixes(true);
                if(skipped>0)SetStatus("已删除 "+removed+" 条操作记录，"+skipped+" 条执行中记录已保留");
                else if(removed>0)SetStatus("已删除 "+removed+" 条操作记录");
                else SetStatus("选中的记录正在执行或已不存在，未删除");
            }
            finally{activeWork--;}
        }
        private async Task FixAction(string action,bool confirmation)
        {
            var f=SelectedFix;if(f==null)return;string id=J.Str(f,"id");bool forceApprove=false;
            if(confirmation&&(action=="approve"||action=="rollback")){
                string prompt=action=="approve"?"批准并执行修改？批准前将保存执行前快照（方案、机器信息与设备状态清单，不含注册表/文件本体）。":"确认执行还原？";
                string title="修改确认", actionText=action=="approve"?"批准并执行":"确认还原";bool danger=action=="rollback";
                if(action=="approve"){
                    var risks=LintMessages(f);
                    if(risks.Count>0){
                        forceApprove=true;danger=true;title="高风险操作确认";actionText="仍要批准";
                        prompt="检测到高风险操作，继续批准需要二次确认：\r\n\r\n· "+String.Join("\r\n· ",risks.ToArray())+"\r\n\r\n批准前仍会保存执行前快照（方案、机器信息与设备状态清单，不含注册表/文件本体）。";
                    }
                }
                if(ShowNotice(this,title,prompt+"\r\n执行设备："+J.Str(f,"device_name","本机")+"\r\n方案："+J.Str(f,"title"),actionText,true,danger)!=DialogResult.Yes)return;
            }
            activeWork++;approveButton.Enabled=skipButton.Enabled=rollbackButton.Enabled=false;
            try{await backend.Post("api/fixes/"+EscKey(id)+"/"+action,J.Make("force",action=="approve"&&forceApprove));showOps=action!="skip"?true:showOps;while(fixPolling&&!closing)await Task.Delay(30);await RefreshFixes(true);fixList.SelectId(id);SetStatus("操作已提交/完成，请查看操作记录");}
            finally{activeWork--;RenderFixDetail();}
        }

        private void CmdHistoryStep(int delta)
        {
            if (cmdHistory.Count == 0) return;
            int pos = Math.Max(0, Math.Min(cmdHistory.Count, cmdHistoryIndex + delta));
            cmdHistoryIndex = pos;
            cmdInput.Text = pos < cmdHistory.Count ? cmdHistory[pos] : "";
            try { cmdInput.SelectionStart = cmdInput.Text.Length; } catch { }
        }

        private string CmdOutputRaw()
        {
            string text = (cmdOutput.Text ?? "").Trim();
            return text == "（输出将显示在这里）" ? "" : text;
        }

        private void CmdCopyOutput()
        {
            string text = CmdOutputRaw();
            if (text.Length == 0) { SetStatus("暂无可复制的命令输出", true); return; }
            try { Clipboard.SetText(text); SetStatus("已复制命令输出"); }
            catch (Exception ex) { SetStatus("复制命令输出失败：" + ex.Message, true); }
        }

        private void CmdSaveOutput()
        {
            string text = CmdOutputRaw();
            if (text.Length == 0) { SetStatus("暂无可保存的命令输出", true); return; }
            using (var dialog = new SaveFileDialog
            {
                FileName = "命令输出_" + DateTime.Now.ToString("yyyyMMdd_HHmmss") + ".txt",
                Filter = "文本文件 (*.txt)|*.txt|所有文件 (*.*)|*.*", AddExtension = true, DefaultExt = "txt", OverwritePrompt = true
            })
            {
                if (dialog.ShowDialog(this) != DialogResult.OK) return;
                try { File.WriteAllText(dialog.FileName, text, new UTF8Encoding(false)); SetStatus("已保存命令输出：" + dialog.FileName); }
                catch (Exception ex) { SetStatus("保存命令输出失败：" + ex.Message, true); }
            }
        }

        private void CmdClearOutput()
        {
            if (commandBusy) { SetStatus("命令正在执行中，请先停止或等待完成后再清空输出", true); return; }
            cmdOutput.Text = "（输出将显示在这里）";
        }

        private async Task StopCommand()
        {
            if (!commandBusy) return;
            string rid = commandRequestId;
            commandButton.Enabled = false; commandButton.Text = "正在停止…";
            try
            {
                await backend.Post("api/command/stop", J.Make("request_id", rid));
                SetStatus("正在取消命令执行（本机会终止 PowerShell 进程树；远程需等待对方返回）…");
            }
            catch (Exception ex)
            {
                SetStatus("取消失败：" + ex.Message, true);
                if (commandBusy) { commandButton.Enabled = true; commandButton.Text = "停止"; }
            }
        }

        private static string JoinTextList(object raw, string sep)
        {
            var list = new List<string>();
            var seq = raw as System.Collections.IEnumerable;
            if (seq != null) foreach (object item in seq) { if (item != null) list.Add(Convert.ToString(item)); }
            return String.Join(sep, list.ToArray());
        }

        private async Task RunCommand()
        {
            if(!ready||commandBusy||!RequireOnline()||String.IsNullOrWhiteSpace(cmdInput.Text))return;
            string cmd=cmdInput.Text.Trim(); string device=TargetId; var dev=ActiveDevice;
            string tag = dev == null ? "" : "[" + J.Str(dev,"name") + "] ";
            bool elev = dev == null && elevate.Checked;
            string targetName = dev == null ? ("本机「" + J.Str(status,"hostname") + "」")
                : ("远程电脑「" + J.Str(dev,"name") + "」（" + J.Str(dev,"host") + ":" + J.Str(dev,"port") + "）");
            string priv = dev == null ? (elev ? "管理员（执行时弹出 UAC 确认）" : "标准用户")
                : (J.Bool(dev,"elevated") ? "管理员（远程设备当前权限）" : "标准用户（远程设备当前权限）");
            string targetDesc = "执行目标：" + targetName + " · 权限：" + priv;
            string preview = cmd.Length > 300 ? cmd.Substring(0, 300) + "…" : cmd;
            if (dev != null)
            {
                string confirmKey = J.Str(dev, "id");
                if (confirmKey.Length == 0) confirmKey = J.Str(dev, "host") + ":" + J.Str(dev, "port");
                if (!cmdConfirmSuppressed.Contains(confirmKey))
                {
                    bool dontAsk;
                    if (ShowNotice(this, "远程命令确认", "即将在远程电脑上执行命令，请确认目标设备与权限：\n\n" + targetDesc + "\n命令：" + preview + "\n\n确定执行吗？", "执行", true, true, "本次连接不再提示", out dontAsk) != DialogResult.Yes)
                    {
                        cmdOutput.Text = "PS> " + tag + cmd + "\r\n\r\n已取消执行";
                        return;
                    }
                    if (dontAsk) cmdConfirmSuppressed.Add(confirmKey);
                }
            }
            cmdHistory.Remove(cmd); cmdHistory.Add(cmd);
            if (cmdHistory.Count > 50) cmdHistory.RemoveRange(0, cmdHistory.Count - 50);
            cmdHistoryIndex = cmdHistory.Count;
            SavePreference(J.Make("cmd_history", cmdHistory.ToArray()));
            commandBusy=true;activeWork++;commandButton.Text="停止";commandButton.Enabled=true;
            commandRequestId="cmd-"+Guid.NewGuid().ToString("N");
            string header = "PS> " + tag + cmd + "\r\n" + targetDesc;
            cmdOutput.Text=header+"\r\n\r\n正在执行…";
            DateTime started = DateTime.UtcNow;
            try
            {
                Dictionary<string, object> result = null;
                bool needForce = false;
                try
                {
                    result = await backend.Post("api/command", J.Make("command", cmd, "elevate", elev, "device_id", device, "request_id", commandRequestId, "force", false));
                }
                catch (Exception ex)
                {
                    var be = ex as BackendError;
                    if (be != null && be.Payload != null && J.Bool(be.Payload, "requires_confirm"))
                    {
                        string risks = JoinTextList(J.Get(be.Payload, "risk"), "；");
                        string riskLines = JoinTextList(J.Get(be.Payload, "risk"), "\n· ");
                        string msg = "检测到高风险命令，需确认后才会执行：\n\n· " + riskLines
                            + "\n\n" + targetDesc + "\n命令：" + preview + "\n\n确定强制继续执行吗？";
                        if (ShowNotice(this, "高风险命令确认", msg, "强制执行", true, true) != DialogResult.Yes)
                        {
                            cmdOutput.Text = "PS> " + tag + cmd + "\r\n\r\n已取消执行（高风险命令未确认）";
                            return;
                        }
                        header = "PS> " + tag + cmd + "\r\n" + targetDesc + "\r\n风险提示：" + risks;
                        cmdOutput.Text = header + "\r\n\r\n正在执行…";
                        needForce = true;
                    }
                    else throw;
                }
                if (needForce)
                    result = await backend.Post("api/command", J.Make("command", cmd, "elevate", elev, "device_id", device, "request_id", commandRequestId, "force", true));
                long ms = (long)(DateTime.UtcNow - started).TotalMilliseconds;
                string body = J.Str(result, "stdout").TrimEnd();
                string err = J.Str(result, "stderr").TrimEnd();
                if (err.Length > 0) body += (body.Length > 0 ? "\r\n\r\n[stderr]\r\n" : "[stderr]\r\n") + err;
                if (J.Bool(result, "cancelled"))
                {
                    cmdOutput.Text = header + "\r\n状态：已取消 · 耗时 " + ms + "ms\r\n──────────────────────────────\r\n" + (body.Length > 0 ? body : "（已取消，无输出）");
                    SetStatus("命令已取消");
                }
                else
                {
                    if (body.Length == 0) body = "（无输出）";
                    string flags = ""; if (J.Bool(result, "elevated")) flags += " · 管理员权限"; if (J.Bool(result, "timed_out")) flags += " · 已超时";
                    cmdOutput.Text = header + "\r\n退出码：" + J.Str(result, "exit_code") + flags + " · 耗时 " + ms + "ms\r\n──────────────────────────────\r\n" + body;
                    SetStatus("命令执行完成");
                }
                if (dev != null) Observe(RefreshDevices(true));
            }
            catch(Exception ex){cmdOutput.Text=header+"\r\n\r\n执行失败："+ex.Message;SetStatus("命令执行失败：" + ex.Message, true);}
            finally{commandBusy=false;activeWork--;commandButton.Enabled=true;commandButton.Text="执行";commandRequestId="";}
        }

        private async Task SaveModel(Dictionary<string,object> value)
        {
            var result=await backend.Put("api/config",value);config=J.Map(result,"config");status=await backend.Get("api/status");ApplyConfig();SetStatus("模型配置已保存");
        }
        private Task<Dictionary<string,object>> TestModel(Dictionary<string,object> value){return backend.Post("api/config/test",value);}

        private void SaveClient(IWin32Window owner=null){using(var dialog=new SaveFileDialog{FileName="Windows AI助手-客户端.exe",Filter="Windows 应用程序 (*.exe)|*.exe"})if(dialog.ShowDialog(owner??(IWin32Window)this)==DialogResult.OK){CopyClient(dialog.FileName);SetStatus("客户端已保存，可直接发送给需要协助的人。");}}
        private void CopyClient(string destination){string source=Path.Combine(appDir,"Windows AI助手-客户端.exe");if(!String.Equals(Path.GetFullPath(source),Path.GetFullPath(destination),StringComparison.OrdinalIgnoreCase))File.Copy(source,destination,true);}
        private async Task SaveScript(){using(var dialog=new SaveFileDialog{FileName="Windows AI助手-协助脚本.zip",Filter="ZIP 文件 (*.zip)|*.zip"})if(dialog.ShowDialog(this)==DialogResult.OK){await backend.Download("api/remote/script",dialog.FileName);SetStatus("协助脚本包已保存");}}
        private static void RevealInExplorer(string path)
        {
            try { if (!String.IsNullOrWhiteSpace(path) && File.Exists(path)) Process.Start("explorer.exe", "/select,\"" + path + "\""); } catch { }
        }
        private Task ExportReport(string scope, string destination, string since = "", string format = "md")
        {
            string url = "api/report?scope=" + scope;
            if (scope == "current" || scope == "session") url += "&device_id=" + EscKey(TargetId);
            if (!String.IsNullOrWhiteSpace(since)) url += "&since=" + EscKey(since);
            if (!String.IsNullOrWhiteSpace(format)) url += "&format=" + EscKey(format);
            return backend.Download(url, destination);
        }
        private static string ReportFormatExt(string format)
        {
            return format == "html" ? ".html" : (format == "pdf" ? ".pdf" : ".md");
        }
        private static string ReportFormatLabel(string format)
        {
            return format == "html" ? "HTML 网页" : (format == "pdf" ? "PDF 文档" : "Markdown");
        }
        private static string ReportFormatFromIndex(int index)
        {
            return index == 1 ? "html" : (index == 2 ? "pdf" : "md");
        }
        private static string SafeReportPart(string value, string fallback)
        {
            string raw = (value ?? "").Trim();
            var sb = new StringBuilder();
            bool lastUnderscore = false;
            foreach (char ch in raw)
            {
                bool bad = ch == '\\' || ch == '/' || ch == ':' || ch == '*' || ch == '?' || ch == '"' || ch == '<' || ch == '>' || ch == '|' || Char.IsWhiteSpace(ch);
                char c = bad ? '_' : ch;
                if (c == '_') { if (lastUnderscore) continue; lastUnderscore = true; }
                else lastUnderscore = false;
                sb.Append(c);
            }
            string s = sb.ToString().Trim(' ', '.', '_');
            if (s.Length > 60) s = s.Substring(0, 60).Trim(' ', '.', '_');
            return s.Length > 0 ? s : fallback;
        }

        private string SessionReportFileName()
        {
            var dev = ActiveDevice;
            string hostName, ip;
            if (dev == null)
            {
                hostName = J.Str(status, "hostname", "本机");
                ip = J.Str(status, "local_ip", "127.0.0.1");
            }
            else
            {
                Dictionary<string, object> info = J.Map(dev, "info");
                hostName = J.Str(info, "hostname", J.Str(dev, "hostname", J.Str(dev, "name", "远程主机")));
                ip = J.Str(dev, "host", "");
            }
            return "AI诊断_" + SafeReportPart(hostName, "本机") + "_" + SafeReportPart(ip, "IP") + "_" +
                DateTime.Now.ToString("yyyyMMddHHmmss", CultureInfo.InvariantCulture) + ".md";
        }

        private async Task SaveReport(string scope, string since = "", string format = "")
        {
            // v3.0.55：仅「当前会话」使用 AI诊断_主机名_IP地址_年月日时分秒.md；当前设备 / 全部设备保持原名
            // v3.0.58 增补：支持导出 HTML / PDF（均含诊断摘要首页），未指定格式时使用导出报告弹窗里选择的格式
            if (String.IsNullOrEmpty(format)) format = String.IsNullOrEmpty(reportFormatChoice) ? "md" : reportFormatChoice;
            string ext = ReportFormatExt(format);
            string fileName;
            if (scope == "session") fileName = SessionReportFileName();
            else
            {
                string tag = scope == "current" ? "当前设备_" : "全部设备_";
                fileName = "排障报告_" + tag + DateTime.Now.ToString("yyyyMMdd_HHmm") + ".md";
            }
            if (ext != ".md" && fileName.EndsWith(".md", StringComparison.OrdinalIgnoreCase)) fileName = fileName.Substring(0, fileName.Length - 3) + ext;
            using (var dialog = new SaveFileDialog {
                FileName = fileName, AddExtension = true, DefaultExt = ext.TrimStart('.'), OverwritePrompt = true,
                Filter = "Markdown 文件 (*.md)|*.md|HTML 网页（含诊断摘要首页） (*.html)|*.html|PDF 文档（含诊断摘要首页） (*.pdf)|*.pdf",
                FilterIndex = format == "html" ? 2 : (format == "pdf" ? 3 : 1)
            })
            {
                if (dialog.ShowDialog(this) != DialogResult.OK) return;
                string picked = format;
                string chosenExt = Path.GetExtension(dialog.FileName).ToLowerInvariant();
                if (chosenExt == ".html" || chosenExt == ".htm") picked = "html";
                else if (chosenExt == ".pdf") picked = "pdf";
                else if (chosenExt == ".md") picked = "md";
                await ExportReport(scope, dialog.FileName, since, picked);
                SetStatus("排障报告已导出（" + ReportFormatLabel(picked) + "）：" + dialog.FileName);
                RevealInExplorer(dialog.FileName);
            }
        }
    }
}
