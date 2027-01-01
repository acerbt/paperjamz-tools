using System.Diagnostics;
using System.IO.Compression;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;

namespace PaperJamz.Host;

/// <summary>
/// Beat This! (CPJKU, MIT) run on the person's own computer: the page asks the host to install it into a private folder
/// (Library/BeatThis: its own Python, its own packages, its own model cache) and to analyse one audio file the page wrote into
/// Library/Analysis. Nothing is installed or run unless the person pressed the button for it.
///
/// What the host runs is fixed: uv (downloaded once from github.com/astral-sh/uv, checked against the SHA-256 file published
/// beside it, or found on the PATH) creates the private environment and installs PyTorch (the CPU build, or the build uv picks
/// for the installed NVIDIA driver) and the beat-this package; the analysis runs the beat_this program from that environment
/// on a file under Library/Analysis. The page cannot pass other commands, paths or arguments. If the GPU build is asked for
/// and PyTorch cannot use a GPU afterwards, the install fails and says so; it never quietly becomes a CPU install, and the
/// analysis uses exactly the processor the install was made for.
///
/// Jobs run in the background; the page polls "beat.job" for the last lines of output.
/// </summary>
public static class BeatThis
{
    static readonly object Gate = new();
    static readonly List<string> Log = new();
    static string state = "idle", kind = "", step = "", output = "";
    static CancellationTokenSource? cts;
    static Process? proc;
    static string? gpuName;
    static bool gpuChecked;

    static readonly Regex InputName = new(@"^Analysis/[A-Za-z0-9 ._-]+\.wav$", RegexOptions.Compiled);
    static readonly HttpClient Http = new(new HttpClientHandler { AllowAutoRedirect = false }) { Timeout = TimeSpan.FromSeconds(120) };

    public static string Dir => Path.Combine(Library.Root, "BeatThis");
    static string EnvDir => Path.Combine(Dir, "env");
    static string Marker => Path.Combine(Dir, "installed.txt");
    static string WeightsMarker => Path.Combine(Dir, "weights.txt");
    static string PythonExe => Path.Combine(EnvDir, OperatingSystem.IsWindows() ? Path.Combine("Scripts", "python.exe") : Path.Combine("bin", "python"));
    static string BeatExe => Path.Combine(EnvDir, OperatingSystem.IsWindows() ? Path.Combine("Scripts", "beat_this.exe") : Path.Combine("bin", "beat_this"));
    static string UvLocal => Path.Combine(Dir, "bin", OperatingSystem.IsWindows() ? "uv.exe" : "uv");

    static Dictionary<string, string> ReadMarker()
    {
        var d = new Dictionary<string, string>();
        if (!File.Exists(Marker)) return d;
        foreach (string line in File.ReadAllLines(Marker))
        {
            int i = line.IndexOf('=');
            if (i > 0) d[line[..i]] = line[(i + 1)..];
        }
        return d;
    }

    static string? FindUv()
    {
        if (File.Exists(UvLocal)) return UvLocal;
        string exe = OperatingSystem.IsWindows() ? "uv.exe" : "uv";
        foreach (string dir in (Environment.GetEnvironmentVariable("PATH") ?? "").Split(Path.PathSeparator, StringSplitOptions.RemoveEmptyEntries))
        {
            try { string f = Path.Combine(dir.Trim('"'), exe); if (File.Exists(f)) return f; } catch (ArgumentException) { }
        }
        return null;
    }

    /// <summary>The name of the first NVIDIA GPU the driver reports, or "" (nvidia-smi is installed with the driver).</summary>
    static string DetectGpu()
    {
        if (gpuChecked) return gpuName ?? "";
        gpuChecked = true;
        gpuName = "";
        try
        {
            var psi = new ProcessStartInfo("nvidia-smi") { RedirectStandardOutput = true, RedirectStandardError = true, UseShellExecute = false, CreateNoWindow = true };
            psi.ArgumentList.Add("--query-gpu=name");
            psi.ArgumentList.Add("--format=csv,noheader");
            using var p = Process.Start(psi);
            if (p != null)
            {
                string first = p.StandardOutput.ReadLine() ?? "";
                if (!p.WaitForExit(5000)) { try { p.Kill(true); } catch (InvalidOperationException) { } }
                else if (p.ExitCode == 0) gpuName = first.Trim();
            }
        }
        catch (Exception) { /* no driver tool: no NVIDIA GPU we can use */ }
        return gpuName ?? "";
    }

