using System.Net;
using System.Security.Cryptography;
using System.Text.RegularExpressions;

namespace PaperJamz.Host;

/// <summary>
/// The one network call the page may make: fetch a song's chart zip over HTTPS and keep it in the Charts folder of the
/// library. Only the two hosts the old catalog used, only paths of the form /songs/NAME.zip, no query, no redirects
/// followed, at most 50 MB, never overwriting a file, and only if the answer really is a zip (starts with "PK") or a bare song file (starts with "PJS*").
/// Nothing is run or opened here. Every outcome, including every failure, is returned to the page to show to the person.
/// </summary>
public static class Net
{
    // The old bucket's name has dots, so the "bucket.s3.amazonaws.com" form fails the certificate check; the path form
    // (s3.amazonaws.com/<bucket>/..., or a regional s3.<region>.amazonaws.com) is what works. Certificates are always checked.
    const string Cdn = "cdn.paperjamzpro.com";
    static readonly Regex S3Host = new(@"^s3([.-][a-z0-9-]+)?\.amazonaws\.com$", RegexOptions.Compiled | RegexOptions.IgnoreCase);
    static readonly Regex PathCdn = new(@"^/songs/[A-Za-z0-9_.-]+\.zip$", RegexOptions.Compiled);
    static readonly Regex PathS3 = new(@"^/wowwee\.pjp\.assets/songs/[A-Za-z0-9_.-]+\.zip$", RegexOptions.Compiled);
    const long MaxBytes = 50L * 1024 * 1024;
    static readonly HttpClient Http = new(new HttpClientHandler { AllowAutoRedirect = false }) { Timeout = TimeSpan.FromSeconds(60) };

    public static object Download(string url, string dest)
    {
        if (!Uri.TryCreate(url, UriKind.Absolute, out var u) || u.Scheme != "https" || !u.IsDefaultPort
            || u.Query.Length > 0 || u.Fragment.Length > 0
            || !((u.Host.Equals(Cdn, StringComparison.OrdinalIgnoreCase) && PathCdn.IsMatch(u.AbsolutePath)) || (S3Host.IsMatch(u.Host) && PathS3.IsMatch(u.AbsolutePath))))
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
                string loc = resp.Headers.Location != null && resp.Headers.Location.IsAbsoluteUri ? resp.Headers.Location.AbsoluteUri : "";
                return new { ok = false, status, error = status >= 300 && status < 400 ? $"redirected{(where.Length > 0 ? " to " + where : "")} (not followed here)" : resp.ReasonPhrase ?? "", location = loc };
            }
            long? len = resp.Content.Headers.ContentLength;
            if (len > MaxBytes) return new { ok = false, status, error = $"the file is {len} bytes, over the {MaxBytes} byte limit", location = "" };
            using var ms = new MemoryStream();
            using (var body = resp.Content.ReadAsStream())
            {
                var buf = new byte[65536];
                int n;
                while ((n = body.Read(buf, 0, buf.Length)) > 0)
                {
                    ms.Write(buf, 0, n);
                    if (ms.Length > MaxBytes) return new { ok = false, status, error = $"the answer is over the {MaxBytes} byte limit", location = "" };
                }
            }
            byte[] data = ms.ToArray();
            // A zip ("PK"), or a bare song file ("PJS*") which the server sometimes sends under the .zip name.
            bool zip = data.Length >= 22 && data[0] == (byte)'P' && data[1] == (byte)'K';
            bool bare = data.Length >= 20 && data[0] == (byte)'P' && data[1] == (byte)'J' && data[2] == (byte)'S' && data[3] == (byte)'*';
            if (!zip && !bare)
                return new { ok = false, status, error = $"the answer ({data.Length} bytes) is neither a zip file nor a song file, so it was not saved", location = "" };
            Library.Append(dest, data, true);
            return new { ok = true, status, size = data.Length, sha256 = Convert.ToHexString(SHA256.HashData(data)).ToLowerInvariant(), saved = dest };
        }
        catch (HttpRequestException e) { return new { ok = false, status = 0, error = "could not connect: " + (e.InnerException?.Message ?? e.Message), location = "" }; }
        catch (TaskCanceledException) { return new { ok = false, status = 0, error = "timed out after 60 seconds", location = "" }; }
    }
}
