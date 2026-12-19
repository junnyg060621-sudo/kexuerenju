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
    [STAThread]
    static int Main(string[] args){
        try {
            bool first;
            using(var guard = new Mutex(true, @"Local\KexueRenju-Beta5-" + Root.ToLowerInvariant().GetHashCode(), out first)){
                if (!first) return 2;
                if(!File.Exists(Path.Combine(Root, @"runtime\ready-5"))){
                    if (MessageBox.Show("首次启动需从 Python 官方软件仓库下载约 220 MB 依赖，安装在程序目录内。完成后可离线使用计时。是否继续？",
                        "科学忍具 · 初始化",MessageBoxButtons.OKCancel,MessageBoxIcon.Information)!=DialogResult.OK) return 1;
                    if(Run("python.exe","runtime.py")!=0)
                        throw new Exception("初始化失败。请检查网络及目录写入权限，再次打开会重试。");
                }
                string command = "run.py";
                if(args.Length==1 && args[0]=="--check-startup") command += " --check-startup check.json";
                int rc=Run("pythonw.exe",command);
                if(rc!=0) throw new Exception("启动异常，请检查运行日志。如依赖损坏，请重新解压到空目录。");
                return rc;
            }
        } catch(Exception ex){
            MessageBox.Show(ex.Message,"科学忍具",MessageBoxButtons.OK,MessageBoxIcon.Warning);
            return 1;
        }
    }
}
