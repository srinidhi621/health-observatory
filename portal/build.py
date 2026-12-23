"""Build a Worker containing only application code and authorization fingerprints."""

import json
from pathlib import Path

from health_observatory.relay import provision
from health_observatory.store import Store


def compile_page(config):
    root = Path(__file__).parent
    page = (root.parent / "health_observatory/progress.html").read_text()
    before, js = page.split("<script>")
    js, after = js.split("</script>")
    ui = (root / "unlock.html").read_text().replace("/*SYNTHETIC*/", json.dumps(config["synthetic"]))
    page = before + ui.replace("/*APPLICATION*/", js.replace("/*PROGRESS_DATA*/", "payload")) + after
    return (
        "const PAGE="
        + json.dumps(page)
        + ",CONFIG="
        + json.dumps(config)
        + ";\n"
        + (root / "worker.js").read_text()
    )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", required=True)
    args = parser.parse_args()
    print(compile_page(provision(Store(args.data_dir))))
