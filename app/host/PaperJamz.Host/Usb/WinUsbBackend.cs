using System.Runtime.InteropServices;
using Microsoft.Win32.SafeHandles;

namespace PaperJamz.Host.Usb;

/// <summary>
/// Windows: the unit is bound to WinUSB by the vendor's INF (pjprodfu.inf), which publishes the device interface
/// GUID below. This talks to it with winusb.dll directly, the way the original program does.
/// WinUSB lets one program use the unit at a time: the original app must be closed.
/// </summary>
public sealed class WinUsbBackend : IUsbBackend
{
    static readonly Guid InterfaceGuid = new("C79EE065-10A4-48fd-BE40-2D1617CDDBBF");

    public IReadOnlyList<UsbInfo> List()
    {
        var found = new List<UsbInfo>();
        var guid = InterfaceGuid;
        IntPtr set = SetupDiGetClassDevsW(ref guid, null, IntPtr.Zero, DIGCF_PRESENT | DIGCF_DEVICEINTERFACE);
        if (set == INVALID) return found;
        try
        {
            for (uint i = 0; ; i++)
            {
                var data = new SpDeviceInterfaceData { cbSize = Marshal.SizeOf<SpDeviceInterfaceData>() };
                if (!SetupDiEnumDeviceInterfaces(set, IntPtr.Zero, ref guid, i, ref data)) break;

                SetupDiGetDeviceInterfaceDetailW(set, ref data, IntPtr.Zero, 0, out uint needed, IntPtr.Zero);
                IntPtr buf = Marshal.AllocHGlobal((int)needed);
                try
                {
                    // SP_DEVICE_INTERFACE_DETAIL_DATA_W: a DWORD cbSize (8 on 64-bit, 6 on 32-bit), then the path.
                    Marshal.WriteInt32(buf, IntPtr.Size == 8 ? 8 : 6);
                    if (!SetupDiGetDeviceInterfaceDetailW(set, ref data, buf, needed, out _, IntPtr.Zero)) continue;
                    string path = Marshal.PtrToStringUni(buf + 4) ?? "";
                    if (TryIds(path, out int vid, out int pid) && vid == UsbBackends.Vendor)
                        found.Add(new UsbInfo(vid, pid, UsbBackends.NameFor(pid), path));
                }
                finally { Marshal.FreeHGlobal(buf); }
            }
        }
        finally { SetupDiDestroyDeviceInfoList(set); }
        return found;
    }

    public IUsbDevice Open(int vid, int pid)
    {
        var info = List().FirstOrDefault(u => u.Vid == vid && u.Pid == pid)
            ?? throw new UsbException("No Paper Jamz unit is connected, or its driver is not installed.");

        SafeFileHandle file = CreateFileW(info.Path, GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE,
            IntPtr.Zero, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL | FILE_FLAG_OVERLAPPED, IntPtr.Zero);
        if (file.IsInvalid)
        {
            int err = Marshal.GetLastWin32Error();
            throw new UsbException(err is 5 or 32
                ? "The unit is in use by another program. Close the original Paper Jamz Pro program and try again."
                : $"Could not open the unit (Windows error {err}).");
        }
        if (!WinUsb_Initialize(file, out IntPtr iface))
        {
            int err = Marshal.GetLastWin32Error();
            file.Dispose();
            throw new UsbException($"WinUSB could not start on the unit (Windows error {err}). Is the Paper Jamz driver installed?");
        }
        uint timeoutMs = 3000;
        WinUsb_SetPipePolicy(iface, 0, PIPE_TRANSFER_TIMEOUT, 4, ref timeoutMs);
        return new Device(file, iface);
    }

    // "\\?\usb#vid_1a88&pid_000b#..." -> ids
    static bool TryIds(string path, out int vid, out int pid)
    {
        vid = pid = 0;
        string p = path.ToLowerInvariant();
        int v = p.IndexOf("vid_", StringComparison.Ordinal), q = p.IndexOf("pid_", StringComparison.Ordinal);
        if (v < 0 || q < 0 || v + 8 > p.Length || q + 8 > p.Length) return false;
        return int.TryParse(p.AsSpan(v + 4, 4), System.Globalization.NumberStyles.HexNumber, null, out vid)
            && int.TryParse(p.AsSpan(q + 4, 4), System.Globalization.NumberStyles.HexNumber, null, out pid);
    }

