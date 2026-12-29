using System.Text;
using Photino.NET;
using PaperJamz.Host;
using PaperJamz.Host.Usb;

// Paper Jamz: a thin native window around the page in ../ui. The page does the work; this program only
// answers its calls (see Router.cs) and serves the page's own files to it.
string root = Path.GetFullPath(AppContext.BaseDirectory);
var router = new Router(UsbBackends.ForThisPlatform());

var window = new PhotinoWindow()
    .SetTitle("Paper Jamz")
    .SetUseOsDefaultSize(false)
    .SetSize(1000, 700)
    .Center()
    // The page uses ES modules, which a webview will not load from file:// addresses, so its files come through
    // a small custom scheme instead. Only files under this program's folder are served.
    .RegisterCustomSchemeHandler("app", (object sender, string scheme, string url, out string contentType) =>
    {
        string rel = Uri.UnescapeDataString(new Uri(url).AbsolutePath).TrimStart('/');
        string full = Path.GetFullPath(Path.Combine(root, rel));
        if (!full.StartsWith(root, StringComparison.OrdinalIgnoreCase) || !File.Exists(full))
        {
            contentType = "text/plain";
            return new MemoryStream(Encoding.UTF8.GetBytes("not found"));
        }
        contentType = Path.GetExtension(full).ToLowerInvariant() switch
        {
            ".html" => "text/html",
            ".js" => "text/javascript",
            ".css" => "text/css",
            ".json" => "application/json",
            _ => "application/octet-stream",
        };
        return File.OpenRead(full);
    })
    .RegisterWebMessageReceivedHandler((object? sender, string message) =>
    {
        var w = (PhotinoWindow)sender!;
        w.SendWebMessage(router.Handle(message));
    })
    .Load(new Uri("app://localhost/ui/index.html"));

window.WaitForClose();
