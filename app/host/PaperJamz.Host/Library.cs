using System.Text.RegularExpressions;

namespace PaperJamz.Host;

/// <summary>
/// The library folder, "Paper Jamz" in Documents like the original program, and the only place the page may write.
/// For now the page may only add files under Backups and Extracted, and never overwrite one.
/// </summary>
public static class Library
{
    static readonly Regex Allowed = new(@"^Backups/[A-Za-z0-9 ._-]+$", RegexOptions.Compiled);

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
