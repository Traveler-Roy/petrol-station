"""Read source modules for structural checks; served-bundle checks use STATIC directly."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend"


def controller_source():
    paths = [FRONTEND / "controllers" / (name + ".js") for name in
             ("shell", "imports", "settings", "today", "history", "analysis")]
    paths.append(FRONTEND / "application.js")
    paths.extend(sorted(FRONTEND.glob("*-state.js")))
    return "\n".join(path.read_text(encoding="utf-8") for path in paths)


def shell_source():
    """Compose static component templates for structural checks, without old DOM fallbacks."""
    entry = (ROOT / "src/petrol_station_app/static/index.html").read_text(encoding="utf-8")
    shell = (FRONTEND / "shell.html").read_text(encoding="utf-8")
    for page in (FRONTEND / "pages").glob("*.html"):
        name = "".join(part.title() for part in page.stem.split("-")) + "View"
        shell = shell.replace("<" + name + " />", page.read_text(encoding="utf-8"))
    for target, module in (("settings-basic-grid", "settings-basic-form"),
                           ("customer-operations-header-app", "customer-operations-header")):
        source = (FRONTEND / (module + ".js")).read_text(encoding="utf-8")
        template = re.search(r"template: `([\s\S]*?)`", source).group(1)
        shell = re.sub(r'(<div id="' + target + r'"[^>]*>)(?:<[A-Z][A-Za-z0-9]* />)?(</div>)',
                       lambda match: match[1] + template + match[2], shell)
    return entry.replace('<div id="app"></div>', shell)
