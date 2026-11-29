"""Prepare private, locally paired Chromium and Firefox extension folders."""
import json
import shutil
from pathlib import Path
from browser_bridge import ROOT, PORT, pairing_token


def build():
    token = pairing_token()
    source = ROOT / "browser_extension"
    output = ROOT / ".browser_extension"
    for kind in ("chromium", "firefox"):
        target = output / kind
        target.mkdir(parents=True, exist_ok=True)
        for name in ("background.js", "page_actions.js", "popup.html", "popup.js"):
            shutil.copyfile(source / name, target / name)
        manifest = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
        if kind == "firefox":
            manifest.pop("minimum_chrome_version", None)
            manifest["background"] = {"scripts": ["config.js", "page_actions.js", "background.js"]}
            manifest["browser_specific_settings"] = {"gecko": {
                "id": "syrex-browser-link@local.invalid", "strict_min_version": "140.0",
                "data_collection_permissions": {"required": ["none"]}
            }}
        (target / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        (target / "config.js").write_text("globalThis.SYREX_CONFIG = " + json.dumps({
            "url": f"http://127.0.0.1:{PORT}", "token": token
        }) + ";\n", encoding="utf-8")
    print("Prepared SYREX Browser Link:")
    print(output / "chromium")
    print(output / "firefox")
    return output


if __name__ == "__main__":
    build()
