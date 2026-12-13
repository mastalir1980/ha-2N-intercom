# E2E pipeline — ha-2n-intercom

Automatické ověření integrace na **skutečném HA a skutečném interkomu**. Běží na Macu,
nasazuje na **staging HA** na Raspberry Pi a chyby zakládá jako bugy v Backlog.md.

```
Mac (e2e/e2e.sh run / launchd 03:30)
 ├─ 1. unit testy + validate.py            (lokálně)
 ├─ 2. deploy git ref ──ssh──▶ Pi: ~/ha-staging  (HA kontejner ha-staging, port 8124)
 │                                   └─ 2N integrace ──HTTPS─▶ 2N interkom (fw 3.x)
 │     + úklid osiřelých entit z deploye jiné větve (scripts/prune_orphans.py)
 ├─ 3. pytest e2e/tests: stav v HA  ⇄  přímé dotazy na 2N API (ground truth)
 └─ 4. při chybě: claude -p (agent/triage.md) ─▶ backlog task create/edit  (type bug, label e2e)
```

Produkční HA na Pi (port 8123) pipeline **nikdy nemění**.

## Bezpečnost

| Běh | Co dělá s interkomem |
|---|---|
| `e2e/e2e.sh run`, `e2e/e2e.sh wip`, noční běh | jen čte (stav relé, IO, SIP, snapshot, reload entry) |
| `e2e/e2e.sh relays` | **fyzicky spíná** relé z `E2E_RELAY_NUMBERS`, s potvrzením |

Agent smí jen číst soubory a volat `backlog` + read-only `git`. Kód neupravuje.

## Jednorázové nastavení

1. `e2e/e2e.sh setup` — venv (závislosti E2E z `e2e/requirements.txt` i unit testů z
   `tests/requirements.txt`, protože pipeline pouští unit testy stejným venv), Backlog.md CLI,
   vytvoří `e2e/.env`. Když ve venv závislost unit testů chybí, fáze `unit` skončí hláškou se
   jménem souboru a příkazem k instalaci; stačí znovu pustit `e2e/e2e.sh setup`.
2. Vyplň `e2e/.env`: `PI_SSH` (funkční `ssh` bez hesla, klíč), IP a účet interkomu, čísla relé
   pro ruční test. Na interkomu použij **vlastní HTTP API účet** (např. `e2e`, *Services → HTTP API →
   Accounts*), ne admin účet webu. Potřebná práva:
   - **čtení (monitoring):** System, Switch, I/O, Phone/Call, Camera, Logging (události);
   - **ovládání (control):** System, Switch, I/O, Phone/Call — bez Switch control nejde ruční test relé.
     System - Control je potřeba pro `/api/dir/query` (jména uživatelů pro grant-access,
     E2E kontrola z TASK-48).
   Konfiguraci interkomu pipeline nemění. Pokud má interkom vypnuté HTTP (jen HTTPS), nech
   `INTERCOM_PROTOCOL=https`. Chybějící právo se v testech projeví jako `401` / `PermissionError`.
   Po změně účtu spusť `e2e/e2e.sh reset-entry`, aby si staging HA vzal nové údaje.
3. `e2e/e2e.sh bootstrap` — na Pi založí `~/ha-staging`, spustí staging HA, provede onboarding
   (uživatel `e2e`), uloží long-lived token do `.env` a přes config flow přidá interkom.
4. `e2e/e2e.sh run` — první běh.
5. `e2e/e2e.sh schedule` — noční běh v 03:30 (jen když přibyl commit na některé větvi `origin`,
   změnila se množina větví, firmware interkomu nebo vyšla nová verze HA; `origin/main` běží první).

## E2E pro každý PR na Pi (CI runner)

Větve z repa se testují i automaticky: self-hosted runner na Pi spustí E2E pro každý PR
a výsledek dá k PR jako check `e2e-pi`. Instalace, bezpečnostní model a první experiment
jsou v [`ci/README.md`](ci/README.md). Mac, noční běh i CI sdílejí jeden zámek stagingu,
takže když staging zrovna testuje něco jiného, běh počká.

