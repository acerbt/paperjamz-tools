namespace PaperJamz.Host.Usb;

/// <summary>One open unit. The DFU class requests the original app uses, plus Download, which the router only passes on
/// unless the program was started with --read-only.</summary>
public interface IUsbDevice : IDisposable
{
    /// <summary>Device to host class request (bmRequestType 0xA1, wIndex 0).</summary>
    byte[] ControlIn(byte request, ushort value, ushort length);

    /// <summary>Host to device class request with no data (bmRequestType 0x21, wIndex 0).</summary>
    void ControlOut(byte request, ushort value);

    /// <summary>DFU_DNLOAD (bmRequestType 0x21, request 1, wValue = block number, wIndex 0) with up to 4096 bytes of data;
    /// an empty array is the zero-length transfer that ends a download.</summary>
    void Download(ushort block, byte[] data);
}

public sealed record UsbInfo(int Vid, int Pid, string Name, string Path);

public interface IUsbBackend
{
    IReadOnlyList<UsbInfo> List();

    /// <summary>Opens the first unit with this vendor and product id (looked up again on every call: units re-enumerate).</summary>
    IUsbDevice Open(int vid, int pid);
}

/// <summary>Anything that goes wrong talking to the unit. The page sees it as name "UsbError".</summary>
public sealed class UsbException : Exception
{
    public UsbException(string message) : base(message) { }
}

public static class UsbBackends
{
    public const int Vendor = 0x1A88;

    public static string NameFor(int pid) => pid switch
    {
        0x000A => "Paper Jamz Pro microphone",
        0x000B => "Paper Jamz Pro guitar",
        0x000C => "Paper Jamz Pro drums",
        _ => "Paper Jamz Pro unit",
    };

    public static IUsbBackend ForThisPlatform() =>
        OperatingSystem.IsWindows() ? new WinUsbBackend() : new NoUsbBackend();
}

/// <summary>Placeholder until the Mac backend exists (IOKit or libusb).</summary>
public sealed class NoUsbBackend : IUsbBackend
{
    public IReadOnlyList<UsbInfo> List() => Array.Empty<UsbInfo>();
    public IUsbDevice Open(int vid, int pid) =>
        throw new UsbException("USB access is not written for this operating system yet.");
}
