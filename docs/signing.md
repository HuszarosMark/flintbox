# Release builds and code signing

> **Status: code signing is prepared but not active.** Releases are currently unsigned. The release workflow builds
> them on GitHub Actions without signing; the SignPath steps below switch on only after the project has been
> accepted by SignPath Foundation and the repository secret and variable are set.


Flintbox's release files are signed through [SignPath Foundation](https://signpath.org), which gives open-source
projects a free code-signing certificate. Windows then shows the publisher instead of *Unknown Publisher*, and
Microsoft Defender SmartScreen builds reputation for the signed files over time.

The signature says that a file was built by GitHub Actions from this repository. Signed files therefore come only
from the [release workflow](../.github/workflows/release.yml), never from a local build.

## How a release is built and signed

```mermaid
flowchart LR
    T[tag v1.2.3] --> B1[build the 4 programs<br/>build.ps1 -Stage exes]
    B1 --> S1[SignPath: sign programs<br/>manual approval]
    S1 --> B2[build installer + .vsix<br/>build.ps1 -Stage package]
    B2 --> S2[SignPath: sign installer<br/>manual approval]
    S2 --> R[draft GitHub release<br/>+ SHA256SUMS.txt]
```

1. Push a tag `vX.Y.Z` that matches the version in `pyproject.toml` (or run the workflow by hand: *Actions › Release
   build › Run workflow*).
2. The workflow builds the four programs and sends them to SignPath (artifact configuration `programs`).
3. Approve the signing request in SignPath. The workflow waits up to two hours.
4. The workflow builds the installer from the signed programs and sends it to SignPath (configuration
   `installer`). Approve it as well.
5. The signed installer, the VS Code extension and `SHA256SUMS.txt` are attached to a draft release. Add the
   release notes from `CHANGELOG.md` and publish it.

Until SignPath is set up, the same workflow builds unsigned files: the signing steps run only when the repository
variable `SIGNPATH_ORGANIZATION_ID` exists.

## One-time setup

SignPath Foundation accepts projects that are open source (OSI licence: Flintbox uses MIT), public, actively maintained,
already released and built on a CI system. The README carries the required *Code signing policy* section.

1. **Make the repository public** and keep at least one release published.
2. **Turn on two-factor authentication** for every GitHub account with write access (required by the policy).
3. **Apply** at [signpath.org/apply](https://signpath.org/apply). Give the repository address, the release page and
   the README's *Code signing policy* section. Approval takes a while; SignPath may ask questions.
4. When accepted, SignPath creates an organization for the project. In SignPath:
   - create (or check) the **project** with slug `flintbox` and connect it to this GitHub repository as a trusted build
     system (*GitHub.com*), following SignPath's instructions;
   - create two **artifact configurations** with the slugs `programs` and `installer`, pasting
     [`packaging/signpath/programs.xml`](../packaging/signpath/programs.xml) and
     [`packaging/signpath/installer.xml`](../packaging/signpath/installer.xml);
   - note the **signing policy** slug (usually `release-signing`) and set yourself as approver;
   - create an **API token** for a CI user that may submit signing requests.
5. In GitHub (*Settings › Secrets and variables › Actions*):
   - secret `SIGNPATH_API_TOKEN`: the API token;
   - variable `SIGNPATH_ORGANIZATION_ID`: the organization id;
   - variables `SIGNPATH_PROJECT_SLUG` and `SIGNPATH_POLICY_SLUG` only if they differ from `flintbox` and
     `release-signing`.
6. Run the workflow once by hand and approve both requests. Check the result: in the downloaded installer's
   *Properties › Digital Signatures* the signer is SignPath Foundation.

## Rules to keep

- Sign only files built by the workflow from this repository. Third-party programs (uv, Git, Node.js, ripgrep,
  llama.cpp, Python libraries) are shipped as they are and keep their own signatures.
- Every signed file carries the product name `Flintbox` and the release's version (set by `packaging/flintbox.spec` and
  `packaging/flintbox.iss`); SignPath checks both.
- Every signing request is approved by hand. Do not automate approvals.
- The policy forbids hacking tools, malware and unwanted programs, and requires that Flintbox sends data only where the
  user asks (see the README's *Privacy* paragraph). A change to what Flintbox sends over the network needs a matching
  change there.

The uninstaller that Inno Setup writes into the install folder is not signed; it runs only when you uninstall Flintbox.
