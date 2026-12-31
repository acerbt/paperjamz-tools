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
        // The page may write songs and the instrument to a guitar (and nothing else). "dotnet run -- --read-only"
        // turns that off for a session in which nothing must be sent to a unit.
        bool allowWrite = !args.Contains("--read-only");
        // Off unless asked for: lets the page rewrite firmware banks 4 and 5 of a drum unit (and nothing else).
        bool allowFirmware = args.Contains("--allow-firmware-write");
        // "--offline" turns off the one network call (downloading a chart zip the person asked for).
        bool allowNet = !args.Contains("--offline");
        var router = new Router(UsbBackends.ForThisPlatform(), allowWrite, allowFirmware, allowNet);
        if (!allowWrite) Console.WriteLine("READ-ONLY: the page cannot send anything to the unit.");
        else if (allowFirmware) Console.WriteLine("FIRMWARE WRITING IS ON for drum units (banks 4 and 5 only).");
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
