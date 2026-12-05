---
id: TASK-84
title: 'Marketplace listing: correct install steps, links, category and connectivity'
status: To Do
assignee:
  - '@copilot'
created_date: '2026-12-05T10:52:00Z'
updated_date: '2026-12-05T10:52:00Z'
labels:
  - docs
milestone: m-4
dependencies: []
references:
  - README.md
  - custom_components/2n_intercom/manifest.json
  - hacs.json
  - validate.py
  - tests/test_release.py
  - .github/workflows/hacs.yml
  - .github/workflows/hassfest.yml
  - >-
    https://raw.githubusercontent.com/home-assistant/core/2026.12.0/homeassistant/components/doorbird/manifest.json
  - >-
    https://raw.githubusercontent.com/home-assistant/core/2026.12.0/homeassistant/components/axis/manifest.json
  - >-
    https://raw.githubusercontent.com/home-assistant/core/2026.12.0/script/hassfest/manifest.py
  - >-
    https://contributors.home-assistant.io/blog/2026/11/25/leave-readme-sections-out-of-the-marketplace/
  - >-
    https://contributors.home-assistant.io/blog/2026/12/03/marketplace-connectivity/
  - https://www.home-assistant.io/blog/2026/11/04/release-202611/
priority: medium
type: task
ordinal: 88000
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
## Why

Since Home Assistant 2026.11, HACS is built into Home Assistant as the **Marketplace** (Settings > Marketplace). This repository (`mastalir1980/ha-2N-intercom`) is in the HACS default repository list, so users find and install the integration there without adding a custom repository. Our public metadata does not reflect that:

- The README tells users to add **another repository** (the `savek-cc` fork) as a HACS custom repository. Following it installs from the fork instead of this repository.
- `manifest.json` sends "Documentation" and "Report issue" links to the fork, so issues land in the wrong tracker.
- The manifest has no `categories` and no `connectivity`, so the Marketplace category filter ("Doorbells & intercoms") and the connectivity filter ("Local network") do not list the integration.
- The Marketplace shows the README on the repository page right below its own install button, so the GitHub-only install steps are in the way there. Home Assistant 2026.12+ hides README sections between `<!-- ha-marketplace:exclude-start -->` and `<!-- ha-marketplace:exclude-end -->`; older versions show the whole README (markers are HTML comments, invisible on GitHub).

## Current (verified on `main`)

- `custom_components/2n_intercom/manifest.json:6` `"documentation": "https://github.com/savek-cc/ha-2N-intercom"`
- `custom_components/2n_intercom/manifest.json:10` `"issue_tracker": "https://github.com/savek-cc/ha-2N-intercom/issues"`
- `custom_components/2n_intercom/manifest.json:4` `"codeowners": ["@mastalir1980", "@savek-cc"]` (stays as is)
- No `categories` key, no `connectivity` key in the manifest; `version` is `1.6.0` (line 19).
- `README.md:166-180`: `## Installation` > `### HACS (recommended)` with steps "Three-dot menu > Custom repositories" and (line 172) "Add `https://github.com/savek-cc/ha-2N-intercom` as an integration", then `### Manual installation` (lines 176-180). No Marketplace path, no exclude markers.
- `README.md:798` (section `## Support`): "Open an issue on the [savek-cc fork](https://github.com/savek-cc/ha-2N-intercom/issues)."
- `README.md:794` (section `## Credits`): credit line that links the `savek-cc` fork. It stays unchanged.
- `hacs.json`: `"homeassistant": "2026.4.0"` (minimum HA version).

## Expected

- Manifest links point to this repository; manifest declares `"categories": ["security_safety.doorbells_intercoms"]` and `"connectivity": ["network"]`.
- README install steps: Marketplace path for HA 2026.11+, HACS steps for older HA, both installing this repository from the default list (no custom-repository step). The install-steps block is wrapped in the Marketplace exclude markers.
- README support link points to this repository issues; the credit line stays.

## Evidence (external, checked 2026-12-05)

