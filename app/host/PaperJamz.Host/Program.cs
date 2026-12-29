using Photino.NET;
using PaperJamz.Host;
using PaperJamz.Host.Usb;

// Paper Jamz: a thin native window around the page in ../ui. The page does the work; this program only
// answers its calls (see Router.cs) and serves the page's own files to it (see StaticServer.cs).
static class Program
{
    // Windows needs the window's thread to be single-threaded-apartment, or the webview does not start
    // (the window appears empty). Top-level statements cannot carry this attribute, hence an explicit Main.
    [STAThread]
    static void Main(string[] args)
    {
        string root = Path.GetFullPath(AppContext.BaseDirectory);
        // Writing to the unit is off unless this flag is given: "dotnet run -- --allow-write". Even then the page must
        // show a fresh backup and ask for a typed confirmation before it sends anything.
        bool allowWrite = args.Contains("--allow-write");
        var router = new Router(UsbBackends.ForThisPlatform(), allowWrite);
        if (allowWrite) Console.WriteLine("WRITE ACCESS IS ON: the page may write songs and the instrument to the guitar after you confirm in the page.");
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
            });

        // "dotnet run -- --hello" shows a fixed page with no file server: it tells apart "the webview does not work
        // here" from "the page did not load".
        if (args.Contains("--hello"))
        {
            Console.WriteLine("hello mode: showing a fixed page");
            window.LoadRawString("<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\"><title>Hello</title></head><body><h1>Hello from Paper Jamz</h1><p>If you can read this, the window can show pages.</p></body></html>");
        }
        else
        {
            window.Load(new Uri(address));
        }

        window.WaitForClose();
    }
}
