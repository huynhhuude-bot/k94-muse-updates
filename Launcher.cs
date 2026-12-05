using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Windows.Forms;
using System.Net.Sockets;

namespace HhdMuseLauncher
{
    static class Program
    {
        private const string WindowTitle = "HHD Muse AI Studio Pro - Công ty truyền thông K94";
        private const int AppPort = 5173;

        static string ResolveRootDir()
        {
            string baseDir = AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\', '/');
            if (File.Exists(Path.Combine(baseDir, "hhd_main.py")))
                return baseDir;
            string parent = Path.GetDirectoryName(baseDir);
            if (!string.IsNullOrEmpty(parent) && File.Exists(Path.Combine(parent, "hhd_main.py")))
                return parent;
            return baseDir;
        }

        static bool IsPortListening(int port)
        {
            try
            {
                using (var client = new TcpClient())
                {
                    var result = client.BeginConnect("127.0.0.1", port, null, null);
                    bool success = result.AsyncWaitHandle.WaitOne(400);
                    if (!success) return false;
                    client.EndConnect(result);
                    return true;
                }
            }
            catch
            {
                return false;
            }
        }

        static void OpenAppWindow(int port)
        {
            string appUrl = "http://127.0.0.1:" + port + "/";
            try
            {
                Process.Start(new ProcessStartInfo
                {
                    FileName = "msedge.exe",
                    Arguments = "--app=" + appUrl + " --window-size=1440,900",
                    UseShellExecute = true
                });
            }
            catch
            {
                try { Process.Start(appUrl); } catch { }
            }
        }

        static string FindPythonw(string rootDir)
        {
            string candidate = Path.Combine(rootDir, "runtime", "pythonw.exe");
            if (File.Exists(candidate)) return candidate;
            string candidate2 = Path.Combine(rootDir, "runtime", "python.exe");
            if (File.Exists(candidate2)) return candidate2;
            return "pythonw.exe";
        }

        [STAThread]
        static void Main()
        {
            string rootDir = ResolveRootDir();

            // Nếu máy chủ đã lắng nghe cổng, mở ngay cửa sổ ứng dụng
            if (IsPortListening(AppPort))
            {
                OpenAppWindow(AppPort);
                return;
            }

            string pythonExe = FindPythonw(rootDir);
            string scriptPath = Path.Combine(rootDir, "hhd_main.py");

            try
            {
                var psi = new ProcessStartInfo
                {
                    FileName = pythonExe,
                    Arguments = "-X utf8 \"" + scriptPath + "\"",
                    WorkingDirectory = rootDir,
                    CreateNoWindow = true,
                    UseShellExecute = false,
                    WindowStyle = ProcessWindowStyle.Hidden
                };
                psi.EnvironmentVariables["PATH"] = Path.Combine(rootDir, "ffmpeg", "bin") + ";" +
                                                  Path.Combine(rootDir, "runtime") + ";" +
                                                  Path.Combine(rootDir, "pro_engine", "chrome") + ";" +
                                                  Environment.GetEnvironmentVariable("PATH");
                psi.EnvironmentVariables["PYTHONUTF8"] = "1";
                Process.Start(psi);

                Thread.Sleep(2000);
                OpenAppWindow(AppPort);
            }
            catch (Exception ex)
            {
                MessageBox.Show("Lỗi khởi động HHD Muse AI Studio:\n" + ex.Message,
                                "HHD Muse - Công ty truyền thông K94",
                                MessageBoxButtons.OK,
                                MessageBoxIcon.Error);
            }
        }
    }
}