    sealed class Device : IUsbDevice
    {
        readonly SafeFileHandle file;
        IntPtr iface;
        public Device(SafeFileHandle file, IntPtr iface) { this.file = file; this.iface = iface; }

        public byte[] ControlIn(byte request, ushort value, ushort length)
        {
            var setup = new SetupPacket { RequestType = 0xA1, Request = request, Value = value, Index = 0, Length = length };
            var buf = new byte[length];
            if (!WinUsb_ControlTransfer(iface, setup, buf, length, out uint got, IntPtr.Zero))
                throw new UsbException($"Transfer failed (Windows error {Marshal.GetLastWin32Error()}).");
            return got == length ? buf : buf[..(int)got];
        }

        public void ControlOut(byte request, ushort value)
        {
            var setup = new SetupPacket { RequestType = 0x21, Request = request, Value = value, Index = 0, Length = 0 };
            if (!WinUsb_ControlTransfer(iface, setup, Array.Empty<byte>(), 0, out _, IntPtr.Zero))
                throw new UsbException($"Transfer failed (Windows error {Marshal.GetLastWin32Error()}).");
        }

        public void Download(ushort block, byte[] data)
        {
            var setup = new SetupPacket { RequestType = 0x21, Request = 1, Value = block, Index = 0, Length = (ushort)data.Length };
            if (!WinUsb_ControlTransfer(iface, setup, data, (uint)data.Length, out _, IntPtr.Zero))
                throw new UsbException($"Transfer failed (Windows error {Marshal.GetLastWin32Error()}).");
        }

        public void Dispose()
        {
            if (iface != IntPtr.Zero) { WinUsb_Free(iface); iface = IntPtr.Zero; }
            file.Dispose();
        }
    }

    // ---- native -----------------------------------------------------------------------------------------------
    static readonly IntPtr INVALID = new(-1);
    const uint DIGCF_PRESENT = 0x2, DIGCF_DEVICEINTERFACE = 0x10;
    const uint GENERIC_READ = 0x80000000, GENERIC_WRITE = 0x40000000, FILE_SHARE_READ = 1, FILE_SHARE_WRITE = 2;
    const uint OPEN_EXISTING = 3, FILE_ATTRIBUTE_NORMAL = 0x80, FILE_FLAG_OVERLAPPED = 0x40000000;
    const uint PIPE_TRANSFER_TIMEOUT = 0x03;

    [StructLayout(LayoutKind.Sequential)]
    struct SpDeviceInterfaceData { public int cbSize; public Guid InterfaceClassGuid; public int Flags; public UIntPtr Reserved; }

    [StructLayout(LayoutKind.Sequential, Pack = 1)]
    struct SetupPacket { public byte RequestType; public byte Request; public ushort Value; public ushort Index; public ushort Length; }

    [DllImport("setupapi.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    static extern IntPtr SetupDiGetClassDevsW(ref Guid classGuid, string? enumerator, IntPtr hwnd, uint flags);
    [DllImport("setupapi.dll", SetLastError = true)]
    static extern bool SetupDiEnumDeviceInterfaces(IntPtr set, IntPtr devInfo, ref Guid guid, uint index, ref SpDeviceInterfaceData data);
    [DllImport("setupapi.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    static extern bool SetupDiGetDeviceInterfaceDetailW(IntPtr set, ref SpDeviceInterfaceData data, IntPtr detail, uint size, out uint required, IntPtr devInfoData);
    [DllImport("setupapi.dll", SetLastError = true)]
    static extern bool SetupDiDestroyDeviceInfoList(IntPtr set);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    static extern SafeFileHandle CreateFileW(string name, uint access, uint share, IntPtr security, uint disposition, uint flags, IntPtr template);
    [DllImport("winusb.dll", SetLastError = true)]
    static extern bool WinUsb_Initialize(SafeFileHandle file, out IntPtr iface);
    [DllImport("winusb.dll", SetLastError = true)]
    static extern bool WinUsb_Free(IntPtr iface);
    [DllImport("winusb.dll", SetLastError = true)]
    static extern bool WinUsb_ControlTransfer(IntPtr iface, SetupPacket setup, byte[] buffer, uint length, out uint transferred, IntPtr overlapped);
    [DllImport("winusb.dll", SetLastError = true)]
    static extern bool WinUsb_SetPipePolicy(IntPtr iface, byte pipe, uint policy, uint length, ref uint value);
}
