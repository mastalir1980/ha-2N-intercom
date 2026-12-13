# Přehled projektu ha-2n-intercom

Vstupní bod do projektu: co to je, z jakých částí se skládá a jak vypadá cesta změny od
nápadu po `main`. Podrobnosti jsou v odkazovaných dokumentech. Pravidla pro agenty jsou
v [`CLAUDE.md`](../CLAUDE.md) a [`.github/copilot-instructions.md`](../.github/copilot-instructions.md).

## 1. Co to je

- **Integrace:** Home Assistant custom component (HACS) pro 2N IP interkomy, doména `2n_intercom`.
  Python bez externích závislostí, `iot_class: local_push`, quality scale `platinum`.
  Verze v [`manifest.json`](../custom_components/2n_intercom/manifest.json), historie v [`CHANGELOG.md`](../CHANGELOG.md).
- **Repo:** `github.com/mastalir1980/ha-2N-intercom`, fork spravovaný s `@savek-cc`. Repo je **veřejné**.
- **Co umí:** kamera (MJPEG + RTSP), snímek z okamžiku zvonění, zvonek a stav hovoru, relé jako dveře / brána / spínače,
  IO vstupy, SIP registrace, access control události, služby `answer_call`, `hangup_call`,
  `grant_access`. Uživatelský popis v [`README.md`](../README.md).
- **Jak funguje:** stav přichází událostmi z log kanálu 2N (`/api/log/subscribe` + `/api/log/pull`),
  polling (60 s) je jen záchranná síť. Detail v [`ARCHITECTURE.md`](ARCHITECTURE.md),
  2N endpointy a zvláštnosti firmwaru v [`API_REFERENCE.md`](API_REFERENCE.md).

## 2. Stroje a agenti

| Kde | Co tam běží | K čemu |
|---|---|---|
| **Mac (Jan)** | repo, VS Code + Copilot (agent mode), Claude (Cowork, shell na Macu), `e2e/e2e.sh` | analýza, ruční vývoj, review, E2E na working tree |
| **VM** (mimo lokální síť) | Hermes, headless kodér `ha2n-run-task` (Copilot CLI v pískovišti) | z připraveného úkolu udělá PR, [`tools/coder/README.md`](../tools/coder/README.md) |
| **GitHub** | repo, ruleset na `main`, checky `e2e-pi`, `hassfest`, `HACS` | jediný kanál mezi VM a lokální sítí, žádná VPN |
| **Raspberry Pi** | self-hosted runner `ha2n-pi`, staging HA (`:8124`), noční běh, produkční HA (`:8123`, nikdy se nemění) | E2E proti skutečnému interkomu, [`e2e/ci/README.md`](../e2e/ci/README.md) |
| **Interkom** | skutečný 2N interkom, fw 3.x, HTTPS | ground truth pro E2E; CI používá účet jen pro čtení |

| Agent | Role | Smí | Nesmí |
|---|---|---|---|
| **Grooming agent** (Claude, plánovaný běh) | příprava zadání | jednou za čas projde roadmapu, issues a Jiru a připraví jeden návrh úkolu v soukromém plánovacím repu | zakládat úkoly ready pro Copilota bez Janova „ber“, psát do issues bez souhlasu |
| **Claude** | analytik, tech lead | analýza, issues v Jiře (projekt `HA2N`), plány, triage E2E, review, `docs/*` | psát kód bez Janova pokynu, commitovat a pushovat bez pokynu |
| **Copilot** (headless na VM) | programátor kódu integrace | issues se štítkem `exec-koder`: implementace, unit + E2E testy, dokumentace | měnit chráněné cesty, mergovat |
| **Copilot** (VS Code na Macu) | programátor nástrojů pipeline | issues se štítkem `manual-path` (`.github/`, `e2e/ci/`, `tools/coder/` …) | mergovat |
| **Hermes** (VM) | spouštěč a hlásič | čte a zapisuje Jiru (Atlassian MCP), `ha2n-run-task --task-stdin`, `ha2n-task-status`, zprávy Janovi | číst tokeny, mergovat |
| **Jan** | vlastník | zadání, merge, release, relé testy | |

## 3. Pipeline

