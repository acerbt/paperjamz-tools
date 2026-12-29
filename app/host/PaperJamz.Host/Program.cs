using Photino.NET;
using PaperJamz.Host;
using PaperJamz.Host.Usb;

// Paper Jamz: a thin native window around the page in ../ui. The page does the work; this program only
// answers its calls (see Router.cs) and serves the page's own files to it (see StaticServer.cs).
string root = Path.GetFullPath(AppContext.BaseDirectory);
var router = new Router(UsbBackends.ForThisPlatform());
using var server = new StaticServer(root);
string address = $"http://127.0.0.1:{server.Port}/ui/index.html";
Console.WriteLine($"showing {address}");

var window = new PhotinoWindow()
    .SetTitle("Paper Jamz")
    .SetUseOsDefaultSize(false)
    .SetSize(1000, 700)
    .Center()
    .RegisterWebMessageReceivedHandler((object? sender, string message) =>
    {
        var w = (PhotinoWindow)sender!;
        w.SendWebMessage(router.Handle(message));
    })
    .Load(new Uri(address));

window.WaitForClose();