    public static object Status()
    {
        var m = ReadMarker();
        string gpu = DetectGpu();
        lock (Gate)
        {
            return new
            {
                installed = m.ContainsKey("variant") && File.Exists(BeatExe),
                variant = m.GetValueOrDefault("variant", ""),
                torch = m.GetValueOrDefault("torch", ""),
                weights = File.Exists(WeightsMarker),
                gpu = new { found = gpu.Length > 0, name = gpu },
                uv = FindUv() != null || OperatingSystem.IsWindows(),
                folder = Dir,
                job = JobNow(),
            };
        }
    }

    public static object Job() { lock (Gate) return JobNow(); }
    static object JobNow() => new { state, kind, step, output, log = Log.Skip(Math.Max(0, Log.Count - 200)).ToArray() };

    static void AddLine(string s, bool replacePrevious = false)
    {
        lock (Gate)
        {
            if (replacePrevious && Log.Count > 0) Log[^1] = s; else Log.Add(s);
            if (Log.Count > 2000) Log.RemoveRange(0, 1000);
        }
    }
    static void SetStep(string s) { lock (Gate) step = s; AddLine("== " + s); }

    public static void Cancel()
    {
        lock (Gate)
        {
            if (state != "running") return;
            cts?.Cancel();
            try { proc?.Kill(true); } catch (Exception) { }
        }
    }

    static void Start(string jobKind, Action<CancellationToken> work)
    {
        CancellationToken token;
        lock (Gate)
        {
            if (state == "running") throw new RefusedException("a Beat This job is already running");
            state = "running"; kind = jobKind; step = ""; output = ""; Log.Clear();
            cts = new CancellationTokenSource();
            token = cts.Token;
        }
        Task.Run(() =>
        {
            string end;
            try { work(token); end = token.IsCancellationRequested ? "cancelled" : "done"; }
            catch (OperationCanceledException) { end = "cancelled"; }
            catch (Exception e) { AddLine("FAILED: " + e.Message); end = token.IsCancellationRequested ? "cancelled" : "failed"; }
            lock (Gate) { state = end; proc = null; }
        });
    }

    // ------------------------------------------------------------------ install
    public static void StartInstall(string variant)
    {
        if (variant != "cpu" && variant != "gpu") throw new RefusedException("the build must be cpu or gpu");
        Start("install", ct => Install(variant, ct));
    }

    static void Install(string variant, CancellationToken ct)
    {
        Directory.CreateDirectory(Dir);
        SetStep("Finding uv, the installer");
        string? uv = FindUv();
        if (uv == null)
        {
            if (!OperatingSystem.IsWindows()) throw new Exception("uv was not found. Install it from https://docs.astral.sh/uv/ and try again.");
            uv = DownloadUv(ct);
        }
        AddLine("uv: " + uv);
        var env = new Dictionary<string, string>
        {
            ["UV_CACHE_DIR"] = Path.Combine(Dir, "cache"),
            ["UV_PYTHON_INSTALL_DIR"] = Path.Combine(Dir, "python"),
            ["UV_PYTHON_PREFERENCE"] = "only-managed",
            ["UV_NO_CONFIG"] = "1",
        };
        if (File.Exists(Marker)) File.Delete(Marker);
        if (Directory.Exists(EnvDir)) Directory.Delete(EnvDir, true);

        SetStep("Making a private Python 3.12 (a download of about 30 MB the first time)");
        Run(uv, new[] { "venv", "--python", "3.12", EnvDir }, env, ct);

        SetStep(variant == "gpu"
            ? "Installing PyTorch for your NVIDIA GPU (a large download, about 2.5 GB, and several minutes)"
            : "Installing PyTorch, CPU build (about 350 MB)");
        Run(uv, new[] { "pip", "install", "--python", PythonExe, "--torch-backend=" + (variant == "gpu" ? "auto" : "cpu"), "torch", "torchaudio" }, env, ct);

        SetStep("Installing Beat This");
        Run(uv, new[] { "pip", "install", "--python", PythonExe, "beat-this", "tqdm", "einops", "soxr", "rotary-embedding-torch" }, env, ct);

        SetStep("Checking the install");
        var seen = new List<string>();
        Run(PythonExe, new[] { "-c", "import torch; print('torch', torch.__version__, 'cuda', torch.cuda.is_available())" }, env, ct, seen);
        string line = seen.LastOrDefault(l => l.StartsWith("torch ")) ?? "";
        if (line.Length == 0) throw new Exception("PyTorch did not start after installing.");
        if (variant == "gpu" && !line.EndsWith("cuda True")) throw new Exception("PyTorch was installed but cannot use a GPU on this computer (" + line + "). Install the CPU build instead.");
        if (!File.Exists(BeatExe)) throw new Exception("the beat_this program was not found after installing.");
        File.WriteAllText(Marker, "variant=" + variant + "\ntorch=" + line + "\n");
        AddLine("Installed: " + line);
    }