```mermaid
flowchart LR
  SRC[roadmapa, GitHub issues,<br/>Jira, E2E bugy] --> GR[Grooming agent<br/>plánovaný běh]
  GR --> DR[návrh v soukromém<br/>plánovacím repu]
  DR --> J0([Jan: iterace nad návrhem])
  J0 -- upravit --> DR
  J0 -- ber --> C
  J1([Jan: vlastní téma]) --> C[Claude: analýza + issue v Jiře HA2N<br/>exec-koder, Definition of Ready]
  C --> JI[(Jira HA2N)]
  JI --> J2([Jan: vezmi HA2N-N]) --> H[Hermes na VM<br/>snapshot issue]
  H --> K[ha2n-run-task --task-stdin<br/>ready check]
  K --> S[pískoviště: Copilot CLI<br/>unit testy + validate.py]
  S --> G{patch OK?<br/>chráněné cesty, velikost}
  G -- ne --> STOP[stopped: ruční cesta<br/>VS Code na Macu + e2e.sh wip]
  G -- ano --> PR[push + PR, štítek agent]
  PR --> CH{checky<br/>e2e-pi, hassfest, HACS}
  CH -- červené --> FIX[log zpět Copilotovi<br/>max. 3 kola] --> CH
  CH -- zelené --> RV{review druhým modelem}
  RV -- approve --> DONE[close.json: cílový stav<br/>a důkazy ke kritériím]
  DONE --> AM{auto-merge?<br/>/etc/ha2n-coder/automerge}
  AM -- ne / odmítnuto --> R([Jan: review přes Claude]) --> M2([Jan: merge]) --> MAIN[(main)]
  AM -- ano --> M3[kodér: merge] --> MAIN
  MAIN --> HC[Hermes: stav a důkazy<br/>do issue v Jiře] --> JI
  CH -. e2e-pi .-> PI[Pi runner: zámek, deploy na staging,<br/>pytest read-only, očištěný souhrn]
```

Kroky v kulatých rámečcích dělá Jan.

**Auto-merge (TASK-46, opt-in):** jen když existuje `/etc/ha2n-coder/automerge` (root, `install-vm.sh` ho nevytváří).
Kodér pak mergne vlastní PR, když jsou všechny checky včetně `e2e-pi` zelené na hlavním commitu a review druhým modelem
dalo `approve` (`gh pr merge --merge --match-head-commit --delete-branch`), zapíše stav `merged` a sám nic dalšího nespouští; issue v Jiře uzavře Hermes
(automatický výběr dalšího issue přidává HA2N-33). Nikdy nemerguje: bez nastaveného review modelu, úkoly se štítkem `release` nebo
`manual-path`, PR sahající na chráněné cesty, PR, které neotevřel ten běh. Odmítnutý merge = stav `green`, důvod v komentáři
PR, žádné opakování. Jan dál ověřuje *To Test* na zařízení a merguje/taguje release.

### Grooming (fáze 0)

Zadání se nevymýšlí ad hoc, ale připravuje a iteruje. Grooming agent je plánovaná úloha Claude
(denně 17:51, běží proti repu na Janově Macu). Návrh připraví **jen když je fronta kodéra prázdná**
(žádné issue *To Do* se štítkem `exec-koder` a hotovými závislostmi) a žádný předchozí návrh nečeká na odpověď.
Návrh přijde do nové konverzace v projektu Claude a iteruje se v ní. Stav (rozpracovaný návrh,
odložené položky, historie) drží v gitignorovaném `e2e/state/grooming.json`. Postup:

1. **Projde zdroje:** roadmapu, návrhy a seznam vylepšení v soukromém plánovacím repu, otevřené GitHub issues,
   issues v Jiře, bugy z E2E triage.
2. **Vybere jednoho kandidáta:** priorita a doporučené pořadí v roadmapě, poptávka z issues, hotové
   závislosti, velikost na jeden PR, bugy a bezpečnost před funkcemi. Hlídá duplicity s existujícími úkoly.
3. **Připraví návrh v soukromém plánovacím repu:** proč teď a odkud (ID z roadmapy, číslo issue), současné
   a cílové chování, návrh kritérií, odhad velikosti, nejvýš tři otevřené otázky, dva náhradní kandidáti.
   Když issue řeší existující funkce, navrhne místo úkolu odpověď do issue.
