using System.Text.RegularExpressions;

namespace PaperJamz.Host;

/// <summary>
/// The library folder, "Paper Jamz" in Documents like the original program, and the only place the page may write.
/// The page may add files only under Backups, Extracted, Charts, Songs and Analysis (audio for Beat This, deleted by the host afterwards), never overwrite one, and read (not change) files under
/// Songs, Instruments, Extracted and Backups.
/// </summary>
public static class Library
{
    static readonly Regex Allowed = new(@"^(Backups|Extracted|Charts|Songs|Analysis)/[A-Za-z0-9 ._-]+$", RegexOptions.Compiled);
    static readonly Regex Readable = new(@"^(Songs|Instruments|Extracted|Backups|Firmware|Charts|Analysis)/[A-Za-z0-9 ._-]+$", RegexOptions.Compiled);
    static readonly HashSet<string> ReadDirs = new() { "Songs", "Instruments", "Extracted", "Backups", "Firmware", "Charts", "Analysis" };

    /// <summary>The full path of an allowed library path (used by the host's own jobs, not by the page).</summary>
    public static string FullPath(string relative) => Resolve(relative);

    static string Resolve(string relative)
    {
        string full = Path.GetFullPath(Path.Combine(Root, relative.Replace('/', Path.DirectorySeparatorChar)));
        string root = Path.GetFullPath(Root) + Path.DirectorySeparatorChar;
        if (!full.StartsWith(root, StringComparison.OrdinalIgnoreCase)) throw new RefusedException($"path {relative} is not allowed");
        return full;
    }

    public static object[] List(string dir)
    {
        if (!ReadDirs.Contains(dir)) throw new RefusedException($"folder {dir} is not allowed");
        string full = Resolve(dir);
        if (!Directory.Exists(full)) return Array.Empty<object>();
        return Directory.EnumerateFiles(full)
            .Select(f => new FileInfo(f))
            .Where(fi => Readable.IsMatch(dir + "/" + fi.Name))
            .OrderBy(fi => fi.Name, StringComparer.OrdinalIgnoreCase)
            .Select(fi => (object)new { name = fi.Name, size = fi.Length }).ToArray();
    }

    public static byte[] Read(string relative, long offset, int length)
    {
        if (!Readable.IsMatch(relative) || relative.Contains("..")) throw new RefusedException($"path {relative} is not allowed");
        if (length <= 0 || length > 1024 * 1024) throw new RefusedException("length must be 1 to 1048576");
        using var f = new FileStream(Resolve(relative), FileMode.Open, FileAccess.Read, FileShare.ReadWrite);
        if (offset >= f.Length) return Array.Empty<byte>();
        f.Seek(offset, SeekOrigin.Begin);
        var buf = new byte[Math.Min(length, f.Length - offset)];
        int got = 0;
        while (got < buf.Length) { int n = f.Read(buf, got, buf.Length - got); if (n <= 0) break; got += n; }
        return buf[..got];
    }

    public static string Root
    {
        get
        {
            string profile = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
            string preferred = Path.Combine(profile, "Documents", "Paper Jamz");
            if (Directory.Exists(preferred)) return preferred;
            // Documents may be redirected (OneDrive, for example); use that copy if the folder already exists there.
            string redirected = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments), "Paper Jamz");
            return Directory.Exists(redirected) ? redirected : preferred;
        }
    }

    public static void Append(string relative, byte[] data, bool truncate)
    {
        if (!Allowed.IsMatch(relative) || relative.Contains("..")) throw new RefusedException($"path {relative} is not allowed");
        string full = Path.GetFullPath(Path.Combine(Root, relative.Replace('/', Path.DirectorySeparatorChar)));
        string root = Path.GetFullPath(Root) + Path.DirectorySeparatorChar;
        if (!full.StartsWith(root, StringComparison.OrdinalIgnoreCase)) throw new RefusedException($"path {relative} is not allowed");
        if (truncate && File.Exists(full)) throw new RefusedException("file exists; existing files are never overwritten");
        Directory.CreateDirectory(Path.GetDirectoryName(full)!);
        using var f = new FileStream(full, truncate ? FileMode.CreateNew : FileMode.Append, FileAccess.Write);
        f.Write(data, 0, data.Length);
    }
}
