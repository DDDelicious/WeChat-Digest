"""Optional Windows integration test. No desktop capture or user interaction."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


@unittest.skipUnless(sys.platform == "win32" and shutil.which("powershell.exe"), "Windows PowerShell required")
class WindowsRows(unittest.TestCase):
    def test_windows_ocr_and_frame_boundaries(self):
        # Keep the same decoder, region loop and JSON framing as the desktop build.
        # Remove all window access before invoking PowerShell.
        source = (Path(__file__).resolve().parents[1] / "visible_row.ps1").read_text(encoding="utf8")
        decoder, rest = source.split("Add-Type -TypeDefinition", 1)
        preview = rest[rest.index("function Get-Preview"):]
        capture = "$g.CopyFromScreen($b.Location,[Drawing.Point]::Empty,$b.Size)"
        self.assertEqual(preview.count(capture), 1)
        fixture = """
function Select-Region([int]$Index) {
 return [Drawing.Rectangle]::new(0,($Index*100),320,65)
}
function Get-RegionOwner($b) { return 77 }
if (!$engine -or $engine.RecognizerLanguage.LanguageTag -notlike 'zh*') { exit 42 }
"""
        paint = """
 $g.Clear([Drawing.Color]::White)
 $title=@('课程群','组会','同学')[($b.Y/100)-1]
 $g.DrawString($title,[Drawing.Font]::new('Microsoft YaHei UI',11),[Drawing.Brushes]::Black,5,2)
 $g.DrawString('组会改到下午四点',[Drawing.Font]::new('Microsoft YaHei UI',10),[Drawing.Brushes]::Gray,5,32)
"""
        script = decoder + fixture + preview.replace(capture, paint).replace("Start-Sleep -Milliseconds 1500", "break")
        for text in ("CopyFromScreen", "WindowFromPoint", "ShowDialog", "MessageBox"):
            self.assertNotIn(text, script)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "fixture.ps1"
            path.write_text(script, encoding="utf-8-sig")
            for count in (1, 3):
                result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-File", str(path),
                                         "-OwnerId", str(os.getpid()), "-Count", str(count)],
                                        capture_output=True, timeout=30)
                if result.returncode == 42:
                    self.skipTest("Chinese Windows OCR unavailable")
                self.assertEqual(result.returncode, 0, result.stderr[-500:])
                pairs = json.loads(result.stdout)["pairs"]
                self.assertEqual(len(pairs), count)
                for title, pair in zip(["课程群", "组会", "同学"], pairs):
                    self.assertEqual([s.replace(" ", "") for s in pair["lines"]], [title, "组会改到下午四点"])
                    self.assertIsInstance(pair["confirmed"], bool)
