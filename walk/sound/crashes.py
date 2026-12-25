"""Print the crash reports of the test app, and copy them to a folder: crashes.py FOLDER"""
import json
import shutil
import sys
from pathlib import Path

for report in sorted((Path.home() / "Library/Logs/DiagnosticReports").glob("Sound*.ips")):
    shutil.copy(report, sys.argv[1])
    body = json.loads(report.read_text().split("\n", 1)[1])
    images = body.get("usedImages", [])
    print(f"== {report.name}: {body.get('exception')} {body.get('termination', {}).get('indicator', '')} {body.get('asi', '')}")

    def show(frames: list[dict]) -> None:
        for frame in frames[:30]:
            image = images[frame["imageIndex"]].get("name", "?") if frame.get("imageIndex", -1) < len(images) else "?"
            where = f" ({frame['sourceFile']}:{frame.get('sourceLine')})" if "sourceFile" in frame else ""
            print(f"    {image}  {frame.get('symbol', hex(frame.get('imageOffset', 0)))}{where}")

    if body.get("lastExceptionBacktrace"):
        print("  the exception came from")
        show(body["lastExceptionBacktrace"])
    for number, thread in enumerate(body.get("threads", [])):
        if thread.get("triggered"):
            print(f"  thread {number} {thread.get('queue', thread.get('name', ''))} crashed")
            show(thread["frames"])