4. **Iteruje s Janem.** Najednou je rozpracovaný jen jeden návrh. Na „ber“ se z návrhu stane soběstačné issue v Jiře (jen pro nejbližší verzi),
   doplní se Definition of Ready a štítek `exec-koder`; na „odlož“ zůstane návrh s poznámkou proč.
5. **Udržuje Jiru:** upozorní na issues, které už nejsou aktuální nebo ready (např. částečně hotové).

Změny issues jdou přímo do Jiry, do repa nic. Do GitHub issues agent nic nepíše bez Janova souhlasu.

### Dvě cesty změny

| Cesta | Kdy | Jak |
|---|---|---|
| **Headless** (VM) | běžný kód integrace, testy, dokumentace | Hermes → `ha2n-run-task --task-stdin` → PR → checky → review → Jan mergne (nebo kodér s opt-in auto-merge) |
| **Ruční** (Mac, issues se štítkem `manual-path`) | změny v chráněných cestách: `.github/`, `e2e/ci/`, `e2e/scripts/`, `e2e/run.sh`, `e2e/nightly.sh`, `e2e/e2e.sh`, `e2e/staging/`, `tools/coder/`, `CLAUDE.md`, `backlog/config.yml` | Copilot ve VS Code, `bash e2e/e2e.sh wip`, PR, review, merge. Změny `e2e/ci/` a `tools/coder/` se projeví až po ruční instalaci na Pi / VM |

## 4. Životní cyklus úkolu

| Stav / krok | Kdo | Co se děje |
|---|---|---|
| Návrh (grooming) | grooming agent → Jan | návrh úkolu v soukromém plánovacím repu, iterace s Janem, dokud nemá otevřené otázky; pak „ber“ (vznikne issue v Jiře) nebo „odlož“ |
| Analýza | Claude | čte kód, `docs/*`, E2E reporty, 2N API; odliší fakta od hypotéz |
| *Proposal* → *To Do*, `exec-koder` | Claude, Jan | úkol splňuje Definition of Ready (`CLAUDE.md`): popis s důkazy, testovatelná kritéria, plán, reference, priorita, žádné otevřené otázky |
| *In Progress* | kodér (přes Hermese) | větev `ha2n-<n>-…`, jeden úkol = jedna větev = jeden PR |
| *To Test* | kodér → Jan | mergnuto na `main`, automatické testy zelené, čeká na Janovo ověření na skutečném zařízení (zvonění tlačítkem, relé, Control4; štítek `manual-close`) |
| *Done* | Hermes / Jan | po zelených checkách a schválení kodér zapíše `close.json`; po merge (Jan, nebo kodér s opt-in auto-merge) Hermes v Jiře odškrtne prokázaná kritéria, přidá důkazy a nastaví stav. Z *To Test* na *Done* až po Janově ověření. Rodičovské úkoly se zavírají ručně |

### Verze

- **Verze = Fix version v Jiře** (`v1.6.1`, `v1.7.0`, …). Každé issue pro uživatele dostane při založení nejbližší nevydanou verzi, issues na nástrojích pipeline žádnou.
- **PR se mergují na `main` průběžně.** Uživatelé přes HACS instalují GitHub releasy, ne `main`, takže na `main` vzniká příští verze.
- **Uzavření verze:** všechny úkoly milníku jsou *Done* (Jan projde *To Test* a jednou pustí `e2e.sh relays`) → úkol `Release vX.Y.Z` (kodér) zvedne verzi v `manifest.json` a sepíše `CHANGELOG.md` → Jan mergne, vytvoří GitHub release a ve Jiře verzi označí jako vydanou.

Chyby z E2E zakládá triage jako issues typu Bug se štítkem `e2e` ([`e2e/agent/triage.md`](../e2e/agent/triage.md);
do sloučení HA2N-34 ještě do Backlog.md). Backlog.md je od 2026-12-13 vyřazený, `backlog/` je jen archiv (odstraní ho HA2N-36).

## 5. Kontroly kvality

