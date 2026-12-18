"""Packs the VS Code extension (vscode/) into build/installer/flintbox-<version>.vsix.

A .vsix is a zip in the Open Packaging format: [Content_Types].xml, extension.vsixmanifest and the
extension under extension/. Writing it here keeps the build offline (no npm, no vsce).
    uv run python packaging/vsix.py
"""
from __future__ import annotations

import json
import re
import shutil
import sys
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent.parent
EXT = ROOT / "vscode"
FILES = ["package.json", "extension.js", "README.md", "LICENSE.txt", "media/chat.js", "media/chat.css",
         "media/md.js", "media/flintbox.svg", "media/flintbox.png"]


def main() -> Path:
    version = re.search(r'^version = "(.+)"', (ROOT / "pyproject.toml").read_text(encoding="utf-8"), re.M)[1]
    pkg = json.loads((EXT / "package.json").read_text(encoding="utf-8"))
    if pkg["version"] != version:
        sys.exit(f"vscode/package.json is {pkg['version']} but Flintbox is {version}: keep them the same")
    # The chat panel renders Markdown with the same code as the Flintbox app.
    shutil.copyfile(ROOT / "flintbox" / "static" / "md.js", EXT / "media" / "md.js")

    repo = pkg["repository"]["url"]
    manifest = f"""<?xml version="1.0" encoding="utf-8"?>
<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011" xmlns:d="http://schemas.microsoft.com/developer/vsx-schema-design/2011">
  <Metadata>
    <Identity Language="en-US" Id="{pkg['name']}" Version="{version}" Publisher="{pkg['publisher']}" />
    <DisplayName>{escape(pkg['displayName'])}</DisplayName>
    <Description xml:space="preserve">{escape(pkg['description'])}</Description>
    <Tags>{escape(','.join(pkg.get('keywords', [])))}</Tags>
    <Categories>{escape(','.join(pkg.get('categories', [])))}</Categories>
    <GalleryFlags>Public</GalleryFlags>
    <Properties>
      <Property Id="Microsoft.VisualStudio.Code.Engine" Value="{escape(pkg['engines']['vscode'])}" />
      <Property Id="Microsoft.VisualStudio.Code.ExtensionDependencies" Value="" />
      <Property Id="Microsoft.VisualStudio.Code.ExtensionPack" Value="" />
      <Property Id="Microsoft.VisualStudio.Code.LocalizedLanguages" Value="" />
      <Property Id="Microsoft.VisualStudio.Services.GitHubFlavoredMarkdown" Value="true" />
      <Property Id="Microsoft.VisualStudio.Code.ExecutesCode" Value="true" />
      <Property Id="Microsoft.VisualStudio.Code.ExtensionKind" Value="workspace" />
      <Property Id="Microsoft.VisualStudio.Code.EnabledApiProposals" Value="" />
      <Property Id="Microsoft.VisualStudio.Services.Links.Source" Value="{escape(repo)}" />
      <Property Id="Microsoft.VisualStudio.Services.Links.Getstarted" Value="{escape(repo)}" />
      <Property Id="Microsoft.VisualStudio.Services.Links.GitHub" Value="{escape(repo)}" />
      <Property Id="Microsoft.VisualStudio.Services.Links.Support" Value="{escape(pkg['bugs']['url'])}" />
      <Property Id="Microsoft.VisualStudio.Services.Links.Learn" Value="{escape(pkg['homepage'])}" />
      <Property Id="Microsoft.VisualStudio.Services.Branding.Color" Value="{escape(pkg['galleryBanner']['color'])}" />
      <Property Id="Microsoft.VisualStudio.Services.Branding.Theme" Value="{escape(pkg['galleryBanner']['theme'])}" />
      <Property Id="Microsoft.VisualStudio.Services.Content.Pricing" Value="{escape(pkg.get('pricing', 'Free'))}" />
    </Properties>
    <License>extension/LICENSE.txt</License>
    <Icon>extension/media/flintbox.png</Icon>
  </Metadata>
  <Installation>
    <InstallationTarget Id="Microsoft.VisualStudio.Code" />
  </Installation>
  <Dependencies />
  <Assets>
    <Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true" />
    <Asset Type="Microsoft.VisualStudio.Services.Content.Details" Path="extension/README.md" Addressable="true" />
    <Asset Type="Microsoft.VisualStudio.Services.Content.License" Path="extension/LICENSE.txt" Addressable="true" />
    <Asset Type="Microsoft.VisualStudio.Services.Icons.Default" Path="extension/media/flintbox.png" Addressable="true" />
  </Assets>
</PackageManifest>
"""
    types = {".json": "application/json", ".js": "application/javascript", ".css": "text/css", ".md": "text/markdown",
             ".txt": "text/plain", ".svg": "image/svg+xml", ".png": "image/png", ".vsixmanifest": "text/xml"}
    content_types = ('<?xml version="1.0" encoding="utf-8"?>\n'
                     '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                     + "".join(f'<Default Extension="{e}" ContentType="{t}"/>' for e, t in types.items()) + "</Types>")

    out = ROOT / "build" / "installer" / f"flintbox-{version}.vsix"
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", content_types)
        z.writestr("extension.vsixmanifest", manifest)
        for f in FILES:
            z.write(EXT / f, "extension/" + f)
    print(out)
    return out


if __name__ == "__main__":
    main()
