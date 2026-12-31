"""Optional one-command replay. Downloads four pinned public source files to a temp folder."""
import argparse
import json
from pathlib import Path
import tempfile
from urllib.request import urlopen

import verify


def get_source(root, rev):
    src = root / rev
    src.mkdir()
    for path in ("frontend/src/lib/api.ts", "kamra/cashier.py"):
        url = f"https://raw.githubusercontent.com/Kamra-PMS/kamra-pms/{rev}/{path}"
        with urlopen(url, timeout=30) as r:
            data = r.read(1_000_001)
        if len(data) > 1_000_000:
            raise ValueError("Unexpected file size")
        (src / Path(path).name).write_bytes(data)
    return src


def generate(snapshots, write):
    reports = [verify.run(source) for source in snapshots]
    verify.expect([report["ref"] for report in reports],
                  list(verify.API_FILES.values()), "revision order")
    for key in ("transport", "journals"):
        verify.expect(reports[0][key], reports[1][key], "cross-version comparison")
    # Use only synthetic results. No paths, timestamps or machine identifiers.
    content = "window.trials = " + json.dumps(reports, indent=2, ensure_ascii=True) + ";\n"
    dest = Path(__file__).parent / "docs" / "results.js"
    if write:
        dest.write_text(content, encoding="utf8", newline="\n")
    else:
        verify.expect(content == dest.read_text(encoding="utf8"), True, "published results")
    for r in reports:
        print(f'{r["ref"][:10]}: 16 journal cases and 4 transport cases matched')
    print("40 checks across two revisions. Same test matrix on both.")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--local", nargs=2, type=Path, help="Two source folders in README order")
    p.add_argument("--write", action="store_true", help="Regenerate the site's static data")
    options = p.parse_args()
    if options.local:
        generate(options.local, options.write)
    else:
        with tempfile.TemporaryDirectory() as folder:
            generate([get_source(Path(folder), rev) for rev in verify.API_FILES.values()],
                     options.write)
