import argparse
import json
from pathlib import Path

from pdf_bookmark_desktop import APP_VERSION, desktop_download_url, sha256_file, valid_update_manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Prepare the Windows GitHub release manifest.")
    parser.add_argument("--notes", default="")
    args = parser.parse_args()

    project = Path(__file__).resolve().parent
    exe = project / "dist" / "PDFBookmarkAssistant.exe"
    manifest = {
        "app": exe.stem,
        "version": APP_VERSION,
        "download_url": desktop_download_url(APP_VERSION),
        "sha256": sha256_file(exe),
        "notes": args.notes,
    }
    if not valid_update_manifest(manifest):
        raise SystemExit("Check APP_VERSION. Expected a numeric version such as 1.1.2.")
    output = project.parents[1] / "updates" / "desktop.json"
    output.parent.mkdir(exist_ok=True)
    output.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"Prepared win-v{APP_VERSION}: {output}")


if __name__ == "__main__":
    main()
