using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Net;
using System.Net.Http;
using System.Net.Sockets;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

internal static class Program
{
    [STAThread]
    private static void Main()
    {
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        try
        {
            Application.Run(new LauncherForm());
        }
        catch (Exception ex)
        {
            try
            {
                var dir = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, ".runtime");
                Directory.CreateDirectory(dir);
                File.WriteAllText(Path.Combine(dir, "launcher.log"), ex.ToString());
            }
            catch
            {
            }
            MessageBox.Show(ex.Message, "Montador de vídeos", MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
    }
}

internal sealed class LauncherForm : Form
{
    private readonly Label _status;
    private readonly ProgressBar _progress;
    private readonly Button _openButton;
    private readonly Button _closeButton;
    private readonly string _appDir;
    private Process _server;
    private int _port;
    private bool _closing;

    public LauncherForm()
    {
        _appDir = AppDomain.CurrentDomain.BaseDirectory.TrimEnd(Path.DirectorySeparatorChar);
        Text = "Montador de vídeos de ativação";
        Width = 520;
        Height = 240;
        FormBorderStyle = FormBorderStyle.FixedDialog;
        MaximizeBox = false;
        StartPosition = FormStartPosition.CenterScreen;
        Font = new Font("Segoe UI", 10F);

        var title = new Label
        {
            Text = "Montador de vídeos de ativação",
            Left = 20,
            Top = 18,
            Width = 460,
            Height = 28,
            Font = new Font("Segoe UI", 13F, FontStyle.Bold),
        };
        _status = new Label
        {
            Text = "Preparando o aplicativo...",
            Left = 20,
            Top = 58,
            Width = 460,
            Height = 48,
        };
        _progress = new ProgressBar
        {
            Left = 20,
            Top = 112,
            Width = 460,
            Height = 18,
            Style = ProgressBarStyle.Marquee,
            MarqueeAnimationSpeed = 30,
        };
        _openButton = new Button
        {
            Text = "Abrir no navegador",
            Left = 20,
            Top = 148,
            Width = 180,
            Height = 34,
            Enabled = false,
        };
        _closeButton = new Button
        {
            Text = "Encerrar",
            Left = 300,
            Top = 148,
            Width = 180,
            Height = 34,
        };

        _openButton.Click += (_, __) => OpenBrowser();
        _closeButton.Click += (_, __) => Close();
        FormClosing += OnFormClosing;

        Controls.Add(title);
        Controls.Add(_status);
        Controls.Add(_progress);
        Controls.Add(_openButton);
        Controls.Add(_closeButton);

        Shown += async (_, __) => await StartAsync();
    }