    static string DownloadUv(CancellationToken ct)
    {
        string arch = RuntimeInformation.OSArchitecture == Architecture.Arm64 ? "aarch64" : "x86_64";
        string url = $"https://github.com/astral-sh/uv/releases/latest/download/uv-{arch}-pc-windows-msvc.zip";
        SetStep("Downloading uv from github.com/astral-sh/uv (about 20 MB)");
        byte[] zip = GetFollowing(url, 100L * 1024 * 1024, ct);
        string want = Regex.Match(Encoding.UTF8.GetString(GetFollowing(url + ".sha256", 4096, ct)), "[0-9a-fA-F]{64}").Value.ToLowerInvariant();
        string got = Convert.ToHexString(SHA256.HashData(zip)).ToLowerInvariant();
        if (want.Length != 64) throw new Exception("could not read the checksum published with uv, so it was not installed.");
        if (want != got) throw new Exception("the uv download does not match its published checksum, so it was not installed.");
        AddLine("uv checksum matches: " + got);
        using var za = new ZipArchive(new MemoryStream(zip));
        var entry = za.Entries.FirstOrDefault(e => e.Name.Equals("uv.exe", StringComparison.OrdinalIgnoreCase)) ?? throw new Exception("uv.exe is not in the download.");
        Directory.CreateDirectory(Path.GetDirectoryName(UvLocal)!);
        using (var o = new FileStream(UvLocal, FileMode.Create, FileAccess.Write)) entry.Open().CopyTo(o);
        return UvLocal;
    }

    /// <summary>GET over https from GitHub only, following at most five redirects, each of which must also be GitHub.</summary>
    static byte[] GetFollowing(string url, long max, CancellationToken ct)
    {
        for (int hop = 0; hop < 6; hop++)
        {
            var u = new Uri(url);
            bool ok = u.Scheme == "https" && u.IsDefaultPort && (u.Host == "github.com" || u.Host.EndsWith(".githubusercontent.com", StringComparison.OrdinalIgnoreCase));
            if (!ok) throw new RefusedException("that address is not one the program may fetch");
            using var resp = Http.Send(new HttpRequestMessage(HttpMethod.Get, u), HttpCompletionOption.ResponseHeadersRead, ct);
            int status = (int)resp.StatusCode;
            if (status >= 300 && status < 400 && resp.Headers.Location != null)
            {
                url = new Uri(u, resp.Headers.Location).AbsoluteUri;
                continue;
            }
            if (!resp.IsSuccessStatusCode) throw new Exception($"{u.Host} answered {status} {resp.ReasonPhrase}");
            if (resp.Content.Headers.ContentLength > max) throw new Exception("the download is larger than allowed");
            using var ms = new MemoryStream();
            using var body = resp.Content.ReadAsStream(ct);
            var buf = new byte[65536];
            int n;
            while ((n = body.Read(buf, 0, buf.Length)) > 0)
            {
                ms.Write(buf, 0, n);
                if (ms.Length > max) throw new Exception("the download is larger than allowed");
            }
            return ms.ToArray();
        }
        throw new Exception("too many redirects");
    }

