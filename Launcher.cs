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
            using(var guard = new Mutex(true, @"Local\KexueRenju-" + Root.ToLowerInvariant().GetHashCode(), out first)){
                if (!first) return 2;
                if(!File.Exists(Path.Combine(Root, @"runtime\ready-6")))
                    throw new Exception("离线运行环境不完整，请重新运行完整安装包。");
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