    private async Task StartAsync()
    {
        try
        {
            await Task.Run(() => PrepareEnvironment());
            StartServer();
            OpenBrowser();
            _progress.Style = ProgressBarStyle.Continuous;
            _progress.Value = 100;
            _openButton.Enabled = true;
            SetStatus("O aplicativo está aberto no navegador.\nPode usar esta janela para abrir de novo ou encerrar.");
        }
        catch (Exception ex)
        {
            try
            {
                Directory.CreateDirectory(RuntimeDir);
                File.WriteAllText(Path.Combine(RuntimeDir, "launcher.log"), ex.ToString());
            }
            catch
            {
            }
            _progress.Style = ProgressBarStyle.Continuous;
            _progress.Value = 0;
            SetStatus("Não foi possível abrir o aplicativo.\n" + ex.Message);
            MessageBox.Show(this, ex.Message, "Montador de vídeos", MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
    }

    private void PrepareEnvironment()
    {
        ServicePointManager.SecurityProtocol = SecurityProtocolType.Tls12 | SecurityProtocolType.Tls13;
        Directory.CreateDirectory(Path.Combine(_appDir, "fundos"));
        Directory.CreateDirectory(Path.Combine(_appDir, "saida"));
        Directory.CreateDirectory(Path.Combine(_appDir, "cache"));
        Directory.CreateDirectory(RuntimeDir);

        SetStatus("Verificando o Python...");
        var python = EnsurePython();

        SetStatus("Verificando o FFmpeg...");
        EnsureFfmpeg();

        SetStatus("Instalando os componentes do aplicativo...\nIsso só demora na primeira vez.");
        Log("python=" + python);
        RunProcess(python, "-m pip install --disable-pip-version-check -r requirements.txt", _appDir, true);
        RunProcess(python, "-c \"import streamlit\"", _appDir, true);
        Log("deps ok");
    }

    private string EnsurePython()
    {
        var local = Path.Combine(RuntimeDir, "python", "python.exe");
        if (PythonWorks(local))
        {
            EnsurePip(local);
            return local;
        }

        var system = FindSystemPython();
        if (system != null)
        {
            EnsurePip(system);
            return system;
        }

        SetStatus("Baixando o Python...\nIsso só acontece na primeira vez.");
        var zipPath = Path.Combine(RuntimeDir, "python-embed.zip");
        Download("https://www.python.org/ftp/python/3.14.11/python-3.14.11-embed-amd64.zip", zipPath);
        var pythonDir = Path.Combine(RuntimeDir, "python");
        if (Directory.Exists(pythonDir))
        {
            Directory.Delete(pythonDir, true);
        }
        ZipFile.ExtractToDirectory(zipPath, pythonDir);
        File.Delete(zipPath);
        EnableEmbeddableSite(pythonDir);
        if (!PythonWorks(local))
        {
            throw new InvalidOperationException("O Python foi baixado, mas não iniciou neste computador.");
        }
        EnsurePip(local);
        return local;
    }

    private void EnsureFfmpeg()
    {
        if (FindTool("ffmpeg.exe") != null && FindTool("ffprobe.exe") != null)
        {
            return;
        }

        SetStatus("Baixando o FFmpeg...\nIsso só acontece na primeira vez.");
        var zipPath = Path.Combine(RuntimeDir, "ffmpeg.zip");
        Download("https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip", zipPath);
        var extractDir = Path.Combine(RuntimeDir, "ffmpeg-extract");
        if (Directory.Exists(extractDir))
        {
            Directory.Delete(extractDir, true);
        }
        ZipFile.ExtractToDirectory(zipPath, extractDir);
        File.Delete(zipPath);

        var ffmpeg = FindFile(extractDir, "ffmpeg.exe");
        var ffprobe = FindFile(extractDir, "ffprobe.exe");
        if (ffmpeg == null || ffprobe == null)
        {
            throw new InvalidOperationException("O pacote do FFmpeg foi baixado, mas os programas não foram encontrados.");
        }

        var binDir = Path.Combine(RuntimeDir, "ffmpeg");
        Directory.CreateDirectory(binDir);
        File.Copy(ffmpeg, Path.Combine(binDir, "ffmpeg.exe"), true);
        File.Copy(ffprobe, Path.Combine(binDir, "ffprobe.exe"), true);
        Directory.Delete(extractDir, true);
    }

    private void StartServer()
    {
        SetStatus("Abrindo o aplicativo...");
        var python = EnsurePython();
        _port = FindFreePort(8510);
        var psi = new ProcessStartInfo
        {
            FileName = PreferPythonW(python),
            Arguments = "-m streamlit run app.py --server.port " + _port +
                        " --server.headless true --browser.gatherUsageStats false --server.fileWatcherType none",
            WorkingDirectory = _appDir,
            UseShellExecute = false,
            CreateNoWindow = true,
        };
        ApplyRuntimePath(psi);
        _server = Process.Start(psi);
        if (_server == null)
        {
            throw new InvalidOperationException("Não foi possível iniciar o aplicativo.");
        }
        Log("server pid=" + _server.Id + " port=" + _port);

        var deadline = DateTime.UtcNow.AddSeconds(40);
        while (DateTime.UtcNow < deadline)
        {
            if (_server.HasExited)
            {
                throw new InvalidOperationException("O aplicativo fechou logo depois de iniciar.");
            }
            if (PortIsOpen(_port))
            {
                return;
            }
            Thread.Sleep(300);
        }
        throw new InvalidOperationException("O aplicativo demorou demais para abrir.");
    }

    private void OpenBrowser()
    {
        if (_port <= 0)
        {
            return;
        }
        Process.Start(new ProcessStartInfo
        {
            FileName = "http://localhost:" + _port,
            UseShellExecute = true,
        });
    }

    private void OnFormClosing(object sender, FormClosingEventArgs e)
    {
        _closing = true;
        try
        {
            if (_server != null && !_server.HasExited)
            {
                _server.Kill();
                _server.WaitForExit(3000);
            }
        }
        catch
        {
        }
    }

    private string FindSystemPython()
    {
        foreach (var candidate in new[] { "py", "python" })
        {
            try
            {
                var args = candidate == "py" ? "-3 -c \"import sys; print(sys.executable)\"" : "-c \"import sys; print(sys.executable)\"";
                var output = RunProcess(candidate, args, _appDir, false);
                var path = (output ?? "").Trim();
                if (PythonWorks(path))
                {
                    return path;
                }
            }
            catch
            {
            }
        }
        return null;
    }

    private static bool PythonWorks(string python)
    {
        if (string.IsNullOrWhiteSpace(python) || !File.Exists(python))
        {
            return false;
        }
        try
        {
            var output = RunProcess(python, "-c \"import sys; print(sys.version_info[0]*100+sys.version_info[1])\"", Path.GetDirectoryName(python), false);
            int version;
            return int.TryParse((output ?? "").Trim(), out version) && version >= 310;
        }
        catch
        {
            return false;
        }
    }

    private void EnsurePip(string python)
    {
        try
        {
            RunProcess(python, "-m pip --version", _appDir, false);
            return;
        }
        catch
        {
        }

        SetStatus("Preparando o instalador de componentes...");
        var getPip = Path.Combine(RuntimeDir, "get-pip.py");
        Download("https://bootstrap.pypa.io/get-pip.py", getPip);
        RunProcess(python, "\"" + getPip + "\" --disable-pip-version-check", _appDir, true);
    }

    private static void EnableEmbeddableSite(string pythonDir)
    {
        foreach (var pth in Directory.GetFiles(pythonDir, "python*._pth"))
        {
            var text = File.ReadAllText(pth);
            text = text.Replace("#import site", "import site");
            if (!text.Contains("Lib\\site-packages") && !text.Contains("Lib/site-packages"))
            {
                text = text.TrimEnd() + Environment.NewLine + "Lib\\site-packages" + Environment.NewLine;
            }
            File.WriteAllText(pth, text, Encoding.ASCII);
        }
        Directory.CreateDirectory(Path.Combine(pythonDir, "Lib", "site-packages"));
    }

    private string FindTool(string fileName)
    {
        var local = Path.Combine(RuntimeDir, "ffmpeg", fileName);
        if (File.Exists(local))
        {
            return local;
        }
        var path = Environment.GetEnvironmentVariable("PATH") ?? "";
        foreach (var folder in path.Split(Path.PathSeparator))
        {
            try
            {
                var candidate = Path.Combine(folder.Trim(), fileName);
                if (File.Exists(candidate))
                {
                    return candidate;
                }
            }
            catch
            {
            }
        }
        return null;
    }

    private void ApplyRuntimePath(ProcessStartInfo psi)
    {
        var extras = new StringBuilder();
        var ffmpegDir = Path.Combine(RuntimeDir, "ffmpeg");
        var pythonDir = Path.Combine(RuntimeDir, "python");
        if (Directory.Exists(ffmpegDir))
        {
            extras.Append(ffmpegDir).Append(Path.PathSeparator);
        }
        if (Directory.Exists(pythonDir))
        {
            extras.Append(pythonDir).Append(Path.PathSeparator);
        }
        var current = Environment.GetEnvironmentVariable("PATH") ?? "";
        psi.EnvironmentVariables["PATH"] = extras + current;
    }

    private static string PreferPythonW(string python)
    {
        var dir = Path.GetDirectoryName(python);
        var pythonw = Path.Combine(dir ?? "", "pythonw.exe");
        return File.Exists(pythonw) ? pythonw : python;
    }

    private static int FindFreePort(int start)
    {
        for (var port = start; port < start + 40; port++)
        {
            try
            {
                var listener = new TcpListener(IPAddress.Loopback, port);
                listener.Start();
                listener.Stop();
                return port;
            }
            catch
            {
            }
        }
        throw new InvalidOperationException("Não há uma porta livre para abrir o aplicativo.");
    }

    private static bool PortIsOpen(int port)
    {
        try
        {
            using (var client = new TcpClient())
            {
                var result = client.BeginConnect(IPAddress.Loopback, port, null, null);
                var ok = result.AsyncWaitHandle.WaitOne(TimeSpan.FromMilliseconds(250));
                if (!ok)
                {
                    return false;
                }
                client.EndConnect(result);
                return true;
            }
        }
        catch
        {
            return false;
        }
    }

    private static string FindFile(string root, string fileName)
    {
        var matches = Directory.GetFiles(root, fileName, SearchOption.AllDirectories);
        return matches.Length > 0 ? matches[0] : null;
    }

    private static void Download(string url, string destination)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(destination) ?? ".");
        using (var client = new HttpClient())
        {
            client.Timeout = TimeSpan.FromMinutes(10);
            client.DefaultRequestHeaders.UserAgent.ParseAdd("MontadorAtivacao/1.0");
            using (var response = client.GetAsync(url).GetAwaiter().GetResult())
            {
                response.EnsureSuccessStatusCode();
                using (var input = response.Content.ReadAsStreamAsync().GetAwaiter().GetResult())
                using (var output = File.Create(destination))
                {
                    input.CopyTo(output);
                }
            }
        }
    }