| Kontrola | Kde běží | Kdy |
|---|---|---|
| Unit testy `python3 -m unittest discover -s tests -t tests` | Mac, pískoviště VM | před každým PR (Python 3.12+) |
| `python3 validate.py` | Mac, pískoviště VM | před každým PR |
| `hassfest`, `HACS` | GitHub Actions | každý PR |
| `e2e-pi` | runner na Pi, staging HA, read-only účet | každý PR z větve repa od lidí v `E2E_PI_ACTORS` |
| `bash e2e/e2e.sh wip` | Mac → staging na Pi | ruční cesta, povinné před „hotovo“ |
| Noční běh | Pi | jen `main`, když se změnil commit, firmware nebo verze HA |
| `bash e2e/e2e.sh relays` | Mac, u dveří | **jen na Janův výslovný pokyn**, fyzicky spíná relé |

## 6. Bezpečnost v kostce

- Produkční HA (`:8123`) se nikdy nemění. Staging je jen `:8124`, všechny běhy sdílí jeden zámek.
- Tajné hodnoty (`e2e/.env`, `/etc/ha2n-ci/e2e.env`, tokeny na VM) nikdy do logů, úkolů, commitů ani PR.
  Repo je veřejné, ven jde jen očištěný souhrn.
- Interkom v CI: účet jen s *Monitoring*, kód z větve relé nesepne.
- Kodér: Copilot nemá token k repu, ven jde jen patch; orchestrátor odmítne chráněné cesty a velké patche.
- `main`: jen přes PR, žádný force push. **Merge dělá Jan**, kromě opt-in auto-merge kodéra (TASK-46, viz sekce 3):
  ten vyžaduje zelené checky na hlavním commitu a `approve` od druhého modelu a nikdy se netýká release, `manual-path`
  ani chráněných cest. Pozor: runner na Pi je ve fázi 1, kód z větve může ovlivnit výsledek `e2e-pi`, proto je auto-merge
  vypnutý, dokud Jan nevytvoří `/etc/ha2n-coder/automerge`.
- Změny `.github/`, `e2e/ci/`, `tools/coder/` vždy reviewuje Jan (`.github/CODEOWNERS`).

## 7. Běžné úkony

| Chci | Příkaz / postup |
|---|---|
| Nový úkol z nápadu nebo issue | řeknu Claudovi; založí issue v Jiře HA2N (*Proposal*, po vyjasnění *To Do*) |
| Pustit kodéra | Hermesovi „vezmi HA2N-N“ (Hermes složí snapshot a spustí `ha2n-run-task --task-stdin HA2N-N`) |
| Zapnout / vypnout automatický start kodéra | na VM `sudo touch /etc/ha2n-coder/autostart` / `sudo rm /etc/ha2n-coder/autostart` (podrobnosti a denní limit v `tools/coder/README.md`) |
| Zapnout / vypnout auto-merge kodéra | na VM `sudo touch /etc/ha2n-coder/automerge` / `sudo rm /etc/ha2n-coder/automerge` |
| Stav kodéra | `sudo -n -u ha2n-coder /usr/local/bin/ha2n-task-status` (`--list` = přehled s kredity) |
| Otestovat rozpracovanou změnu | `bash e2e/e2e.sh wip` |
| Poslední výsledek E2E | `bash e2e/e2e.sh report` |
| Review PR | požádám Claude o review proti kritériím úkolu |
| Po změně `e2e/ci/` | na Pi `git pull --ff-only && sudo bash e2e/ci/install-pi.sh` |
| Po změně `tools/coder/` | na VM `git pull` v instalačním klonu a `sudo bash tools/coder/install-vm.sh hermes` |
| Release | verze v `manifest.json` + `CHANGELOG.md` (release úkol), relé test u dveří |

## 8. Mapa dokumentace

| Dokument | Obsah |
|---|---|
| [`CLAUDE.md`](../CLAUDE.md) | pravidla, role, mapa kódu, Definition of Ready / Done |
| [`ARCHITECTURE.md`](ARCHITECTURE.md) | komponenty integrace, tok dat, životní cyklus |
| [`API_REFERENCE.md`](API_REFERENCE.md) | 2N endpointy a zvláštnosti firmwaru |
| [`e2e/README.md`](../e2e/README.md) | E2E pipeline z Macu, staging, noční běh |
| [`e2e/ci/README.md`](../e2e/ci/README.md) | runner na Pi, bezpečnostní model, instalace |
| [`tools/coder/README.md`](../tools/coder/README.md) | headless kodér na VM, tokeny, cena běhů |
| [`README.md`](../README.md), [`INSTALLATION.md`](../INSTALLATION.md) | uživatelská dokumentace |
