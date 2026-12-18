import argparse
import hashlib
import json
from pathlib import Path


ADDON_ID = "pdf-toc-bookmarker@zotero.local"
ZOTERO_MIN_VERSION = "9.0.4"
ZOTERO_MAX_VERSION = "9.*"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate Zotero add-on updates.json for Bookmark Tool."
    )
    parser.add_argument("--version", required=True, help="Add-on version, e.g. 0.1.12")
    parser.add_argument("--xpi", required=True, help="Path to the released .xpi file")
    parser.add_argument(
        "--update-link",
        required=True,
        help="Public URL that directly downloads the .xpi file",
    )
    parser.add_argument(
        "--allow-http",
        action="store_true",
        help="Allow an HTTP update_link. HTTPS is recommended for public releases.",
    )
    parser.add_argument(
        "-o",
        "--output",
        default="updates.json",
        help="Output update manifest path",
    )
    args = parser.parse_args()

    xpi = Path(args.xpi)
    if not xpi.is_file():
        raise SystemExit(f"XPI not found: {xpi}")
    if not args.update_link.startswith("https://") and not (
        args.allow_http and args.update_link.startswith("http://")
    ):
        raise SystemExit("update-link must be HTTPS unless --allow-http is provided")

    data = {
        "addons": {
            ADDON_ID: {
                "updates": [
                    {
                        "version": args.version,
                        "update_link": args.update_link,
                        "update_hash": f"sha256:{sha256_file(xpi)}",
                        "applications": {
                            "zotero": {
                                "strict_min_version": ZOTERO_MIN_VERSION,
                                "strict_max_version": ZOTERO_MAX_VERSION,
                            }
                        },
                    }
                ]
            }
        }
    }

    output = Path(args.output)
    output.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {output}")


if __name__ == "__main__":
    main()