### Staging deployment ownership

Both `scripts/deploy.sh` (Mac `wip`/`run` and nightly) and the CI helper
`ci/ha2n-staging` write `custom_components/2n_intercom` only as root inside a
throwaway container of the staging HA image, never directly on the Pi host.
After stopping staging, one container with `--network none` and only the staging
config mounted at `/config` removes the old integration, creates
`custom_components`, extracts the archive and writes `.e2e_deployed.json`.
Root ownership of `custom_components` is expected; do not work around it with
host-side `chown`. Both committed-ref and working-tree archives use this path.
Staging is then recreated and checked for readiness. With `deploy.sh --no-restart`,
staging is still stopped before extraction but is not started again.

## Denní použití

| Příkaz | Kdy |
|---|---|
| `e2e/e2e.sh wip` | otestovat rozpracovanou změnu (working tree) |
| `e2e/e2e.sh run` | otestovat HEAD |
| `e2e/run.sh --ref main` | konkrétní větev/commit |
| `e2e/e2e.sh relays` | před releasem, ručně, u dveří |
| `e2e/e2e.sh report` | poslední výsledek + co agent založil |
| `/e2e` v Claude Code (jednou: `e2e/e2e.sh install-slash-command`) | totéž interaktivně, agent rovnou hlásí task id |

Reporty: `e2e/reports/<čas>/` (`summary.json`, `context.json` s verzemi HA a firmwaru,
`junit.xml`, logy, `triage.md`). `e2e/reports/latest` ukazuje na poslední běh.

The telephony regression checks require SIP registration and call state sensors
to exist and match the independent 2N API. The SIP fixture enables the diagnostic
sensor on staging (reloading the entry if needed) and leaves it enabled for later
runs, rather than skipping its state comparison. This does not change the
intercom configuration or place, answer, or hang up calls.

## Úklid osiřelých entit (staging sdílí všechny větve)

Noční běh nasazuje na jeden staging HA postupně všechny větve. Větev s platformou navíc
(např. `lock.py`) zanechá v entity registry entity, které HA po dalším deployi obnoví jako
`unavailable` s atributem `restored: true` — a `test_entities_available` by pak padal na
znečištěném prostředí, ne na chybě integrace.

Proto `run.sh` po deployi a před pytestem spustí `scripts/prune_orphans.py`: počká, až je
2N entry `loaded`, a z registry smaže entity e2e entry, které mají `restored: true` **a** jejichž
doména nemá v právě nasazeném kódu modul `<doména>.py` (podle `git ls-tree` refu, u `wip`
podle working tree). Obnovené entity platformy, která v kódu je, se **nemažou** — skutečná
regrese (integrace přestala entitu vytvářet) musí dál shodit test.

Smazané `entity_id` jsou v `prune.log`, `pruned_entities.json` a v `context.json` pod
`pruned_entities`. Chyba úklidu běh nezastaví (zapíše se jako `pruned_entities_error`).
Offline testy logiky: `python3 -m unittest discover -s e2e/unit -t e2e`.

## Přidání testu k nové funkci

Každá nová funkce = test v `e2e/tests/` ve stylu „HA říká X ⇄ 2N API říká X“.
Čtecí testy jsou default; cokoli, co fyzicky něco spíná, označ `@pytest.mark.relay`.
Klient na 2N (`e2elib/twon.py`) je schválně nezávislý na `api.py` integrace.

## Řešení potíží

- **deploy visí na ssh** — `ssh $PI_SSH true` musí projít bez hesla (BatchMode).
- **staging HA po resetu nechce token** — smaž `HA_TOKEN` v `.env` a spusť `e2e/e2e.sh bootstrap`.
- **úplně čistý staging** — na Pi `cd ~/ha-staging && docker compose down && rm -rf config/.storage`,
  pak smaž `HA_TOKEN` a `HA_E2E_PASSWORD` v `.env` a znovu bootstrap.
