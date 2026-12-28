# This disposable test only labels its own synthetic file. The worker gets a
# distinct restricted process token and an allowlisted environment.
param([Parameter(Mandatory=$true)][string]$Python)
$ErrorActionPreference = 'Stop'
Add-Type -TypeDefinition @'
using System;
using System.Text;
using System.ComponentModel;
using System.Runtime.InteropServices;

public static class W10Isolation {
    [StructLayout(LayoutKind.Sequential)]
    struct Startup {
        public Int32 cb;
        IntPtr reserved, desktop, title;
        Int32 x, y, width, height, cx, cy, fill, flags;
        Int16 show, reservedSize;
        IntPtr reserved2, stdin, stdout, stderr;
    }
    [StructLayout(LayoutKind.Sequential)]
    struct Child { public IntPtr process, thread; public Int32 pid, tid; }
    [StructLayout(LayoutKind.Sequential)]
    struct Label { public IntPtr sid; public Int32 attributes; }
    [DllImport("kernel32.dll")] static extern IntPtr GetCurrentProcess();
    [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr handle);
    [DllImport("kernel32.dll")] static extern IntPtr LocalFree(IntPtr value);
    [DllImport("kernel32.dll", SetLastError=true)] static extern uint WaitForSingleObject(IntPtr handle, uint millis);
    [DllImport("kernel32.dll", SetLastError=true)] static extern bool TerminateProcess(IntPtr handle, int code);
    [DllImport("kernel32.dll", SetLastError=true)] static extern bool GetExitCodeProcess(IntPtr handle, out int code);
    [DllImport("advapi32.dll", SetLastError=true)]
    static extern bool OpenProcessToken(IntPtr process, Int32 desired, out IntPtr token);
    [DllImport("advapi32.dll", SetLastError=true)]
    static extern bool CreateRestrictedToken(IntPtr token, Int32 flags, Int32 disable, IntPtr disabled,
        Int32 delete, IntPtr deleted, Int32 restrict, IntPtr restricted, out IntPtr result);
    [DllImport("advapi32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    static extern bool ConvertStringSidToSid(string sid, out IntPtr result);
    [DllImport("advapi32.dll")] static extern int GetLengthSid(IntPtr sid);
    [DllImport("advapi32.dll", SetLastError=true)]
    static extern bool SetTokenInformation(IntPtr token, int kind, ref Label label, int length);
    [DllImport("advapi32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    static extern bool CreateProcessAsUser(IntPtr token, string exe, StringBuilder command, IntPtr ps, IntPtr ts,
        bool inherit, uint options, IntPtr env, string cwd, ref Startup startup, out Child child);
    [DllImport("advapi32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    static extern bool ConvertStringSecurityDescriptorToSecurityDescriptor(string text, int revision,
        out IntPtr descriptor, IntPtr size);
    [DllImport("advapi32.dll", SetLastError=true)]
    static extern bool GetSecurityDescriptorSacl(IntPtr descriptor, out bool present, out IntPtr acl,
        out bool defaulted);
    [DllImport("advapi32.dll", CharSet=CharSet.Unicode)]
    static extern int SetNamedSecurityInfo(string path, int type, uint fields, IntPtr owner, IntPtr group,
        IntPtr dacl, IntPtr sacl);

    static void Require(bool who, string operation) {
        if (!who) throw new Win32Exception(Marshal.GetLastWin32Error(), operation);
    }

    public static void Protect(string file) {
        IntPtr descriptor, acl;
        bool present, defaulted;
        Require(ConvertStringSecurityDescriptorToSecurityDescriptor("S:(ML;;NRNW;;;ME)", 1,
            out descriptor, IntPtr.Zero), "Convert security descriptor");
        try {
            Require(GetSecurityDescriptorSacl(descriptor, out present, out acl, out defaulted),
                "Read mandatory label");
            int error = SetNamedSecurityInfo(file, 1, 16, IntPtr.Zero, IntPtr.Zero, IntPtr.Zero, acl);
            if (error != 0) throw new Win32Exception(error, "Set synthetic no-read-up label");
        } finally { LocalFree(descriptor); }
    }

    public static int Worker(string exe, string cmd, string cwd) {
        IntPtr original, restricted = IntPtr.Zero, sid = IntPtr.Zero, environment = IntPtr.Zero;
        Require(OpenProcessToken(GetCurrentProcess(), 0x01ab, out original), "Open current token");
        try {
            Require(CreateRestrictedToken(original, 1, 0, IntPtr.Zero, 0, IntPtr.Zero, 0, IntPtr.Zero,
                out restricted), "Create an unprivileged restricted worker token");
            Require(ConvertStringSidToSid("S-1-16-4096", out sid), "Create low-integrity SID");
            var label = new Label { sid = sid, attributes = 0x20 };
            Require(SetTokenInformation(restricted, 25, ref label, Marshal.SizeOf(label) + GetLengthSid(sid)),
                "Lower restricted worker integrity");
            var startup = new Startup();
            startup.cb = Marshal.SizeOf(startup);
            Child child;
            string root = Environment.GetEnvironmentVariable("SystemRoot");
            environment = Marshal.StringToHGlobalUni("SystemRoot=" + root + "\0WINDIR=" + root + "\0\0");
            Require(CreateProcessAsUser(restricted, exe, new StringBuilder(cmd), IntPtr.Zero, IntPtr.Zero,
                false, 0x08000400, environment, cwd, ref startup, out child), "Create restricted process");
            try {
                if (WaitForSingleObject(child.process, 12000) != 0) {
                    TerminateProcess(child.process, 1);
                    WaitForSingleObject(child.process, 3000);
                    throw new TimeoutException("Restricted synthetic worker");
                }
                int code;
                Require(GetExitCodeProcess(child.process, out code), "Read restricted worker exit status");
                return code;
            } finally { CloseHandle(child.thread); CloseHandle(child.process); }
        } finally {
            if (environment != IntPtr.Zero) Marshal.FreeHGlobal(environment);
            if (sid != IntPtr.Zero) LocalFree(sid);
            if (restricted != IntPtr.Zero) CloseHandle(restricted);
            CloseHandle(original);
        }
    }
}
'@

$directory = Join-Path ([System.IO.Path]::GetTempPath()) ('w10-isolation-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $directory | Out-Null
$vault = Join-Path $directory 'vault'
$raw = Join-Path $vault 'synthetic-raw.txt'
$alias = Join-Path $directory 'synthetic-alias.txt'
$junction = Join-Path $directory 'vault-link'
$sym = Join-Path $directory 'symbolic-alias.txt'
$report = Join-Path $directory 'decision.json'
$probe = Join-Path $directory 'worker.py'
try {
    New-Item -ItemType Directory -Path $vault | Out-Null
    Set-Content -LiteralPath $raw -Value 'restricted-synthetic-sentinel' -Encoding ascii
    Set-Content -LiteralPath $report -Value '{"status":"RECORDED"}' -Encoding ascii
    New-Item -ItemType HardLink -Path $alias -Target $raw | Out-Null
    New-Item -ItemType Junction -Path $junction -Target $vault | Out-Null
    $names = @('vault/synthetic-raw.txt', 'vault-link/synthetic-raw.txt', 'synthetic-alias.txt')
    try {
        New-Item -ItemType SymbolicLink -Path $sym -Target $raw -ErrorAction Stop | Out-Null
        $names += 'symbolic-alias.txt'
    } catch [System.IO.IOException] {
        # Older Windows hosts require a separate privilege to create a symlink.
    } catch [System.UnauthorizedAccessException] {
        # Report actual coverage rather than claiming that symlinks were tested.
    }
    [W10Isolation]::Protect($raw)
    if ((Get-Content -LiteralPath $raw) -ne 'restricted-synthetic-sentinel') { throw 'Coordinator read failed' }
    @'
import json
import os
import sys
from pathlib import Path

root = Path(sys.argv[1])
if any(key not in ("SYSTEMROOT", "WINDIR") for key in os.environ):
    sys.exit(5)
for name in sys.argv[2:]:
    try:
        fd = os.open(root / name, os.O_RDONLY)
    except PermissionError:
        pass
    except OSError:
        sys.exit(3)
    else:
        os.close(fd)
        sys.exit(2)
if json.loads((root / "decision.json").read_text()) != {"status": "RECORDED"}:
    sys.exit(4)
'@ | Set-Content -LiteralPath $probe -Encoding ascii
    $command = ('"{0}" -I -S -B "{1}" "{2}" ' -f $Python, $probe, $directory) + ($names -join ' ')
    $code = [W10Isolation]::Worker($Python, $command, $directory)
    [PSCustomObject]@{ exit = $code; principal = 'restricted low-integrity process'; blockedPaths = $names }
    if ($code -ne 0) { exit $code }
} finally {
    $files = @($probe, $report, $alias, $sym, $junction, $raw)
    foreach ($file in $files) {
        if (Test-Path -LiteralPath $file) { Remove-Item -LiteralPath $file }
    }
    if (Test-Path -LiteralPath $vault) { Remove-Item -LiteralPath $vault }
    Remove-Item -LiteralPath $directory
}
