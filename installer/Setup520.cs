using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("QDeck 5.35.1 Setup")]
[assembly: AssemblyProduct("QDeck")]
[assembly: AssemblyFileVersion("5.35.1.0")]
[assembly: AssemblyInformationalVersion("5.35.1")]

internal static class Setup520
{
    [STAThread]
    private static int Main()
    {
        string temp = Path.Combine(Path.GetTempPath(), "QDeckSetup-" + Guid.NewGuid().ToString("N"));
        try
        {
            Directory.CreateDirectory(temp);
            Extract("QDeck.Payload", Path.Combine(temp, "QDeck.zip"));
            string wizard = Path.Combine(temp, "setup.ps1");
            Extract("QDeck.Wizard", wizard);
            string powershell = Path.Combine(Environment.SystemDirectory,
                @"WindowsPowerShell\v1.0\powershell.exe");
            var start = new ProcessStartInfo(powershell,
                "-NoProfile -STA -NonInteractive -ExecutionPolicy Bypass -File \"" + wizard + "\"");
            start.UseShellExecute = false;
            start.CreateNoWindow = true;
            start.RedirectStandardError = true;
            start.WorkingDirectory = temp;
            using (Process process = Process.Start(start))
            {
                string errors = process.StandardError.ReadToEnd().Trim();
                process.WaitForExit();
                if (process.ExitCode != 0)
                {
                    string message = "安装向导启动失败（退出码 " + process.ExitCode + "）。";
                    if (errors.Length != 0)
                        message += Environment.NewLine + Environment.NewLine + errors;
                    MessageBox.Show(message, "QDeck Setup", MessageBoxButtons.OK, MessageBoxIcon.Error);
                }
                return process.ExitCode;
            }
        }
        catch (Exception error)
        {
            MessageBox.Show(error.Message, "QDeck Setup", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
        finally
        {
            try { Directory.Delete(temp, true); }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
        }
    }

    private static void Extract(string resource, string destination)
    {
        using (Stream source = Assembly.GetExecutingAssembly().GetManifestResourceStream(resource))
        {
            if (source == null)
                throw new InvalidDataException("Missing setup resource: " + resource);
            using (FileStream file = File.Create(destination))
                source.CopyTo(file);
        }
    }
}
