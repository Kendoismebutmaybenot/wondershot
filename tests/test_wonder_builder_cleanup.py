"""Run the Builder's post-install deletion against real Windows directories."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "builder/WondershotBuilder/BuilderUpdate.cs"
HARNESS = r'''
using WondershotBuilder;

var workspace = Path.Combine(Path.GetTempPath(), "wondershot-cleanup-" + Guid.NewGuid().ToString("N"));
var root = Path.Combine(workspace, "WondershotBuilder-updates");
var source = Path.Combine(root, "staged");
var install = Path.Combine(workspace, "Current Builder");
var other = Path.Combine(root, "another-download");
var marker = Path.Combine(source, "builder_update_target.txt");
var exe = Path.Combine(install, "WondershotBuilder.exe");
try
{
    Directory.CreateDirectory(install);
    File.WriteAllText(exe, "installed");
    Directory.CreateDirectory(source);
    File.WriteAllText(marker, install);
    BuilderUpdate.RemoveStagedDownload(source, root, install);
    Need(!Directory.Exists(root) && File.ReadAllText(exe) == "installed", "empty root remained or app was removed");

    Directory.CreateDirectory(other);
    Directory.CreateDirectory(source);
    File.WriteAllText(marker, install);
    File.WriteAllText(Path.Combine(other, "keep"), "other update");
    BuilderUpdate.RemoveStagedDownload(source, root, install);
    Need(!Directory.Exists(source) && File.Exists(Path.Combine(other, "keep")), "cleaned somebody else's update");

    Directory.CreateDirectory(source);
    File.WriteAllText(marker, other);
    BuilderUpdate.RemoveStagedDownload(source, root, install);
    Need(Directory.Exists(source), "wrong install marker was accepted");
    BuilderUpdate.RemoveStagedDownload(other, root, other);
    Need(Directory.Exists(other), "attempted to delete the running installation");
    BuilderUpdate.RemoveStagedDownload(install, root, install);
    Need(File.Exists(exe), "deleted an unrelated folder");

    // A real download: its file list, and the bytecode an older Builder let its Python write
    Directory.Delete(root, recursive: true);
    Download();
    BuilderUpdate.RemoveStagedDownload(source, root, install);
    Need(!Directory.Exists(root), "Python's own bytecode kept the finished download");
    Download();
    File.WriteAllText(Path.Combine(source, "tools", "python", "mine.py"), "a user's file");
    BuilderUpdate.RemoveStagedDownload(source, root, install);
    Need(File.Exists(Path.Combine(source, "tools", "python", "mine.py")) && File.Exists(Path.Combine(source, "stock.dll")),
         "a download with somebody's file was cleaned");
}
finally { Directory.Delete(workspace, recursive: true); }

void Download()
{
    var cache = Path.Combine(source, "tools", "python", "Lib", "__pycache__");
    Directory.CreateDirectory(cache);
    File.WriteAllText(Path.Combine(cache, "argparse.cpython-314.pyc"), "bytecode");
    File.WriteAllText(Path.Combine(source, "stock.dll"), "stock");
    var hash = Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(File.ReadAllBytes(Path.Combine(source, "stock.dll"))));
    File.WriteAllText(Path.Combine(source, "builder-manifest.json"), $"{{\"files\":{{\"stock.dll\":[5,\"{hash.ToLower()}\"]}}}}");
    File.WriteAllText(marker, install);
}

static void Need(bool condition, string failure)
{
    if (!condition) throw new Exception(failure);
}
'''


@unittest.skipUnless(os.name == "nt", "Windows Builder cleanup")
class BuilderCleanupTests(unittest.TestCase):
    def test_remove_only_the_finished_update_and_empty_root(self):
        dotnet = os.getenv("DOTNET") or shutil.which("dotnet")
        if not dotnet or not any(
            line.startswith("8.") for line in subprocess.check_output([dotnet, "--list-sdks"], text=True).splitlines()
        ):
            self.skipTest(".NET 8 SDK is not installed (set DOTNET to its executable)")
        with tempfile.TemporaryDirectory(prefix="wonder-cleanup-test-") as tmp:
            work = Path(tmp)
            (work / "Test.csproj").write_text(
                '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><OutputType>Exe</OutputType>'
                '<TargetFramework>net8.0</TargetFramework><ImplicitUsings>enable</ImplicitUsings>'
                '</PropertyGroup><ItemGroup><Compile Include="' + escape(str(SOURCE)) + '" />'
                '</ItemGroup></Project>', encoding="utf-8")
            (work / "Program.cs").write_text(HARNESS, encoding="utf-8")
            subprocess.run([dotnet, "run", "--project", str(work / "Test.csproj")], check=True, timeout=120)


if __name__ == "__main__":
    unittest.main()
