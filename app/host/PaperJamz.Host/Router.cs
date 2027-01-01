using System.Text.Json;
using PaperJamz.Host.Usb;

namespace PaperJamz.Host;

/// <summary>
/// The page asks, the host does. One JSON message in ({id, method, params}), one out ({id, result} or {id, error}).
/// The calls and their limits match core/fake-host.js, which the tests exercise. Unless the program was started with
/// --read-only, the host refuses anything that could write to a unit: only the read and mode-change requests the
/// original app uses are allowed. Unless the program is started with --read-only, usb.download (DFU DNLOAD) also works, and only for the guitar and
/// only for blocks 0x50..0x7FF: boot code, the unit's identification, the firmware banks and the information block
/// (everything below 0x50000) can never be written through this host.
/// </summary>
public sealed class Router
{
    // UPLOAD 2, GETSTATUS 3, GETSTATE 5  /  DETACH 0, CLRSTATUS 4, ABORT 6.  DNLOAD (1) is deliberately absent.
    static readonly HashSet<int> In = new() { 2, 3, 5 };
    static readonly HashSet<int> Out = new() { 0, 4, 6 };

    readonly IUsbBackend usb;
    readonly bool allowWrite;
    readonly bool allowFirmware;
    readonly bool allowNet;
    readonly Dictionary<int, IUsbDevice> open = new();
    readonly Dictionary<int, int> pids = new();
    int nextHandle = 1;

    public Router(IUsbBackend usb, bool allowWrite = true, bool allowFirmware = false, bool allowNet = true) { this.usb = usb; this.allowWrite = allowWrite; this.allowFirmware = allowFirmware && allowWrite; this.allowNet = allowNet; }

    public string Handle(string message)
    {
        int id = 0;
        try
        {
            using var doc = JsonDocument.Parse(message);
            var root = doc.RootElement;
            id = root.GetProperty("id").GetInt32();
            string method = root.GetProperty("method").GetString() ?? "";
            var p = root.TryGetProperty("params", out var pp) ? pp : default;
            return Reply(id, Dispatch(method, p));
        }
        catch (UsbException e) { return Error(id, "UsbError", e.Message); }
        catch (RefusedException e) { return Error(id, "RefusedError", e.Message); }
        catch (Exception e) { return Error(id, "Error", e.Message); }
    }

    object? Dispatch(string method, JsonElement p)
    {
        switch (method)
        {
            case "host.info":
                return new { platform = OperatingSystem.IsWindows() ? "windows" : OperatingSystem.IsMacOS() ? "mac" : "other", version = "0", writeEnabled = allowWrite, firmwareWrite = allowFirmware, networkEnabled = allowNet };
            case "usb.list":
                return usb.List().Select(u => new { vid = u.Vid, pid = u.Pid, name = u.Name }).ToArray();
            case "usb.open":
            {
                int pid = p.GetProperty("pid").GetInt32();
                var dev = usb.Open(p.GetProperty("vid").GetInt32(), pid);
                int h = nextHandle++;
                open[h] = dev;
                pids[h] = pid;
                return new { handle = h };
            }
            case "usb.controlIn":
            {
                int request = p.GetProperty("request").GetInt32(), length = p.GetProperty("length").GetInt32();
                if (!In.Contains(request)) throw new RefusedException($"request {request} is not allowed");
                if (length < 0 || length > 4096) throw new RefusedException("length above 4096");
                var data = Device(p).ControlIn((byte)request, (ushort)p.GetProperty("value").GetInt32(), (ushort)length);
                return Convert.ToBase64String(data);
            }
            case "usb.controlOut":
            {
                int request = p.GetProperty("request").GetInt32();
                if (!Out.Contains(request)) throw new RefusedException($"request {request} is not allowed");
                Device(p).ControlOut((byte)request, (ushort)p.GetProperty("value").GetInt32());
                return null;
            }
            case "usb.download":
            {
                if (!allowWrite) throw new RefusedException("this copy of the program was started read-only");
                int h = p.GetProperty("handle").GetInt32();
                int block = p.GetProperty("block").GetInt32();
                byte[] data = Convert.FromBase64String(p.GetProperty("b64").GetString() ?? "");
                if (data.Length > 4096) throw new RefusedException("more than 4096 bytes in one block");
                if (!pids.TryGetValue(h, out int pid)) throw new RefusedException("no such handle");
                bool inRange;
                if (pid == 0x000C && allowFirmware)
                {
                    // Drum firmware banks 4 and 5 only (0x20000 to 0x3FFFF); the empty closing block may sit just past a bank.
                    inRange = block >= 0x20 && block <= 0x40 && (data.Length == 0 || block < 0x40);
                }
                else
                {
                    if (pid != 0x000B) throw new RefusedException("writing is only enabled for the guitar");
                    inRange = block >= 0x50 && block <= 0x800 && (data.Length == 0 || block < 0x800);
                }
                if (!inRange) throw new RefusedException($"block {block} is outside the part of the flash that may be written");
                Device(p).Download((ushort)block, data);
                return null;
            }
            case "fs.root":
                return new { path = Library.Root };
            case "fs.list":
                return Library.List(p.GetProperty("dir").GetString() ?? "");
            case "fs.read":
                return Convert.ToBase64String(Library.Read(p.GetProperty("path").GetString() ?? "",
                    p.TryGetProperty("offset", out var off) ? off.GetInt64() : 0, p.GetProperty("length").GetInt32()));
            case "fs.append":
            {
                byte[] data = Convert.FromBase64String(p.GetProperty("b64").GetString() ?? "");
                Library.Append(p.GetProperty("path").GetString() ?? "", data, p.GetProperty("truncate").GetBoolean());
                return null;
            }
            case "net.download":
                if (!allowNet) throw new RefusedException("this copy of the program was started with --offline");
                return Net.Download(p.GetProperty("url").GetString() ?? "", p.GetProperty("dest").GetString() ?? "");
            case "beat.status":
                return BeatThis.Status();
            case "beat.install":
                if (!allowNet) throw new RefusedException("this copy of the program was started with --offline");
                BeatThis.StartInstall(p.GetProperty("variant").GetString() ?? "");
                return new { started = true };
            case "beat.analyze":
                BeatThis.StartAnalyze(p.GetProperty("input").GetString() ?? "", allowNet);
                return new { started = true };
            case "beat.job":
                return BeatThis.Job();
            case "beat.cancel":
                BeatThis.Cancel();
                return null;
            case "usb.close":
            {
                int h = p.GetProperty("handle").GetInt32();
                pids.Remove(h);
                if (open.Remove(h, out var dev)) dev.Dispose();
                return null;
            }
            default:
                throw new RefusedException($"unknown host call {method}");
        }
    }

    IUsbDevice Device(JsonElement p)
    {
        int h = p.GetProperty("handle").GetInt32();
        return open.TryGetValue(h, out var d) ? d : throw new UsbException("no such handle");
    }

    static string Reply(int id, object? result) => JsonSerializer.Serialize(new { id, result });
    static string Error(int id, string name, string message) => JsonSerializer.Serialize(new { id, error = new { name, message } });
}

/// <summary>The page asked for something the host never does (a download, a path outside Backups, an unknown call).</summary>
public sealed class RefusedException : Exception
{
    public RefusedException(string message) : base(message) { }
}
