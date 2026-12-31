using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace WindowsAIAssistant.Native
{
    internal sealed class Attachment
    {
        internal string Name, Path, Mime;
        internal Dictionary<string,object> Document;
        internal bool IsImage { get { return Document==null; } }
    }

    internal sealed class AttachmentCard : Control
    {
        private static readonly Color CardBg = Color.FromArgb(246, 248, 247);
        private readonly Attachment attachment;
        private readonly string displayName, kindLabel, extLabel;
        private readonly Bitmap thumbnail;
        private readonly Font extFont;
        private readonly Color extColor;
        private readonly Action remove;
        private bool hover, removeHover, down;
        private float S = 1f;

        internal AttachmentCard(Attachment attachment, Action remove)
        {
            this.attachment = attachment; this.remove = remove;
            displayName = String.IsNullOrEmpty(attachment.Name) ? "附件" : attachment.Name;
            string ext = Path.GetExtension(displayName) ?? "";
            extLabel = ExtLabel(ext); kindLabel = KindLabel(ext); extColor = ExtColor(ext);
            SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw, true);
            BackColor = Color.White; AccessibleName = "移除附件 " + displayName;
            float s = 1f; try { using (var g = Graphics.FromHwnd(IntPtr.Zero)) s = Math.Max(1f, g.DpiX / 96f); } catch { }
            S = s;
            if (attachment.IsImage)
            {
                Size = new Size((int)Math.Ceiling(62 * s), (int)Math.Ceiling(58 * s));
                try { thumbnail = ImageFiles.Fit(attachment.Path, (int)Math.Ceiling(52 * s), (int)Math.Ceiling(48 * s)); } catch { thumbnail = null; }
            }
            else
            {
                int nameWidth = 0;
                try { nameWidth = TextRenderer.MeasureText(displayName, Theme.Bold, new Size(int.MaxValue, int.MaxValue), TextFormatFlags.NoPadding | TextFormatFlags.SingleLine | TextFormatFlags.NoPrefix).Width; } catch { }
                int width = (int)Math.Ceiling(Math.Max(142 * s, Math.Min(232 * s, 52 * s + nameWidth + 26 * s)));
                Size = new Size(width, (int)Math.Ceiling(58 * s));
                extFont = new Font(Theme.Normal.FontFamily, extLabel.Length >= 4 ? 6.8F : 8F, FontStyle.Bold);
            }
        }

        internal void InvokeRemove() { if (remove != null) remove(); }

        private RectangleF RemoveRect()
        {
            float s = S;
            return new RectangleF(Width - 19 * s, 4 * s, 15 * s, 15 * s);
        }
        private bool OverRemove(Point p)
        {
            return RemoveRect().Contains(p) || (ClientRectangle.Contains(p) && p.X >= Width - 24 * S && p.Y <= 24 * S);
        }
        protected override void OnMouseMove(MouseEventArgs e)
        {
            base.OnMouseMove(e);
            bool overCard = ClientRectangle.Contains(e.Location), overRemove = OverRemove(e.Location);
            if (hover != overCard || removeHover != overRemove) { hover = overCard; removeHover = overRemove; Cursor = overRemove ? Cursors.Hand : Cursors.Default; Invalidate(); }
        }
        protected override void OnMouseLeave(EventArgs e) { base.OnMouseLeave(e); hover = false; removeHover = false; down = false; Cursor = Cursors.Default; Invalidate(); }
        protected override void OnMouseDown(MouseEventArgs e) { base.OnMouseDown(e); if (e.Button == MouseButtons.Left && removeHover) { down = true; Invalidate(); } }
        protected override void OnMouseUp(MouseEventArgs e)
        {
            base.OnMouseUp(e);
            if (e.Button != MouseButtons.Left) return;
            bool hit = down && OverRemove(e.Location);
            down = false;
            if (hit) { if (remove != null) remove(); return; }
            Invalidate();
        }
        protected override void OnPaint(PaintEventArgs e)
        {
            Graphics g = e.Graphics; g.SmoothingMode = SmoothingMode.AntiAlias; g.Clear(Parent == null ? Color.White : Parent.BackColor);
            float s = Math.Max(1f, e.Graphics.DpiX / 96f);
            if (Width < 20 * s || Height < 20 * s) return;
            Color fill = down ? Theme.Selected : hover ? Color.FromArgb(240, 247, 243) : CardBg;
            Color border = (hover || down) ? Color.FromArgb(176, 210, 190) : Theme.Border;
            Shapes.Card(g, new RectangleF(0.5f, 0.5f, Width - 1f, Height - 1f), 10 * s, fill, border);
            if (attachment.IsImage)
            {
                var inner = new RectangleF(5 * s, 5 * s, Width - 10 * s, Height - 10 * s);
                if (thumbnail != null)
                {
                    using (var path = Shapes.Round(inner, 7 * s))
                    {
                        var state = g.Save();
                        g.SetClip(path);
                        using (var bg = new SolidBrush(Color.White)) g.FillPath(bg, path);
                        float scale = Math.Min(inner.Width / thumbnail.Width, inner.Height / thumbnail.Height);
                        float dw = thumbnail.Width * scale, dh = thumbnail.Height * scale;
                        g.DrawImage(thumbnail, new RectangleF(inner.X + (inner.Width - dw) / 2, inner.Y + (inner.Height - dh) / 2, dw, dh));
                        g.Restore(state);
                        using (var pen = new Pen(Theme.Border, 1f)) g.DrawPath(pen, path);
                    }
                }
                else
                {
                    Shapes.Card(g, inner, 7 * s, Theme.White, Theme.Border);
                    using (var f = new Font(Theme.Normal.FontFamily, 7.5F, FontStyle.Bold))
                        TextRenderer.DrawText(g, extLabel, f, Rectangle.Round(inner), Theme.Muted, TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter | TextFormatFlags.NoPrefix);
                }
            }
            else
            {
                var tile = new RectangleF(8 * s, (Height - 34 * s) / 2f, 34 * s, 34 * s);
                Shapes.Card(g, tile, 8 * s, Theme.White, Theme.Border);
                if (extFont != null)
                    TextRenderer.DrawText(g, extLabel, extFont, Rectangle.Round(tile), extColor, TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter | TextFormatFlags.NoPrefix | TextFormatFlags.SingleLine);
                int textX = (int)Math.Round(50 * s), textW = Math.Max(1, Width - textX - (int)Math.Ceiling(24 * s));
                TextRenderer.DrawText(g, displayName, Theme.Bold, new Rectangle(textX, (int)Math.Round(8 * s), textW, (int)Math.Round(21 * s)), Theme.Ink,
                    TextFormatFlags.Left | TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis | TextFormatFlags.NoPrefix | TextFormatFlags.SingleLine);
                TextRenderer.DrawText(g, kindLabel, Theme.Small, new Rectangle(textX, (int)Math.Round(30 * s), textW, (int)Math.Round(17 * s)), Theme.Muted,
                    TextFormatFlags.Left | TextFormatFlags.VerticalCenter | TextFormatFlags.NoPrefix | TextFormatFlags.SingleLine);
            }
            var close = RemoveRect();
            Color closeFill = removeHover ? Color.FromArgb(252, 235, 235) : Theme.White;
            Color closeBorder = removeHover ? Theme.Red : Theme.Border;
            Shapes.Card(g, close, close.Width / 2f, closeFill, closeBorder);
            using (var pen = new Pen(removeHover ? Theme.Red : Theme.Muted, 1.35f * s))
            {
                pen.StartCap = pen.EndCap = LineCap.Round;
                float pad = 4.5f * s, cx = close.X, cy = close.Y, cw = close.Width;
                g.DrawLine(pen, cx + pad, cy + pad, cx + cw - pad, cy + cw - pad);
                g.DrawLine(pen, cx + cw - pad, cy + pad, cx + pad, cy + cw - pad);
            }
        }
        protected override void Dispose(bool disposing)
        {
            if (disposing) { if (thumbnail != null) thumbnail.Dispose(); if (extFont != null) extFont.Dispose(); }
            base.Dispose(disposing);
        }
        private static string ExtLabel(string ext)
        {
            string t = (ext ?? "").TrimStart('.').ToUpperInvariant();
            if (t.Length == 0) return "FILE";
            if (t == "MARKDOWN") return "MD";
            return t.Length > 4 ? t.Substring(0, 4) : t;
        }
        private static string KindLabel(string ext)
        {
            switch ((ext ?? "").ToLowerInvariant())
            {
                case ".md": case ".markdown": return "Markdown";
                case ".pdf": return "PDF 文档";
                case ".docx": return "Word 文档";
                case ".xlsx": return "Excel 表格";
                case ".pptx": return "PPT 演示";
                case ".txt": case ".log": return "文本文件";
                case ".csv": case ".tsv": return "CSV 表格";
                case ".json": return "JSON";
                case ".xml": return "XML";
                case ".rtf": return "RTF 文档";
                case ".html": case ".htm": return "HTML";
                case ".xaml": return "XAML";
                case ".yaml": case ".yml": return "YAML";
                case ".toml": return "TOML";
                case ".properties": case ".env": case ".ini": case ".cfg": case ".conf": return "配置文件";
                case ".py": case ".pyw": return "Python 脚本";
                case ".js": case ".mjs": case ".cjs": case ".jsx": return "JavaScript";
                case ".ts": case ".tsx": return "TypeScript";
                case ".vue": return "Vue 组件";
                case ".css": case ".scss": case ".less": return "样式表";
                case ".java": case ".kt": case ".kts": return "Java / Kotlin 源码";
                case ".c": case ".h": case ".cpp": case ".hpp": return "C / C++ 源码";
                case ".cs": return "C# 源码";
                case ".go": return "Go 源码";
                case ".rs": return "Rust 源码";
                case ".php": case ".rb": case ".pl": case ".lua": case ".r": case ".swift": case ".dart": return "源码文件";
                case ".sh": case ".bash": case ".zsh": return "Shell 脚本";
                case ".bat": case ".cmd": return "批处理脚本";
                case ".ps1": case ".psm1": return "PowerShell 脚本";
                case ".sql": return "SQL 脚本";
                case ".tex": return "LaTeX 文档";
                case ".rst": case ".adoc": return "说明文档";
                case ".srt": case ".vtt": return "字幕文件";
                case ".diff": case ".patch": return "补丁文件";
                case ".jsonl": case ".ndjson": return "JSON Lines";
                case ".reg": case ".inf": return "注册表 / 配置文件";
                default: return "文档";
            }
        }
        private static Color ExtColor(string ext)
        {
            switch ((ext ?? "").ToLowerInvariant())
            {
                case ".pdf": return Theme.Red;
                case ".docx": return Color.FromArgb(28, 96, 160);
                case ".xlsx": case ".csv": case ".tsv": return Theme.Green;
                case ".pptx": return Theme.Amber;
                default: return Theme.Green;
            }
        }
    }

    internal sealed partial class MainWindow
    {
        private readonly List<Attachment> attachments = new List<Attachment>();
        private int attaching;
        private readonly string tempRoot = Path.Combine(Path.GetTempPath(),"itexe-native-images-"+Guid.NewGuid().ToString("N"));
        private readonly ConcurrentQueue<Dictionary<string,object>> eventQueue = new ConcurrentQueue<Dictionary<string,object>>();
        private readonly System.Windows.Forms.Timer streamTimer = new System.Windows.Forms.Timer{Interval=35};
        private FeedSection streamPart; private readonly StringBuilder streamText=new StringBuilder();
        private sealed class ReasonRecord { internal FeedSection Part; internal readonly StringBuilder Text=new StringBuilder(); internal bool Live, Expanded; }
        private readonly List<ReasonRecord> reasons=new List<ReasonRecord>(); private ReasonRecord currentReason;
        private readonly List<Tuple<string,FeedSection>> toolSections=new List<Tuple<string,FeedSection>>();
        private bool gotFinal, gotError, toolTagShown;

        private static string Mime(string path)
        {
            switch(Path.GetExtension(path).ToLowerInvariant()){case ".png":return "image/png";case ".jpg":case ".jpeg":return "image/jpeg";case ".bmp":return "image/bmp";case ".gif":return "image/gif";case ".webp":return "image/webp";default:return "";}
        }
        private string TempFile(string extension){Directory.CreateDirectory(tempRoot);return Path.Combine(tempRoot,Guid.NewGuid().ToString("N")+extension);}
        private const string DocumentFilterPatterns="*.pdf;*.docx;*.xlsx;*.pptx;*.rtf;*.txt;*.text;*.md;*.markdown;*.rst;*.adoc;*.tex;*.nfo;*.log;*.csv;*.tsv;*.json;*.jsonl;*.ndjson;*.xml;*.xaml;*.html;*.htm;*.yaml;*.yml;*.toml;*.ini;*.cfg;*.conf;*.properties;*.env;*.srt;*.vtt;*.reg;*.inf;*.bat;*.cmd;*.ps1;*.psm1;*.sh;*.bash;*.zsh;*.py;*.pyw;*.js;*.mjs;*.cjs;*.jsx;*.ts;*.tsx;*.vue;*.css;*.scss;*.less;*.java;*.kt;*.kts;*.c;*.h;*.cpp;*.hpp;*.cs;*.go;*.rs;*.php;*.rb;*.pl;*.lua;*.r;*.swift;*.dart;*.sql;*.gradle;*.groovy;*.proto;*.graphql;*.gql;*.diff;*.patch";
        private static readonly HashSet<string> DocumentTypes=new HashSet<string>(DocumentFilterPatterns.Split(';').Select(p=>p.Substring(1)),StringComparer.OrdinalIgnoreCase);
        private void SelectFiles(){using(var dialog=new OpenFileDialog{Multiselect=true,Filter="图片和文档|*.png;*.jpg;*.jpeg;*.bmp;*.gif;*.webp;"+DocumentFilterPatterns+"|所有文件|*.*"})if(dialog.ShowDialog(this)==DialogResult.OK)Observe(AddFiles(dialog.FileNames));}
        private static bool ClipboardHasAttachment(){try{return Clipboard.ContainsFileDropList()||Clipboard.ContainsImage();}catch{return false;}}
        private async Task PasteAttachments()
        {
            if(Clipboard.ContainsFileDropList()){await AddFiles(Clipboard.GetFileDropList().Cast<string>().ToArray());return;}
            if(Clipboard.ContainsImage())
            {
                if(attachments.Count+attaching>=4){SetStatus("最多添加 4 个文件",true);return;}
                string path=TempFile(".png");using(Image image=Clipboard.GetImage())image.Save(path,ImageFormat.Png);
                try{await AddFile(path,"剪贴板截图.png");}finally{try{File.Delete(path);}catch{}}
            }
            else if(Clipboard.ContainsText())input.SelectedText=Clipboard.GetText();else SetStatus("剪贴板没有可用的图片或文件",true);
        }
        private async Task AddFiles(IEnumerable<string> paths)
        {
            if(paths==null)return;foreach(string path in paths){try{await AddFile(path,Path.GetFileName(path));}catch(Exception ex){SetStatus("添加附件失败："+ex.Message,true);}}
        }
        private async Task AddFile(string path,string name)
        {
            if(attachments.Count+attaching>=4)throw new InvalidOperationException("最多添加 4 个文件");
            string mime=Mime(path), ext=Path.GetExtension(path);long size=new FileInfo(path).Length;
            if(size<=0)throw new InvalidOperationException("文件为空");
            if(mime.Length>0&&size>8*1024*1024)throw new InvalidOperationException("图片过大（限 8 MB）");
            if(mime.Length==0&&(!DocumentTypes.Contains(ext)||size>20*1024*1024))throw new InvalidOperationException("不支持的文档类型或文档超过 20 MB（旧版 Office 请另存为 .docx/.xlsx/.pptx 或 PDF）");
            attaching++;SetStatus("正在读取附件…");
            try
            {
                if(mime.Length>0){string snapshot=TempFile(ext);await Task.Run(()=>File.Copy(path,snapshot));attachments.Add(new Attachment{Name=name,Path=snapshot,Mime=mime});}
                else{string data=await Task.Run(()=>Convert.ToBase64String(File.ReadAllBytes(path)));var result=await backend.Post("api/attachment/parse",J.Make("name",name,"data",data));attachments.Add(new Attachment{Name=name,Document=J.Map(result,"document")});}
                RenderAttachments();SetStatus("已添加："+name);
            }
            finally{attaching--;}
        }
        private void RenderAttachments()
        {
            var old=attachStrip.Controls.Cast<Control>().ToArray();attachStrip.Controls.Clear();foreach(var c in old)c.Dispose();
            bool has=attachments.Count>0;
            composer.RowStyles[0].Height=has?66:0;
            if(chatStack!=null)chatStack.RowStyles[1].Height=has?186:152;
            attachStrip.Visible=has;
            foreach(var attachment in attachments)
            {
                Attachment a=attachment;
                var card=new AttachmentCard(a,delegate{attachments.Remove(a);if(a.IsImage)try{File.Delete(a.Path);}catch{}RenderAttachments();});
                card.Margin=new Padding(0,0,8,0);
                attachStrip.Controls.Add(card);
                tips.SetToolTip(card,a.Name+"（点击右上角 × 移除）");
            }
        }
        private string ImageData(Attachment attachment){return "data:"+attachment.Mime+";base64,"+Convert.ToBase64String(File.ReadAllBytes(attachment.Path));}
        private string SaveEventImage(string data)
        {
            int comma=data.IndexOf(',');if(!data.StartsWith("data:image/",StringComparison.OrdinalIgnoreCase)||comma<0)throw new InvalidDataException("图片数据无效");string type=data.Substring(0,comma).ToLowerInvariant();
            string ext=type.Contains("jpeg")?".jpg":type.Contains("webp")?".webp":type.Contains("gif")?".gif":type.Contains("bmp")?".bmp":".png";string path=TempFile(ext);File.WriteAllBytes(path,Convert.FromBase64String(data.Substring(comma+1)));return path;
        }
        private void AddImageToFeed(string path,string name,string actualPath="",string source="",string device="",string sourcePath="",int width=0,int height=0,bool remote=false)
        {
            bool attachment=String.IsNullOrEmpty(source),isScreenshot=source=="screenshot",isFile=source=="file";
            string openPath=File.Exists(actualPath)?actualPath:path;
            string badge=attachment?"图片附件":isScreenshot?"截图 · 屏幕截屏":"图片 · 读取图片";
            int badgeFg=isFile?13:3,badgeBg=isFile?14:4;
            string fileName=Path.GetFileName(String.IsNullOrEmpty(name)?openPath:name);
            string subject=attachment?fileName:(String.IsNullOrWhiteSpace(device)?(remote?"远程设备":"本机"):device);
            string titleInline=Rtf.Chip(badge,badgeFg,badgeBg)+" "+Rtf.Span(subject,1,true);
            if(!attachment&&remote)titleInline+="  "+Rtf.Span("远程",2);
            string fragment=Rtf.Para(titleInline,20,45,105,140,140,8);
            var meta=new StringBuilder();
            if(width>0&&height>0)meta.Append(width+"×"+height);
            long size=0;try{size=new FileInfo(openPath).Length;}catch{}
            if(size>0){if(meta.Length>0)meta.Append(" · ");meta.Append(size>=1048576?String.Format("{0:0.0} MB",size/1048576.0):Math.Max(1,size/1024)+" KB");}
            if(!attachment&&fileName.Length>0){if(meta.Length>0)meta.Append(" · ");meta.Append(fileName);}
            if(meta.Length>0)fragment+=Rtf.Para(Rtf.Span(meta.ToString(),2)+"  "+Rtf.Span("点击图片预览大图",3,true),18,55,10,140,140,8);
            string location="";
            if(!attachment&&!String.IsNullOrWhiteSpace(actualPath)){
                if(isScreenshot)location="已保存到本机："+actualPath;
                else if(!String.IsNullOrWhiteSpace(sourcePath)&&!String.Equals(sourcePath,actualPath,StringComparison.OrdinalIgnoreCase))location="图片原路径："+sourcePath+"\n已保存本机副本："+actualPath;
                else location="图片路径："+actualPath;
            }
            if(location.Length>0)fragment+=Rtf.Para(Rtf.Span(location,2),18,60,6,140,140,8,255);
            try{fragment+=ImageFiles.ThumbnailRtf(path);}catch{fragment+=Rtf.Para(Rtf.Span("该图片暂不支持内嵌预览，可点击「打开图片」查看原图。",2),18,70,18,120);}
            feed.Add(fragment,()=>OpenImagePreview(path,actualPath));
            if(!String.IsNullOrWhiteSpace(actualPath))
            {
                feed.Add(Rtf.ActionStart("查看原图"),()=>OpenImagePreview(path,actualPath));
                feed.Add(Rtf.ActionNext("打开图片"),()=>OpenOriginal(openPath));
                feed.Add(Rtf.ActionNext("复制路径",true),()=>{try{Clipboard.SetText(actualPath);SetStatus("已复制图片路径");}catch{}});
            }
        }
        private void AddSavedReportCard(string path,string badge,string subtitle)
        {
            if(String.IsNullOrWhiteSpace(path))return;
            string fragment=Rtf.Para(Rtf.Chip(badge,7,12)+" "+Rtf.Span(subtitle,1,true)+"  "+Rtf.Span(Path.GetFileName(path),2,false),20,45,105,140,140,8);
            fragment+=Rtf.Para(Rtf.Span("保存位置："+path,2),18,55,6,140,140,8,255);
            feed.Add(fragment,()=>OpenOriginal(path));
            feed.Add(Rtf.ActionStart("打开报告"),()=>OpenOriginal(path));
            feed.Add(Rtf.ActionNext("复制路径",true),()=>{try{Clipboard.SetText(path);SetStatus("已复制报告路径");}catch{}});
        }
        private void OpenOriginal(string path){try{if(File.Exists(path))Process.Start(new ProcessStartInfo(path){UseShellExecute=true});}catch(Exception ex){ShowNotice(this,"打开文件失败",ex.Message);}}
        private void OpenImagePreview(string path,string actualPath)
        {
            try
            {
                var area=Screen.FromControl(this).WorkingArea;
                using(var bitmap=ImageFiles.Fit(path,Math.Min(area.Width-160,1100),Math.Min(area.Height-230,720)))
                {
                    int width=Math.Min(area.Width-50,Math.Max(560,bitmap.Width+56));
                    int height=Math.Min(area.Height-70,Math.Max(340,bitmap.Height+152));
                    using(var dlg=SurfaceDialog("图片预览",width,height))
                    {
                        var layout=Stack(24,-100,44);
                        var hero=DialogHero("图","图片预览",String.IsNullOrEmpty(actualPath)?"点击下方按钮查看或保存原图":actualPath);
                        Place(layout,0,hero);
                        var frame=new RoundedFrame{Dock=DockStyle.Fill,BackColor=Theme.Background,FillColor=Color.FromArgb(24,31,36),BorderColor=Color.FromArgb(24,31,36),Radius=14f,Padding=new Padding(8),Margin=new Padding(0)};
                        var box=new PictureBox{Dock=DockStyle.Fill,Image=bitmap,SizeMode=PictureBoxSizeMode.Zoom,BackColor=Color.FromArgb(24,31,36)};
                        frame.Controls.Add(box);Place(layout,1,frame);
                        var save=Btn("保存原图",(s,e)=>{using(var saveDlg=new SaveFileDialog{FileName="图片"+Path.GetExtension(path),Filter="图片文件|*"+Path.GetExtension(path)})if(saveDlg.ShowDialog(dlg)==DialogResult.OK)File.Copy(path,saveDlg.FileName,true);});
                        var open=Btn("查看原图",(s,e)=>OpenOriginal(File.Exists(actualPath)?actualPath:path));
                        var close=Btn("关闭",(s,e)=>dlg.Close());
                        Place(layout,2,DialogActions(open,save,close));
                        dlg.CancelButton=close;dlg.KeyPreview=true;dlg.KeyDown+=(s,e)=>{if(e.KeyCode==Keys.Escape)dlg.Close();};
                        dlg.Controls.Add(layout);dlg.ShowDialog(this);box.Image=null;
                    }
                }
            }
            catch{OpenOriginal(File.Exists(actualPath)?actualPath:path);}
        }

        private string chatRequestId = "", lastChatDevice = "local";
        private int chatReloadSeq;
        private bool chatStopped;
        private void OnSendButtonClick(){if(chatBusy)Observe(StopChat());else Observe(SendChat(false));}
        private async Task StopChat(){if(!chatBusy)return;string rid=chatRequestId;try{sendButton.Text="正在停止…";}catch{}try{await backend.Post("/api/chat/stop",J.Make("request_id",rid));}catch{}}
        private void AddRetryLink(){feed.Add(Rtf.ActionParagraph("重试上一条"),()=>{if(!chatBusy)Observe(SendChat(true));});}
        private void AddAnswerActions(List<Dictionary<string,object>> actions)
        {
            if(actions==null||actions.Count==0)return;
            var valid=new List<Dictionary<string,object>>();
            foreach(var a in actions){if(a!=null&&J.Str(a,"type").Length>0)valid.Add(a);}
            if(valid.Count==0)return;
            feed.Add(Rtf.TypeChip("可用操作",2,6));
            for(int i=0;i<valid.Count;i++)
            {
                Dictionary<string,object> a=valid[i];
                string label=J.Str(a,"label",J.Str(a,"type"));
                if(i==0)feed.Add(Rtf.ActionStart(label),()=>HandleAnswerAction(a));
                else feed.Add(Rtf.ActionNext(label,i==valid.Count-1),()=>HandleAnswerAction(a));
            }
        }
        private void HandleAnswerAction(Dictionary<string,object> act)
        {
            string type=J.Str(act,"type");try
            {
                if(type=="copy_command"){string text=J.Str(act,"text");if(text.Length==0)return;Clipboard.SetText(text);SetStatus(J.Str(act,"label")=="复制修改命令"?"已复制修改命令":"已复制命令");}
                else if(type=="open_path")
                {
                    string path=J.Str(act,"path");if(path.Length==0)return;
                    if(File.Exists(path)){Process.Start(new ProcessStartInfo("explorer.exe","/select,\""+path+"\""){UseShellExecute=true});SetStatus("已打开路径："+path);}
                    else if(Directory.Exists(path)){Process.Start(new ProcessStartInfo("explorer.exe","\""+path+"\""){UseShellExecute=true});SetStatus("已打开路径："+path);}
                    else SetStatus("路径不存在："+path,true);
                }
                else if(type=="view_image")
                {
                    string path=J.Str(act,"path"),data=J.Str(act,"data");
                    if(path.Length==0||!File.Exists(path)){if(data.Length>0){try{path=SaveEventImage(data);}catch{}}}
                    if(path.Length>0&&File.Exists(path))OpenImagePreview(path,path);else SetStatus("图片文件不存在",true);
                }
                else if(type=="recheck"){string mid=J.Str(act,"module");if(mid.Length>0)Observe(RunCheck(mid));}
                else if(type=="quick_tool"){string target=J.Str(act,"target");if(target.Length>0)Observe(AddQuickToolFromAnswer(J.Str(act,"name"),target,J.Str(act,"kind")));}
            }
            catch(Exception ex){SetStatus("操作失败："+ex.Message,true);}
        }
        private async Task AddQuickToolFromAnswer(string name,string target,string kind)
        {
            try
            {
                Dictionary<string,object> r=await backend.Post("api/quick-tools/add",J.Make("name",name??"","target",target??"","kind",kind??""));
                SetStatus("已创建快捷工具："+J.Str(J.Map(r,"tool"),"name",target));
            }
            catch(Exception ex){ShowNotice(this,"创建快捷工具失败",ex.Message);}
        }
        private async Task SendChat(bool retry = false)
        {
            if(!ready||chatBusy)return;if(attaching>0){SetStatus("附件正在读取，请稍候",true);return;}
            string text=retry?"":input.Text.Trim();if(!retry&&text.Length==0&&attachments.Count==0)return;
            if(String.IsNullOrWhiteSpace(J.Str(J.Map(config,"llm"),"base_url"))){SetStatus("请先配置模型接口地址",true);OpenSettings();return;}
            if(!retry&&!RequireOnline())return;
            string device=retry?(String.IsNullOrEmpty(lastChatDevice)?"local":lastChatDevice):TargetId;
            var files=retry?new List<Attachment>():attachments.ToList();
            if(!retry){attachments.Clear();RenderAttachments();input.Clear();lastChatDevice=device;}
            chatReloadSeq++;StartFeed();chatBusy=true;activeWork++;chatRequestId=Guid.NewGuid().ToString("N");sendButton.Text="停止";sendButton.AccessibleName="停止生成";
            if(!retry){if(text.Length>0)feed.Add(Rtf.UserMessage(text));else feed.Add(Rtf.UserParagraph("你",true));foreach(var a in files)if(a.IsImage)AddImageToFeed(a.Path,a.Name);else feed.Add(Rtf.Para(Rtf.Chip("文档附件",13,14)+" "+Rtf.Span(a.Name,1),20,70,45,120));}
            feed.Add(Rtf.TypeChip("助手回答",3,4));
            feed.Add(Rtf.Para(Rtf.Span("Windows AI助手",3,true)+"  "+Rtf.Span("· "+J.Str(J.Map(config,"llm"),"model"),2),22,45,150,0,0,0,280));gotFinal=false;gotError=false;toolTagShown=false;chatStopped=false;streamPart=null;streamText.Clear();currentReason=null;toolSections.Clear();
            streamTimer.Tick-=OnStreamTick;streamTimer.Tick+=OnStreamTick;streamTimer.Start();SetStatus("正在分析…");
            try
            {
                var images=await Task.Run(()=>files.Where(a=>a.IsImage).Select(ImageData).ToArray());var documents=files.Where(a=>!a.IsImage).Select(a=>a.Document).ToArray();
                object body=retry?J.Make("retry",true,"device_id",device,"request_id",chatRequestId):J.Make("text",text,"images",images,"documents",documents,"device_id",device,"request_id",chatRequestId);
                await backend.StreamChat(body,e=>eventQueue.Enqueue(e)); DrainEvents();
                if(!gotFinal&&!gotError){feed.Add(Rtf.ErrorCard("连接中断：未能收到完整回复，请重试。"));AddRetryLink();}
            }
            catch(Exception ex){DrainEvents();feed.Add(Rtf.ErrorCard("排查请求失败："+ex.Message));SetStatus(ex.Message,true);AddRetryLink();}
            finally{streamTimer.Stop();DrainEvents();FinishReason();chatBusy=false;activeWork--;chatRequestId="";sendButton.Enabled=true;sendButton.Text="↑ 发送";sendButton.AccessibleName="开始排查";Observe(RefreshFixes(true));if(gotFinal&&!chatStopped)SetStatus("排查完成");if(TargetId!=device){lastChatDevice=TargetId;Observe(LoadChatHistory(TargetId));}input.Focus();}
        }
        private void OnStreamTick(object sender,EventArgs e){DrainEvents();}
        private void DrainEvents()
        {
            Dictionary<string,object> e;var delta=new StringBuilder();string pending="";
            while(eventQueue.TryDequeue(out e))
            {
                string type=J.Str(e,"type");if(type=="assistant_delta"||type=="reasoning_delta"){
                    if(pending!=type&&delta.Length>0){HandleEvent(J.Make("type",pending,"text",delta.ToString()));delta.Clear();}pending=type;delta.Append(J.Str(e,"text"));
                }else{if(delta.Length>0){HandleEvent(J.Make("type",pending,"text",delta.ToString()));delta.Clear();pending="";}HandleEvent(e);}
            }
            if(delta.Length>0)HandleEvent(J.Make("type",pending,"text",delta.ToString()));
        }
        private void HandleEvent(Dictionary<string,object> ev)
        {
            string type=J.Str(ev,"type");try
            {
                switch(type)
                {
                    case "status":SetStatus(J.Str(ev,"text","正在分析…"));break;
                    case "reasoning_delta":
                        if(currentReason==null){var reason=new ReasonRecord{Live=true,Expanded=true};reason.Part=feed.Add("",()=>{reason.Expanded=!reason.Expanded;RenderReason(reason);});reasons.Add(reason);currentReason=reason;}
                        currentReason.Text.Append(J.Str(ev,"text"));if(!hideThinking.Checked)RenderReason(currentReason);SetStatus("深度思考中…（"+currentReason.Text.Length+" 字）");break;
                    case "assistant_delta":FinishReason();if(streamPart==null){streamPart=feed.Add(Rtf.StreamCardStart());streamText.Clear();}string text=J.Str(ev,"text");streamText.Append(text);feed.Extend(streamPart,text,1,true);SetStatus("正在生成回答…");break;
                    case "tool_start":FinishReason();if(streamPart!=null){string preamble=streamText.ToString();if(!String.IsNullOrWhiteSpace(preamble))feed.Replace(streamPart,Rtf.PreambleCard(preamble));else feed.Replace(streamPart,"");streamPart=null;streamText.Clear();}if(!toolTagShown){feed.Add(Rtf.TypeChip("工具步骤",2,6));toolTagShown=true;}string label=J.Str(ev,"label",J.Str(ev,"name","工具"));var tool=feed.Add(Rtf.ToolStatus(label,"",false,true));toolSections.Add(Tuple.Create(label,tool));SetStatus("正在查询："+label);break;
                    case "tool_end":string toolLabel=J.Str(ev,"label",J.Str(ev,"name","工具"));int i=toolSections.FindLastIndex(t=>t.Item1==toolLabel);if(i<0&&toolSections.Count>0)i=toolSections.Count-1;if(i>=0){var t=toolSections[i];toolSections.RemoveAt(i);feed.Replace(t.Item2,Rtf.ToolStatus(toolLabel,J.Str(ev,"summary",J.Bool(ev,"ok")?"完成":"失败"),J.Bool(ev,"ok"),false));}var evidence=J.Map(ev,"evidence");if(evidence.Count>0){feed.Add(Rtf.EvidenceCard(J.Str(evidence,"title",toolLabel),J.Bool(evidence,"ok",true),J.Str(evidence,"summary"),J.List(evidence,"items")));AddAnswerActions(J.List(evidence,"actions"));}SetStatus("正在分析证据…");break;
                    case "proposal":var f=J.Map(ev,"fix");string id=J.Str(f,"id");feed.Add(Rtf.ProposalLine(J.Str(f,"title"),feed.TextWidthTwips),()=>ShowProposal(id));Observe(RefreshFixes(true));break;
                    case "image":if(J.Str(ev,"data").Length>0){string path=SaveEventImage(J.Str(ev,"data"));AddImageToFeed(path,J.Str(ev,"name"),J.Str(ev,"path"),J.Str(ev,"source"),J.Str(ev,"device"),J.Str(ev,"source_path"),J.Int(ev,"width"),J.Int(ev,"height"),J.Bool(ev,"remote"));}break;
                    case "final":FinishReason();string markdown=J.Str(ev,"content");if(streamPart==null)feed.AddMarkdown(markdown,true);else feed.ReplaceMarkdown(streamPart,markdown,true);streamPart=null;streamText.Clear();gotFinal=true;AddAnswerActions(J.List(ev,"actions"));break;
                    case "cancelled":FinishReason();string partialText=J.Str(ev,"content");if(streamPart==null){if(partialText.Length>0)feed.AddMarkdown(partialText,true);}else{if(partialText.Length>0)feed.ReplaceMarkdown(streamPart,partialText,true);else feed.Replace(streamPart,"");streamPart=null;streamText.Clear();}feed.Add(Rtf.CancelledCard("已停止生成"+(J.Bool(ev,"partial")?"（保留以上已输出内容）":"")));gotFinal=true;chatStopped=true;SetStatus("已停止生成");break;
                    case "error":gotError=true;FinishReason();string emsg=J.Str(ev,"message","未知错误");feed.Add(Rtf.ErrorCard("排查中断："+emsg));AddRetryLink();SetStatus("排查中断："+emsg,true);break;
                }
            }catch(Exception ex){SetStatus("界面渲染失败："+ex.Message,true);feed.Add(Rtf.ErrorCard("处理消息失败："+ex.Message));}
        }
        private void RenderReason(ReasonRecord reason)
        {
            if(hideThinking.Checked){feed.Replace(reason.Part,"");return;}
            string value=Rtf.ReasoningTitle(reason.Live,reason.Text.Length,reason.Expanded);if(reason.Expanded)value+=Rtf.ReasoningBody(reason.Text.ToString());feed.Replace(reason.Part,value);
        }
        private void FinishReason(){if(currentReason==null)return;currentReason.Live=false;currentReason.Expanded=false;RenderReason(currentReason);currentReason=null;}
        private void ChangeThinkingVisibility(){foreach(var reason in reasons)RenderReason(reason);}
        // v3.0.54：每台主机独立的 AI 诊断会话——切换主机时重新加载该主机自己的对话历史
        private void ShowChatHistory(Dictionary<string,object> view)
        {
            reasons.Clear();currentReason=null;streamPart=null;streamText.Clear();toolSections.Clear();gotFinal=false;gotError=false;toolTagShown=false;chatStopped=false;
            var raw=view==null?null:J.Get(view,"messages") as System.Collections.IEnumerable;bool hasMessages=false;
            if(raw!=null)foreach(object item in raw){var m=item as Dictionary<string,object>;if(m==null)continue;string role=J.Str(m,"role"),text=J.Str(m,"text").Trim();if((role=="user"||role=="assistant")&&text.Length>0){hasMessages=true;break;}}
            if(!hasMessages){RenderWelcome();return;}
            RestoreChatHistory(view);
        }
        private async Task LoadChatHistory(string deviceId)
        {
            string did=String.IsNullOrEmpty(deviceId)?"local":deviceId;int seq=++chatReloadSeq;Dictionary<string,object> view;
            try{view=await backend.Get("api/chat/history?limit=200&device_id="+EscKey(did));}
            catch(Exception ex){if(seq!=chatReloadSeq||did!=TargetId||chatBusy)return;lastChatDevice=did;ShowChatHistory(null);SetStatus("读取主机对话历史失败："+ex.Message,true);return;}
            if(seq!=chatReloadSeq||did!=TargetId||chatBusy)return;
            lastChatDevice=did;ShowChatHistory(view);
        }
        private async Task ClearConversation(bool confirm)
        {
            if(chatBusy||checksRunning.Count>0){SetStatus("正在排查或检测，请稍候再开启新会话",true);return;}
            string device=TargetId;string who=ActiveDevice==null?"本机":("远程电脑「"+J.Str(ActiveDevice,"name")+"」");
            if(confirm&&ShowNotice(this,"新会话","确定开启新会话并清空 "+who+" 当前的 AI 诊断对话？\n累计的导出报告记录、修改方案和操作记录都会保留。","开启新会话",true,true)!=DialogResult.Yes)return;
            chatReloadSeq++;await backend.Post("api/chat/reset",J.Make("device_id",device));lastChatDevice=device;reasons.Clear();currentReason=null;streamPart=null;RenderWelcome();SetStatus("已开启新会话（累计报告记录已保留）");
        }
        private void DisposeChatResources()
        {
            streamTimer.Dispose();try{string path=Path.GetFullPath(tempRoot),prefix=Path.GetFullPath(Path.GetTempPath()).TrimEnd(Path.DirectorySeparatorChar)+Path.DirectorySeparatorChar+"itexe-native-images-";if(path.StartsWith(prefix,StringComparison.OrdinalIgnoreCase)&&Directory.Exists(path))Directory.Delete(path,true);}catch{}
        }
    }
}