- Core manifests at tag 2026.12.0 use exactly these values: `homeassistant/components/doorbird/manifest.json` has `"categories": ["security_safety.doorbells_intercoms"]` and `"connectivity": ["network"]`; `homeassistant/components/axis/manifest.json` has `security_safety.doorbells_intercoms` (plus `security_safety.cameras`) and `"connectivity": ["network"]`.
- Known values at 2026.12.0: `homeassistant/components/homeassistant/strings.json` lists `integration_category.security_safety.subcategory.doorbells_intercoms` ("Doorbells & intercoms") and `integration_connectivity.network` ("Local network").
- hassfest (`script/hassfest/manifest.py` at 2026.12.0): `categories` and `connectivity` are optional schema keys (pattern `^[a-z0-9_]+(\.[a-z0-9_]+)?$`, 1-3 unique categories); for custom integrations an unknown value is a warning (`validate_categories`, `validate_connectivity`). The keys exist in hassfest since 2026.11.0 (not in 2026.10.0).
- HACS action (`hacs/integration`, `custom_components/hacs/validate/integration_categories.py`): an unknown category **fails** the check; `security_safety.doorbells_intercoms` is in its known list (`utils/integration_categories.py`), `network` is in its connectivity list (`utils/integration_connectivity.py`).
- README markers: https://contributors.home-assistant.io/blog/2026/11/25/leave-readme-sections-out-of-the-marketplace/ (from HA 2026.12; older versions show the whole README).
- Connectivity: https://contributors.home-assistant.io/blog/2026/12/03/marketplace-connectivity/ ("Hassfest warns about a value it doesn't know, the HACS action fails on it, and the catalog leaves it out").
- Marketplace location "Settings > Marketplace": HA 2026.11 release notes, https://www.home-assistant.io/blog/2026/11/04/release-202611/
- HACS default list (`hacs/default`, file `integration`) contains `mastalir1980/ha-2N-intercom`.

## Risks

- A misspelled category or connectivity value fails the HACS action (and the catalog drops it): copy the exact strings above, nothing else.
- Do **not** bump `version` in `manifest.json` and do not touch `CHANGELOG.md`; that happens only in the release task (`tests/test_release.py` pins the version to the latest CHANGELOG entry).
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 manifest.json has `"categories": ["security_safety.doorbells_intercoms"]` (only this value) and `"connectivity": ["network"]`, asserted by a unit test [unit]
- [ ] #2 manifest.json `documentation` is `https://github.com/mastalir1980/ha-2N-intercom` and `issue_tracker` is `https://github.com/mastalir1980/ha-2N-intercom/issues`; `codeowners` and `version` are unchanged [unit]
- [ ] #3 README `## Installation` describes the Marketplace path (Settings > Marketplace > search 2N Intercom) for HA 2026.11+ and HACS steps for older HA, both installing this repository; it has no savek-cc and no custom-repository step; the Marketplace, HACS and manual install subsections sit between exactly one `<!-- ha-marketplace:exclude-start -->` and one `<!-- ha-marketplace:exclude-end -->`, with Removing/Reconfiguring/Doorbell migration outside; the Credits line linking the savek-cc fork is unchanged [unit]
- [ ] #4 README `## Support` links `https://github.com/mastalir1980/ha-2N-intercom/issues` and no longer links the savek-cc fork [unit]
- [ ] #5 `python3 validate.py` and the full unit suite are green; the PR diff touches only `README.md`, `custom_components/2n_intercom/manifest.json` and the new `tests/test_listing_metadata.py` (no CHANGELOG, no version bump) [unit]
- [ ] #6 The `hassfest` and `HACS` PR checks are green on the PR head [unit]
- [ ] #7 After the next release, the Marketplace page of the integration shows no install-steps block, and the Marketplace filters Doorbells & intercoms and Local network both list the integration [jan]
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
Scope: `custom_components/2n_intercom/manifest.json`, `README.md`, one new unit test file. Nothing else.

1. `custom_components/2n_intercom/manifest.json`
   - Line 6: `"documentation": "https://github.com/mastalir1980/ha-2N-intercom"`.
   - Line 10: `"issue_tracker": "https://github.com/mastalir1980/ha-2N-intercom/issues"`.
   - Add `"categories": ["security_safety.doorbells_intercoms"]` (only this one value) and `"connectivity": ["network"]`. Keep the existing order convention (`domain`, `name` first, then alphabetical): `categories` goes between `name` and `codeowners`, `connectivity` between `config_flow` and `documentation` (same order as core `doorbird/manifest.json`).
   - Do not change `codeowners`, `version` (`1.6.0`), `ssdp`, `homekit`, `iot_class`, `integration_type`, `quality_scale`, `requirements`, `loggers`.

2. `README.md`, section `## Installation` (currently lines 166-180)
   - Keep the `## Installation` heading (INSTALLATION.md:17 links `README.md#installation`).
   - Replace `### HACS (recommended)` and its five steps with:
     - `### Home Assistant Marketplace (Home Assistant 2026.11 and newer)`: Settings > Marketplace > search **2N Intercom** > install > restart Home Assistant > Settings > Devices & Services > **+ Add Integration** > 2N Intercom.
     - `### HACS (Home Assistant before 2026.11)`: open HACS > search **2N Intercom** (it is in the HACS default list, no custom repository needed) > download > restart Home Assistant > add the integration as above.
     - Both paths install this repository; no step adds the `savek-cc` fork or any custom repository.
   - Keep `### Manual installation` (lines 176-180) as it is.
   - Put `<!-- ha-marketplace:exclude-start -->` on its own line directly after the `## Installation` heading and `<!-- ha-marketplace:exclude-end -->` on its own line directly after the last step of `### Manual installation`, so the Marketplace, HACS and manual install subsections are hidden on the Marketplace page. `### Removing the integration`, `### Reconfiguring or re-authenticating` and `### Doorbell migration in v1.5.0 (breaking change)` stay **outside** the markers (they are useful on the Marketplace page). Exactly one start and one end marker in the file, start before end, not inside a code block.
   - `## Support` (line 796-798): "Open an issue in this repository: https://github.com/mastalir1980/ha-2N-intercom/issues" (Markdown link to that URL, no `savek-cc` link in this section).
   - `## Credits` (line 794): unchanged, including the `savek-cc` link.
   - Do not change any other README section: `tests/test_release.py` (`ReleaseDocumentationTests`) asserts many README/INSTALLATION phrases; none are in the install or support section, but keep the rest untouched.

