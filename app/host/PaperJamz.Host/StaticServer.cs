using System.Net;
using System.Net.Sockets;
using System.Text;

namespace PaperJamz.Host;

/// <summary>
/// Serves the page's own files (ui/ and core/ next to the program) to the window over loopback HTTP, because a
/// webview will not load JavaScript modules from file:// addresses. It listens on 127.0.0.1 only, serves read-only
/// files with a few known extensions, and has no connection to the device calls: those go through the window's
/// own message channel (Router), never over HTTP.
/// </summary>
public sealed class StaticServer : IDisposable
{
    readonly TcpListener listener;
    readonly string root;
    readonly CancellationTokenSource stop = new();
    public int Port { get; }

    public StaticServer(string root)
    {
        this.root = Path.GetFullPath(root).TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar;
        listener = new TcpListener(IPAddress.Loopback, 0);
        listener.Start();
        Port = ((IPEndPoint)listener.LocalEndpoint).Port;
        _ = Task.Run(AcceptLoop);
    }

    async Task AcceptLoop()
    {
        while (!stop.IsCancellationRequested)
        {
            TcpClient client;
            try { client = await listener.AcceptTcpClientAsync(stop.Token); }
            catch { break; }
            _ = Task.Run(() => Serve(client));
        }
    }

    async Task Serve(TcpClient client)
    {
        using var _ = client;
        try
        {
            client.ReceiveTimeout = client.SendTimeout = 5000;
            using var stream = client.GetStream();

            var head = new StringBuilder();
            var buf = new byte[2048];
            while (!head.ToString().Contains("\r\n\r\n") && head.Length < 16384)
            {
                int n = await stream.ReadAsync(buf);
                if (n <= 0) return;
                head.Append(Encoding.ASCII.GetString(buf, 0, n));
            }

            string[] first = head.ToString().Split("\r\n")[0].Split(' ');
            if (first.Length < 2) { await Send(stream, 400, "text/plain", "bad request", false); return; }
            bool headOnly = first[0] == "HEAD";
            if (first[0] != "GET" && !headOnly) { await Send(stream, 405, "text/plain", "method not allowed", false); return; }

            string path = first[1];
            int q = path.IndexOfAny(new[] { '?', '#' });
            if (q >= 0) path = path[..q];
            string rel = Uri.UnescapeDataString(path).TrimStart('/').Replace('/', Path.DirectorySeparatorChar);
            if (rel == "") rel = Path.Combine("ui", "index.html");
            string full = Path.GetFullPath(Path.Combine(root, rel));

            bool inside = full.StartsWith(root, StringComparison.OrdinalIgnoreCase);
            string below = inside ? full[root.Length..] : "";
            bool allowedDir = below.StartsWith("ui" + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase)
                           || below.StartsWith("core" + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase);
            string? type = Path.GetExtension(full).ToLowerInvariant() switch
            {
                ".html" => "text/html; charset=utf-8",
                ".js" => "text/javascript; charset=utf-8",
                ".css" => "text/css; charset=utf-8",
                ".json" => "application/json; charset=utf-8",
                _ => null,
            };
            Console.WriteLine($"page request: {path} -> {(allowedDir && type != null && File.Exists(full) ? "ok" : "not found")}");
            if (!allowedDir || type == null || !File.Exists(full)) { await Send(stream, 404, "text/plain", "not found", headOnly); return; }

            await Send(stream, 200, type, await File.ReadAllBytesAsync(full), headOnly);
        }
        catch { /* a dropped connection is not worth reporting */ }
    }

    static Task Send(Stream s, int code, string type, string body, bool headOnly) => Send(s, code, type, Encoding.UTF8.GetBytes(body), headOnly);

    static async Task Send(Stream s, int code, string type, byte[] body, bool headOnly)
    {
        string reason = code switch { 200 => "OK", 400 => "Bad Request", 404 => "Not Found", 405 => "Method Not Allowed", _ => "Error" };
        string head = $"HTTP/1.1 {code} {reason}\r\nContent-Type: {type}\r\nContent-Length: {body.Length}\r\nCache-Control: no-store\r\nConnection: close\r\n\r\n";
        await s.WriteAsync(Encoding.ASCII.GetBytes(head));
        if (!headOnly) await s.WriteAsync(body);
        await s.FlushAsync();
    }

    public void Dispose()
    {
        stop.Cancel();
        listener.Stop();
    }
}
