import argparse
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile


REPOSITORY = "PengJunjie20376178/pdf_bookmark"
UPDATE_URL = f"https://raw.githubusercontent.com/{REPOSITORY}/master/updates/zotero.json"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description="Prepare the Zotero GitHub release manifest.")
    parser.add_argument("--xpi", required=True, type=Path)
    args = parser.parse_args()

    xpi = args.xpi
    with ZipFile(xpi) as archive:
        manifest = json.loads(archive.read("manifest.json"))
    version = manifest["version"]
    zotero = manifest["applications"]["zotero"]
    if xpi.name != f"pdf-toc-bookmarker-{version}.xpi" or zotero["update_url"] != UPDATE_URL:
        raise SystemExit("XPI filename or update_url does not match the GitHub release.")

    data = {
        "addons": {
            zotero["id"]: {
                "updates": [
                    {
                        "version": version,
                        "update_link": f"https://github.com/{REPOSITORY}/releases/download/xpi-v{version}/{xpi.name}",
                        "update_hash": f"sha256:{sha256_file(xpi)}",
                        "applications": {
                            "zotero": {
                                "strict_min_version": zotero["strict_min_version"],
                                "strict_max_version": zotero["strict_max_version"],
                            }
                        },
                    }
                ]
            }
        }
    }

    output = Path(__file__).resolve().parents[2] / "updates" / "zotero.json"
    output.parent.mkdir(exist_ok=True)
    output.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"Prepared xpi-v{version}: {output}")


if __name__ == "__main__":
    main()
