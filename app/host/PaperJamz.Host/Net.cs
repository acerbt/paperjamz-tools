using System.Net;
using System.Security.Cryptography;
using System.Text.RegularExpressions;

namespace PaperJamz.Host;

/// <summary>
/// The one network call the page may make: fetch a song's chart zip over HTTPS and keep it in the Charts folder of the
/// library. Only the two hosts the old catalog used, only paths of the form /songs/NAME.zip, no query, no redirects
/// followed, at most 50 MB, never overwriting a file, and only if the answer really is a zip (starts with "PK").
/// Nothing is run or opened here. Every outcome, including every failure, is returned to the page to show to the person.
/// </summary>
public static class Net
{
    static readonly HashSet<string> Hosts = new(StringComparer.OrdinalIgnoreCase)
    {
        "wowwee.pjp.assets.s3.amazonaws.com", "cdn.paperjamzpro.com",
    };
    static readonly Regex PathOk = new(@"^/songs/[A-Za-z0-9_.-]+\.zip$", RegexOptions.Compiled);
    const long MaxBytes = 50L * 1024 * 1024;
    static readonly HttpClient Http = new(new HttpClientHandler { AllowAutoRedirect = false }) { Timeout = TimeSpan.FromSeconds(60) };

    public static object Download(string url, string dest)
    {
        if (!Uri.TryCreate(url, UriKind.Absolute, out var u) || u.Scheme != "https" || !Hosts.Contains(u.Host) || !u.IsDefaultPort
            || u.Query.Length > 0 || u.Fragment.Length > 0 || !PathOk.IsMatch(u.AbsolutePath))
            throw new RefusedException("that address is not one the program may fetch");
        string name = u.AbsolutePath[(u.AbsolutePath.LastIndexOf('/') + 1)..];
        if (dest != "Charts/" + name) throw new RefusedException("the file must be saved in the Charts folder under the name in the address");
        try
        {
            using var req = new HttpRequestMessage(HttpMethod.Get, u);
            using var resp = Http.Send(req, HttpCompletionOption.ResponseHeadersRead);
            int status = (int)resp.StatusCode;
            if (!resp.IsSuccessStatusCode)
            {
                string where = resp.Headers.Location?.Host ?? "";
                return new { ok = false, status, error = status >= 300 && status < 400 ? $"redirected{(where.Length > 0 ? " to " + where : "")} (not followed)" : resp.ReasonPhrase ?? "" };
            }
            long? len = resp.Content.Headers.ContentLength;
            if (len > MaxBytes) return new { ok = false, status, error = $"the file is {len} bytes, over the {MaxBytes} byte limit" };
            using var ms = new MemoryStream();
            using (var body = resp.Content.ReadAsStream())
            {
                var buf = new byte[65536];
                int n;
                while ((n = body.Read(buf, 0, buf.Length)) > 0)
                {
                    ms.Write(buf, 0, n);
                    if (ms.Length > MaxBytes) return new { ok = false, status, error = $"the answer is over the {MaxBytes} byte limit" };
                }
            }
            byte[] data = ms.ToArray();
            if (data.Length < 22 || data[0] != (byte)'P' || data[1] != (byte)'K')
                return new { ok = false, status, error = $"the answer ({data.Length} bytes) is not a zip file, so it was not saved" };
            Library.Append(dest, data, true);
            return new { ok = true, status, size = data.Length, sha256 = Convert.ToHexString(SHA256.HashData(data)).ToLowerInvariant(), saved = dest };
        }
        catch (HttpRequestException e) { return new { ok = false, status = 0, error = "could not connect: " + (e.InnerException?.Message ?? e.Message) }; }
        catch (TaskCanceledException) { return new { ok = false, status = 0, error = "timed out after 60 seconds" }; }
    }
}
