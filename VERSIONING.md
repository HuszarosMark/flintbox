# Versioning policy

Flintbox follows [Semantic Versioning 2.0.0](https://semver.org/spec/v2.0.0.html) from version 1.0.0 on. This page says what a
version number promises, what it does not, and how a release is made.

## In short

| Part that changes | When | Example | What you have to do |
|---|---|---|---|
| **PATCH** – 1.0.**1** | Only faults are corrected, security faults included. No new functions | A rewind no longer overwrites later work | Install it |
| **MINOR** – 1.**1**.0 | At least one new function, or a function is announced as going away. Everything that worked keeps working | A new tool, a new page, support for another engine | Install it; read what is new |
| **MAJOR** – **2**.0.0 | Something you rely on works differently or is gone | A documented setting is removed | Read the upgrade notes first |

The highest change decides: a release with ten corrections and one new function is a MINOR release. MINOR sets PATCH back to 0, MAJOR
sets both back. The numbers are not decimals: 1.0.10 comes after 1.0.9, and 1.10.0 after 1.9.0.

## Why 1.0.0

The versions below 1.0.0 were the first development phase. Functions, settings and file formats could change with every release, as
Semantic Versioning allows for `0.y.z`.

**1.0.0, published on 28 December 2026, is the first stable version and the baseline for everything on this page.** It was chosen when

- the five programs had the scope that was planned for the first stable version;
- every fault rated high in three internal reviews of the code was corrected. Faults of medium and low severity were still known and
  have been corrected step by step since then;
- the finished programs had passed the [stability test](docs/stability-test.md) with real models on a graphics card, and the installer
  had updated a running older version on a clean Windows without losing data.

New functions have started a new MINOR version since then, and corrections a new PATCH version.

**What "stable" does not mean.** It is not a claim that Flintbox is free of faults. The changelog names every correction a user can
notice, also one that concerns data or security. It is not a certification either. The security measures and their limits are described in [SECURITY.md](SECURITY.md) and
[docs/security.md](docs/security.md); they have not been examined by an independent auditor, and the installer is
[not code-signed yet](docs/signing.md).

## What the promise covers

These are Flintbox's public interfaces. They change in an incompatible way only in a MAJOR version:

| Interface | Described in |
|---|---|
| The documented local API | [docs/api.md](docs/api.md) |
| The API of Flintbox Serve, `/health` and the names of the figures at `/metrics` | [docs/serve.md](docs/serve.md) |
| Documented settings in `config.json`, environment variables and organization rules (`policy.json`) | [docs/configuration.md](docs/configuration.md), [docs/security.md](docs/security.md) |
| Documented command line options and their exit codes | [docs/api.md](docs/api.md), [docs/serve.md](docs/serve.md) |
| The format of plugins and skills | [docs/plugins.md](docs/plugins.md) |
| The folder format of Flintbox Data Prep | [docs/data-prep.md](docs/data-prep.md#6--folder-format) |
| Your data: conversations, knowledge bases, settings, trained models | see [Updating and going back](#updating-and-going-back) |

These may change in any release:

- routes of the local API that the documentation does not name, and the Python modules of Flintbox;
- the look and wording of the interface, of messages and of logs, and the instructions given to the models;
- what a model answers, and speeds;
- default values, when the old one was a fault. The changelog names such a change;
- the versions of the programs that Flintbox brings along or downloads (llama.cpp, Git, Node.js, uv and others), and services of
  others such as Hugging Face, model providers and MCP servers.

**Exception for security.** When a security fault cannot be closed without breaking compatibility, it is closed anyway, in a PATCH
release. The release notes then say first what stops working and what to do.

## Which number a change gets

| Change | Version |
|---|---|
| A crash, a wrong result, a misleading message is corrected | PATCH |
| A security fault is closed | PATCH |
| Something is faster or needs less memory, and works as before | PATCH |
| Only documentation, tests or the build change | none of its own; part of the next release |
| A new function, page, setting, API route or option with a default that keeps the old behaviour | MINOR |
| A documented function is announced as deprecated | MINOR |
| A documented function, setting or route is removed, renamed, or means something else | MAJOR |
| The oldest supported Windows version is raised | MAJOR |

When a correction changes something people may rely on, the documentation decides: behaviour that contradicts it is a fault (PATCH);
behaviour that agrees with it is a promise (MAJOR). In doubt, the higher number is taken.

**Going away takes two steps.** A documented function is first marked as deprecated in a MINOR release, with its replacement, and keeps
working. It is removed in the next MAJOR version at the earliest.

## Updating and going back

- The installer goes over any earlier version; settings, conversations, knowledge bases and models stay. Every release is tried as an
  update of the one before it.
- Databases are brought up to date at the first start. A copy is made before that, under *Settings › Data and backups*.
- **Going back within one MINOR line** (1.0.3 to 1.0.2) is meant to work without further steps: PATCH releases do not change the layout
  of the databases. Should a correction need it, the release notes say so.
- **Going back further** can meet a database that is newer than the program. Flintbox then does not open it and says so, instead of
  risking the data. Restore the copy marked *before an update*, or install the newer version again.

## What is supported

| Version | Corrections |
|---|---|
| Newest release of the newest MAJOR version | Yes, security included |
| All others | No. Update to the newest release |

**Downloads.** The release page offers the newest two versions: the current one, and the one before it in case you have to go back.
Older ones are archived. Their source code stays available under its tag, and the changelog keeps their history.

There is one supported line and no version with long-term support. Corrections are made as quickly as possible, without a guaranteed
response time: Flintbox is an open-source project under the [MIT License](LICENSE), which excludes warranty. Report security problems
privately, as [SECURITY.md](SECURITY.md) describes.

## How a release is made

1. **One correction, one commit**, with a test that fails without it wherever a test is possible.
2. **Everything must pass.** All automatic tests on this commit, on GitHub as well. A red test stops the release, also one that is red
   only sometimes. Corrections are compared with the behaviour of the release before.
3. **The tag** `vX.Y.Z` marks the exact source. The version in the program, the installer, the VS Code extension and the changelog must
   be the same; a test checks it.
4. **GitHub builds the files** with a public [workflow](.github/workflows/release.yml), not a developer's computer. The build installs them on a clean Windows over the previous release while
   that is running, checks that conversations and settings are still there, starts all five programs and removes them. If one step
   fails, there is no release.
5. **Published** are the installer, the VS Code extension and `SHA256SUMS.txt`. All five programs and the extension share one version.

**A published version is never changed.** Neither its files nor its tag are replaced; every correction gets a new number. A bad release
is followed by a higher version, and the release page points to the last good one until then. There are no regular pre-releases; if
there are any, they are called `1.1.0-rc.1` and are never marked as *Latest*.

## Where to look

- Your version: *Settings › Apps › Installed apps* in Windows, or `GET /api/app`.
- What changed: [CHANGELOG.md](CHANGELOG.md), and each [release](https://github.com/HuszarosMark/flintbox/releases).
- Every single change: `https://github.com/HuszarosMark/flintbox/compare/v1.0.0...v1.0.1`, with the two versions you want to compare.
