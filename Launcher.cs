using System;
using System.Diagnostics;
using System.IO;
using System.Threading;
using System.Windows.Forms;

class Launcher {
    static readonly string Root = AppDomain.CurrentDomain.BaseDirectory;
    static int Run(string file, string args) {
        var info = new ProcessStartInfo(Path.Combine(Root, @"runtime\" + file), "-B " + args);
        info.UseShellExecute = false;
        info.WorkingDirectory = Root;
        info.EnvironmentVariables["PYTHONUTF8"] = "1";
        using(var p = Process.Start(info)){
            p.WaitForExit();
            return p.ExitCode;
        }
    }
    static int Initialize() {
        var info = new ProcessStartInfo(Path.Combine(Root, @"runtime\python.exe"), "-B runtime.py");
        info.UseShellExecute = false;
        info.WorkingDirectory = Root;
        info.EnvironmentVariables["PYTHONUTF8"] = "1";
        info.CreateNoWindow = true;
        info.RedirectStandardOutput = true;
        info.RedirectStandardInput = true;
        info.EnvironmentVariables["NINJU_PROGRESS"]="1";
        using(var p = new Process {StartInfo=info})
        using(var form = new Form {Text="科学忍具 · 初始化",Width=480,Height=185,
                StartPosition=FormStartPosition.CenterScreen,FormBorderStyle=FormBorderStyle.FixedDialog,
                MaximizeBox=false,MinimizeBox=false}) {
            var label = new Label {Left=22,Top=18,Width=410,Height=25,Text="正在检查运行依赖…"};
            var bar = new ProgressBar {Left=22,Top=48,Width=420,Height=16};
            var cancel = new Button {Left=334,Top=86,Width=108,Height=32,Text="取消下载"};
            form.Controls.AddRange(new Control[]{label,bar,cancel});
            bool cancelled=false, installing=false, finished=false;
            cancel.Click += delegate { form.Close(); };
            form.FormClosing += (sender,e) => {
                if(finished) return;
                e.Cancel=true;
                if(installing || cancelled || p.HasExited) return;
                cancelled=true;
                cancel.Enabled=false;
                label.Text="正在取消下载…";
                try { p.Kill(); } catch(InvalidOperationException) {}
            };
            p.OutputDataReceived += (sender,e) => {
                if(e.Data==null) return;
                var parts=e.Data.Split(' ');
                form.BeginInvoke((Action)delegate {
                    if(cancelled) return;
                    if(parts[0]=="INSTALL") {
                        installing=true;
                        p.StandardInput.WriteLine("OK");
                        cancel.Enabled=false;
                        label.Text="正在安装并验证运行依赖，请稍候…";
                    } else if(parts[0]=="PROGRESS") {
                        long n=long.Parse(parts[1]), total=long.Parse(parts[2]);
                        bar.Value=(int)(100*n/total);
                        label.Text=String.Format("正在下载运行依赖   {0}%    {1:F1} / {2:F1} MB",bar.Value,n/1e6,total/1e6);
                    }
                });
            };
            form.Shown += delegate {
                p.Start();
                p.BeginOutputReadLine();
                new Thread(delegate() {
                    p.WaitForExit();
                    form.BeginInvoke((Action)delegate {finished=true; form.Close();});
                }).Start();
            };
            form.ShowDialog();
            return cancelled ? -1 : p.ExitCode;
        }
    }
    [STAThread]
    static int Main(string[] args){
        try {
            bool first;
            using(var guard = new Mutex(true, @"Local\KexueRenju-" + Root.ToLowerInvariant().GetHashCode(), out first)){
                if (!first) return 2;
                if(!File.Exists(Path.Combine(Root, @"runtime\ready-6"))){
                    if (MessageBox.Show("首次启动需从 Python 官方软件仓库下载约 224 MB 依赖，安装在程序目录内。完成后可离线使用计时。是否继续？",
                        "科学忍具 · 初始化",MessageBoxButtons.OKCancel,MessageBoxIcon.Information)!=DialogResult.OK) return 1;
                    int init=Initialize();
                    if(init==-1) return 0;
                    if(init!=0)
                        throw new Exception("初始化失败。请检查网络及目录写入权限，再次打开会重试。");
                }
                string command = "run.py";
                if(args.Length==1 && args[0]=="--check-startup") command += " --check-startup check.json";
                int rc=Run("pythonw.exe",command);
                if(rc!=0) throw new Exception("启动异常，请检查运行日志。如依赖损坏，请重新安装到空目录。");
                return rc;
            }
        } catch(Exception ex){
            MessageBox.Show(ex.Message,"科学忍具",MessageBoxButtons.OK,MessageBoxIcon.Warning);
            return 1;
        }
    }
}