3. New unit test `tests/test_listing_metadata.py` (style of `tests/test_release.py`: plain `unittest`, `from _stubs import INTEGRATION_DIR, REPO_ROOT`, read files with `encoding="utf-8"`, no HA imports, no network). Suggested cases:
   - `test_manifest_marketplace_metadata`: `categories == ["security_safety.doorbells_intercoms"]`, `connectivity == ["network"]`.
   - `test_manifest_links_point_to_this_repo`: `documentation == "https://github.com/mastalir1980/ha-2N-intercom"`, `issue_tracker == "https://github.com/mastalir1980/ha-2N-intercom/issues"`, `codeowners == ["@mastalir1980", "@savek-cc"]`.
   - `test_readme_install_section`: slice README from `## Installation` to `### Removing the integration`; it contains `Settings → Marketplace` (or the exact arrow style used) and `HACS`; it contains no `savek-cc` and no `Custom repositories`; exactly one start marker and one end marker in the whole README, start index < manual-install heading index < end index < index of `### Removing the integration`.
   - `test_readme_support_and_credits`: the `## Support` section contains `https://github.com/mastalir1980/ha-2N-intercom/issues` and no `savek-cc`; the `## Credits` section still contains `https://github.com/savek-cc/ha-2N-intercom`.
   Do not add these checks to `test_release.py` (the release task rewrites its version tests).

4. Do not change `validate.py`: it reads only `requirements`, `iot_class`, `integration_type`, `config_flow`, `version` (`check_manifest_compliance`), `homekit` (`check_homekit_in_manifest`) and `hacs.json` (`check_hacs_min_ha_version`); it does not reject extra keys, so the new keys pass unchanged.

5. Verify: `python3 validate.py`; `python3 -m unittest discover -s tests -t tests` (needs Python 3.12+ and `tests/requirements.txt`). The PR checks `hacs.yml` (`hacs/action@main`, category integration) and `hassfest.yml` (`home-assistant/actions/hassfest@master`) run on this PR because it changes files outside `backlog/` and `docs/`; do not edit either workflow.

Compatibility with the minimum HA version (`hacs.json` `2026.4.0`):
- Verified: HA 2026.4.0 `homeassistant/loader.py` loads `manifest.json` with plain `json_loads` (no schema), so unknown keys are ignored at runtime on 2026.4-2026.10.
- Verified: the HACS integration manifest schema (`INTEGRATION_MANIFEST_JSON_SCHEMA` in `hacs/integration` `utils/validate.py`) allows extra keys.
- Verified: hassfest of HA 2026.4.0 would reject the new keys (its `INTEGRATION_MANIFEST_SCHEMA` has no `extra=` and no `categories`/`connectivity`), but CI does not run that version: the hassfest action runs the untagged `ghcr.io/home-assistant/hassfest` image.
- Verified: the current `latest` hassfest image was built on 2026-12-02, after HA 2026.11.0 (the first release whose hassfest knows both keys). Inferred, not proven: it therefore accepts both keys. If hassfest fails on "extra keys not allowed", report it in the PR instead of removing the keys.

Out of scope (do not touch): `CHANGELOG.md`, manifest `version`, `INSTALLATION.md` (it has no custom-repository step, only a link to `README.md#installation` at line 17), `codeowners`, other `savek-cc` mentions (`IMPLEMENTATION_SUMMARY.md`, `docs/*.excalidraw`, `docs/_gen_excalidraw.py`), the "If you installed via HACS" sentence in `### Removing the integration`, `.github/`, `validate.py`, `hacs.json`.
<!-- SECTION:PLAN:END -->

## Implementation Notes

<!-- SECTION:NOTES:BEGIN -->
External facts (core manifests, hassfest, HACS validators, Marketplace docs) checked on 2026-12-05. Unverified: which HA version the untagged hassfest image (built 2026-12-02) is built from; whether the HACS action validates connectivity (its validate/ folder has no connectivity check today, the docs say it fails on unknown values).
<!-- SECTION:NOTES:END -->