    private static string RunProcess(string fileName, string arguments, string workingDirectory, bool throwOnError)
    {
        var psi = new ProcessStartInfo
        {
            FileName = fileName,
            Arguments = arguments,
            WorkingDirectory = workingDirectory,
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
        };
        using (var process = Process.Start(psi))
        {
            if (process == null)
            {
                throw new InvalidOperationException("Não foi possível executar " + fileName);
            }
            var stdoutTask = process.StandardOutput.ReadToEndAsync();
            var stderrTask = process.StandardError.ReadToEndAsync();
            process.WaitForExit();
            var stdout = stdoutTask.Result;
            var stderr = stderrTask.Result;
            if (throwOnError && process.ExitCode != 0)
            {
                var detail = string.IsNullOrWhiteSpace(stderr) ? stdout : stderr;
                throw new InvalidOperationException(detail.Trim());
            }
            if (process.ExitCode != 0)
            {
                throw new InvalidOperationException(stderr);
            }
            return stdout;
        }
    }

    private string RuntimeDir
    {
        get { return Path.Combine(_appDir, ".runtime"); }
    }

    private void Log(string text)
    {
        try
        {
            Directory.CreateDirectory(RuntimeDir);
            File.AppendAllText(Path.Combine(RuntimeDir, "launcher.log"), DateTime.Now.ToString("HH:mm:ss") + " " + text + Environment.NewLine);
        }
        catch
        {
        }
    }

    private void SetStatus(string text)
    {
        if (_closing || IsDisposed)
        {
            return;
        }
        if (InvokeRequired)
        {
            BeginInvoke(new Action<string>(SetStatus), text);
            return;
        }
        _status.Text = text;
    }
}
