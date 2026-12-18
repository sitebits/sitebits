# siteBits

**English** · [Deutsch](README.de.md)

Source: [GitHub](https://github.com/sitebits/sitebits) · [Issues](https://github.com/sitebits/sitebits/issues) · [Releases](https://github.com/sitebits/sitebits/releases) · [Code map](https://sitebits.de/code/)

**3D scans in the browser, on your own server.** siteBits opens point clouds, meshes, Gaussian
splats and panoramas in any current browser. Invited people measure, comment and find plans and
documents right next to the model. Scan data is prepared once into a project package; viewing needs
no extra software.

<p align="center"><img src="docs/public/bilder/readme/hero.webp" alt="Viewer showing a garden pavilion as a Gaussian splat, layer panel on the left"></p>
<p align="center"><sub>A garden pavilion as a Gaussian splat. The layer panel switches between point cloud, mesh, splat and plan model.</sub></p>

**Get started:** [set up a server](docs/public/betrieb.md) · [import your scans](import/README.md) · [releases](https://github.com/sitebits/sitebits/releases)

## What siteBits does

<table>
<tr>
<td width="50%" valign="top"><img src="docs/public/bilder/readme/mesh-detail.webp" alt="Close-up of a gilded sun ornament on a textured mesh"><br><b>Look closely.</b> Tiled meshes load only what the view needs, so a high-resolution model keeps its detail close up.</td>
<td width="50%" valign="top"><img src="docs/public/bilder/readme/planmodell.webp" alt="Plan model of the pavilion as a light-blue layer"><br><b>Compare with the plan model.</b> A BIM or plan model is its own layer and is clearly marked as not for measuring.</td>
</tr>
<tr>
<td width="50%" valign="top"><img src="docs/public/bilder/readme/messen.webp" alt="Distance and height measured on the mesh, each label noting model scale"><br><b>Measure honestly.</b> Distance, height, area and polyline with snapping. Every value states what it rests on, here: model scale, scale not verified.</td>
<td width="50%" valign="top"><img src="docs/public/bilder/readme/orthofoto.webp" alt="2D view with an orthophoto of the south elevation and a scale bar"><br><b>Work in 2D.</b> Orthophotos and plan sheets with a scale bar, one click away from the 3D view (experimental).</td>
</tr>
<tr>
<td width="50%" valign="top"><img src="docs/public/bilder/readme/standpunkte.webp" alt="Large point cloud of a site from above, scan stations as blue dots"><br><b>Open large scans.</b> Hundreds of millions of points with levels of detail. The blue dots are scan stations.</td>
<td width="50%" valign="top"><img src="docs/public/bilder/readme/panorama.webp" alt="Spherical panorama at a scan station on an overgrown path"><br><b>Step into the panorama.</b> Jump to a station and look around in the spherical photo, then back to the point cloud.</td>
</tr>
<tr>
<td width="50%" valign="top"><img src="docs/public/bilder/readme/portal.webp" alt="Portal with two project cards and their actions"><br><b>Invite people per project.</b> Accounts by invitation, passkey sign-in, roles per project, exports and a list of open issues.</td>
<td width="50%" valign="top"><img src="docs/public/bilder/readme/dokumente.webp" alt="Document store of a project with plans as PDF and DXF"><br><b>Keep plans with the project.</b> PDF, DXF, DWG and images stored per project for everyone involved (experimental).</td>
</tr>
</table>

The user interface is currently in German; English is planned as the second language. Screenshots:
siteBits 0.13 with two example projects.

## Features

- **Viewer:** point clouds in COPC format with levels of detail, textured and tiled meshes, Gaussian
  splats, a plan model (BIM) as a layer without measuring, panoramas at the scan stations, measuring
  (distance, height, area, polyline) with snapping and a note on what each value rests on, pins with
  notes, sun and shadow for any date, top view and minimap.
- **VR preview (experimental):** with `?xr=1`, browsers with WebXR show “In VR ansehen”: point
  cloud, mesh and splats at 1:1 or as a 1:100 table model, teleport, scan stations, and measuring with
  the pointing uncertainty recorded per vertex. Tested in the Immersive Web Emulator only, not yet on
  a real headset ([docs/public/vr.md](docs/public/vr.md)).
- **2D and documents (experimental):** orthophotos and plan sheets with a scale bar; a document store
  per project for PDF, DXF, DWG, PNG and JPEG.
- **Platform:** accounts by invitation only, passkey sign-in (password as fallback), roles viewer,
  reporter and editor per project, read-only guest links, administration in the portal, edit history,
  export as CSV and JSON.
- **API and tools:** REST API under `/api/v1/…` with an OpenAPI description, personal API tokens
  and an MCP server through which AI assistants can work with the permissions of the user's own
  account.
- **Import:** a command-line tool turns point clouds (E57, LAS/LAZ, PLY, PTS, XYZ), spherical
  panoramas, meshes (OBJ, PLY, STL, glTF) and Gaussian splats into project packages.

Code identifiers (packages, commands, environment variables, paths) still use the working name
`scanview`.

## Architecture

```
Browser ──HTTPS──> Caddy ──┬─ /api, /auth ──────> scanview-server (Python, SQLite, loopback only)
                           ├─ /data/<project> ──> access check per file, then delivery
                           └─ portal, viewer ───> static web bundle
MCP server (user side) ──HTTPS + API token──> /api/v1
```

| Directory | Contents |
|---|---|
| `web/` | Viewer and portal (TypeScript, Vite, Three.js/Giro3D) |
| `server/` | Platform server (Python, FastAPI, SQLite) |
| `mcp-server/` | MCP server for AI assistants (Python) |
| `deploy/platform/` | Installation and operation: systemd units, Caddy configuration, scripts |
| `nachweise/` | Release chain: SBOM, vulnerability scan, signing, public export |
| `docs/` | [Architecture](docs/architektur.md) and [decisions](docs/entscheidungen/README.md) (ADRs) |
| `docs/public/` | Product documents (security, operation, support, release process) |

The documents under `docs/` are in German. Components, package format and data flows:
[architecture](docs/architektur.md); trust boundaries and threats:
[security architecture](docs/public/sicherheitsarchitektur.md); reasons behind the main
decisions: [decisions](docs/entscheidungen/README.md).

## Quick start (development)

<details>
<summary>Commands: viewer, server, MCP server, release chain</summary>

Requirements: Node.js ≥ 22.12 with npm, Python 3.11 to 3.13, [uv](https://docs.astral.sh/uv/).

```bash
# Viewer and portal (from the repository root)
cd web
npm ci
npm run typecheck && npm run lint && npm test
npm run dev                      # http://localhost:5173

# Platform server (second terminal); packages under <data-dir>/<projectId>/
cd server
uv sync --locked
uv run pytest
SCANVIEW_DATA=<data-dir> SCANVIEW_STATE=<state-dir> \
SCANVIEW_ORIGIN=http://localhost:5173 SCANVIEW_RP_ID=localhost \
  uv run scanview-server serve    # 127.0.0.1:8803, the Vite dev server proxies /api and /auth
SCANVIEW_DATA=… SCANVIEW_STATE=… SCANVIEW_ORIGIN=… SCANVIEW_RP_ID=… \
  uv run scanview-server einladen --name Test --email test@example.org --admin

# MCP server and release chain (from the repository root)
(cd mcp-server && uv sync --locked && uv run pytest)
(cd nachweise && uv sync --locked && uv run pytest)
```

</details>

Importing point clouds, spherical panoramas and photos: [import guide](import/README.md).

Working with mesh layers: [layers, framing and limits](docs/public/mesh-ebenen.md).

Sun and shadows in the viewer and the sun report (German): [sun guide](docs/public/sonne.md).

Orthophotos and plans (experimental, German): [2D views](docs/public/ansichten-2d.md).

Setting up a server: [operations guide](docs/public/betrieb.md).

## Information under Annex II of the Cyber Resilience Act

| Item | |
|---|---|
| **Manufacturer** | Stiebitz Souverain Systems UG (haftungsbeschränkt), Potsdam, Germany, Local Court (Amtsgericht) Potsdam HRB 42359 P. The postal address will be added when the product is placed on the market; until then via the contact point. |
| **Contact point for vulnerabilities** | security@sitebits.de, reporting process and deadlines in [`SECURITY.md`](SECURITY.md) |
| **Product** | siteBits, version 0.14.1 (viewer/portal, platform server and MCP server carry the same version; `GET /api/v1/version` shows the installed version to signed-in users) |
| **Intended use** | Viewing, measuring and jointly working on laser scan projects in the browser on a self-hosted platform, accessible only to invited users with permission for the project |
| **Environment** | Linux server with Caddy as reverse proxy and HTTPS; current browsers with WebGL 2 and WebAssembly |
| **Security notes** | Operate over HTTPS only; apply the hardening in the [operations guide](docs/public/betrieb.md#härtung); share invitation links and API tokens only over confidential channels; create API tokens with the smallest scope needed; with the MCP server, tool results go to the provider of the language model (see `mcp-server/README.md`); measured values depend on the accuracy of the scan data and do not replace an official survey |
| **Security updates** | free of charge as a signed patch release of the latest minor version; deadlines and upgrade path in [support and patches](docs/public/support-und-patches.md), notes per version in the [CHANGELOG](CHANGELOG.md) |
| **End of support** | until the legal classification is settled: latest version, no end date promised; the end date will be set when the product is placed on the market and stated here ([support and patches](docs/public/support-und-patches.md#supportzeitraum)) |
| **Software bill of materials (SBOM)** | per release and shipped artefact in CycloneDX 1.6 following BSI TR-03183-2 (`scanview-web-<version>.cdx.json`, `scanview-server-<version>.cdx.json`, `scanview-mcp-<version>.cdx.json`), published with the release artefacts |
| **Instructions** | Installation, update, backup, deleting data and removing the installation: [operations guide](docs/public/betrieb.md) |
| **Legal classification** | [Applicability](docs/public/anwendbarkeit.md), [control matrix](docs/public/kontrollmatrix.md) |

## Security

Please report vulnerabilities confidentially as described in [`SECURITY.md`](SECURITY.md). How
releases are checked, signed and made traceable is described in the
[release process](docs/public/release.md); open and resolved findings are listed in the
[findings register](docs/public/befunde.md).
Answers for security questionnaires from clients, each with evidence and openly stated gaps:
[answer template](docs/public/sicherheitsfragebogen.md) (German).

## Licence

Copyright © 2026 Stiebitz Souverain Systems UG (haftungsbeschränkt). Author: Andre Stiebitz.

siteBits is licensed under the European Union Public Licence v. 1.2 (`EUPL-1.2`), see
[`LICENSE`](LICENSE). Anyone who distributes siteBits or a modified version, or makes it
available as a network service, must provide the source code of that version (EUPL Articles 1
and 5). Licences of third-party components: [`docs/THIRD_PARTY.md`](docs/THIRD_PARTY.md).
Notes on contributions: [`CONTRIBUTING.md`](CONTRIBUTING.md).

**Origin and scope of rights.** Most of the code was written with AI tools under human direction.
Andre Stiebitz set the goals, chose and arranged the solutions, steered the work and checked every
change ([`AI-USAGE.md`](AI-USAGE.md)). The licence applies to the extent that copyright or other
rights in the code exist.

**Support:** apart from the security updates described above (Cyber Resilience Act table), help,
fixes and new features are voluntary; there is no entitlement to them unless agreed in a contract.

```text
⣿⣿⣻⢽⢯⣯⢯⡷⣯⣻⡺⣝⡷⡽⣮⣳⣝⣮⣳⣝⢮⡳⣝⢮⡳⡵⣝⣽⢽⢽⢽⢽⡽⣽⣻⣻⣟⣟⣿⢿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣽⣽⢾⣽⣺⡵⣫⣞⢽⣽⢽⣝⡮⣗⡽⣪⣟⣿
⣿⣺⣯⣯⢷⣻⣽⢯⡷⣷⣻⣯⣿⣻⣗⣯⢾⣺⣞⡾⣽⣽⣺⣳⡽⣽⡺⡽⣯⣿⣽⣳⢿⣽⣯⣿⢿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣟⣷⣯⣿⣿⣽⣾⣽⡾⣾⣻⣽⣻
⣿⣿⣻⣾⡿⣯⣿⢿⣻⣿⣽⣾⣯⣷⣯⣿⣯⣿⣺⣯⣷⡿⣽⢷⣟⣷⣟⣿⣗⣯⣿⣿⣿⣷⣿⣽⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣻⣿⣯⣿⣳⣷⣿⣾
⣟⡷⡿⡿⡿⡿⡿⣿⢿⡷⡿⡿⢿⠿⠿⡟⡿⢟⢿⠿⠷⢿⠿⡿⢿⡻⡿⡻⠿⠿⠿⢿⠿⢿⠿⡿⡿⡿⡿⣿⢿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⡿⡿⣿⡻⡿⡽⡿⡽⡯⣟⢿⢽⢯⢿⢽⡻⣞⢿
⡲⡪⡺⡲⡕⡗⡟⡞⡼⡨⣊⢊⡂⢅⠑⠤⡁⡅⠕⡈⢌⠂⠅⢂⠂⠂⡌⡘⠸⠌⠮⡤⢬⢔⡴⣔⢴⢴⣼⣤⣑⣈⡂⡣⢓⠭⢣⢣⢑⢨⠐⡁⢒⢐⠨⠨⠀⢂⡁⣖⠼⡔⡎⡖⡕⡕⡖⢆⢇⢎⢖⢕
⠂⠕⠐⡐⢈⠂⡑⢈⠢⠑⡀⠂⠌⡂⠅⡁⠀⠠⠑⠄⠅⡂⢑⠠⠑⠁⠂⠄⠡⠈⠌⡘⠌⡊⠜⢘⠨⠪⠪⠪⢙⠕⠠⠂⠢⠡⠁⠊⠄⠡⠁⠂⠂⠀⡈⢀⢎⠣⡱⢘⠘⠌⡊⠔⠨⢂⠅⡑⠐⡐⠡⠁
⠀⠀⠁⠀⠀⠀⠀⠀⠀⠀⠀⠁⠀⠄⠀⠀⠁⠀⠀⠈⠀⠀⠀⠀⠈⠀⠀⠐⠀⠠⠀⠀⠀⡀⠈⠀⠈⠈⠈⠀⡀⠁⡁⠄⡢⠀⡂⡈⠀⡁⠀⠂⠆⠅⠊⡐⠠⠁⡐⠀⢈⠐⠀⠌⠐⠀⠠⠀⠀⠀⢀
⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠐⠀⠐⠀⠁⠀⠀⠀⠄⠀⢁⠐⠀⠠⠀⠐⠈⢀
```

Picture: © 2026 André Stiebitz · [CC BY 4.0](LICENSES/CC-BY-4.0.txt) · [spleen/bilder/glienicker-see.txt](spleen/bilder/glienicker-see.txt)

> A map is not the territory it represents, but, if correct, it has a similar structure to the territory, which accounts for its usefulness.
>
> — Alfred Korzybski, Science and Sanity, 1933