    // ------------------------------------------------------------------ analyse
    public static void StartAnalyze(string input, bool allowNet)
    {
        if (!InputName.IsMatch(input) || input.Contains("..")) throw new RefusedException("the input must be a .wav file in the Analysis folder");
        var m = ReadMarker();
        if (!m.ContainsKey("variant") || !File.Exists(BeatExe)) throw new RefusedException("Beat This is not installed yet");
        if (!allowNet && !File.Exists(WeightsMarker)) throw new RefusedException("the first analysis downloads Beat This's model (about 80 MB), and this copy of the program was started with --offline");
        string wav = Library.FullPath(input);
        if (!File.Exists(wav)) throw new RefusedException("that audio file is not there");
        string rel = input[..^4] + ".beats";
        string outFile = Library.FullPath(rel);
        if (File.Exists(outFile)) throw new RefusedException("a beat list with that name already exists");
        string variant = m["variant"];
        Start("analyze", ct =>
        {
            try
            {
                SetStep(File.Exists(WeightsMarker) ? "Finding the beats" : "Finding the beats (the first run downloads the model, about 80 MB)");
                var env = new Dictionary<string, string> { ["TORCH_HOME"] = Path.Combine(Dir, "torch"), ["PYTHONUTF8"] = "1" };
                Run(BeatExe, new[] { wav, "-o", outFile, variant == "gpu" ? "--gpu=0" : "--gpu=-1" }, env, ct);
                if (!File.Exists(outFile)) throw new Exception("Beat This finished but wrote no beat list.");
                File.WriteAllText(WeightsMarker, "ok\n");
                lock (Gate) output = rel;
                AddLine("Wrote " + rel);
            }
            finally { try { File.Delete(wav); } catch (Exception) { } }
        });
    }

    // ------------------------------------------------------------------ running a program
    static void Run(string file, string[] args, Dictionary<string, string> env, CancellationToken ct, List<string>? capture = null)
    {
        ct.ThrowIfCancellationRequested();
        var psi = new ProcessStartInfo(file)
        {
            RedirectStandardOutput = true, RedirectStandardError = true, RedirectStandardInput = true,
            UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = Dir,
            StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8,
        };
        foreach (string a in args) psi.ArgumentList.Add(a);
        psi.Environment.Remove("VIRTUAL_ENV");
        foreach (var kv in env) psi.Environment[kv.Key] = kv.Value;
        AddLine("> " + Path.GetFileName(file) + " " + string.Join(' ', args.Select(a => a.Length > 60 ? "…" + a[^40..] : a)));
        using var p = Process.Start(psi) ?? throw new Exception("could not start " + Path.GetFileName(file));
        lock (Gate) proc = p;
        p.StandardInput.Close();
        using var reg = ct.Register(() => { try { p.Kill(true); } catch (Exception) { } });
        var t1 = Task.Run(() => Pump(p.StandardOutput, capture));
        var t2 = Task.Run(() => Pump(p.StandardError, capture));
        p.WaitForExit();
        Task.WaitAll(t1, t2);
        ct.ThrowIfCancellationRequested();
        if (p.ExitCode != 0) throw new Exception(Path.GetFileName(file) + " stopped with code " + p.ExitCode + ". The last lines above say why.");
    }

    // Progress bars rewrite one line with a carriage return; keep only the latest version of such a line.
    static void Pump(StreamReader r, List<string>? capture)
    {
        var sb = new StringBuilder();
        bool replace = false;
        int c;
        while ((c = r.Read()) >= 0)
        {
            if (c == '\r' || c == '\n')
            {
                if (sb.Length > 0)
                {
                    string s = sb.ToString();
                    AddLine(s, replace);
                    if (capture != null) lock (capture) capture.Add(s);
                    sb.Clear();
                }
                replace = c == '\r';
            }
            else sb.Append((char)c);
        }
        if (sb.Length > 0) { AddLine(sb.ToString(), replace); if (capture != null) lock (capture) capture.Add(sb.ToString()); }
    }
}
