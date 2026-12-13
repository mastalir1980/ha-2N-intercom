# Headless kodér na virtuálu (TASK-23)

Druhá polovina autonomní pipeline. Na tvůj pokyn („vezmi TASK-12“) udělá virtuál z připraveného
Backlog úkolu PR. E2E na Pi (check `e2e-pi`, TASK-22) ho pak otestuje. **Merguješ ty**, kromě opt-in
auto-merge (TASK-46, viz *Auto-merge*).

```
ty → Hermes (VM): „vezmi TASK-12“
  sudo -u ha2n-coder ha2n-run-task TASK-12          (orchestrátor, má token k repu)
    ├─ kontrola: úkol je To Do, přiřazený @copilot, závislosti hotové
    ├─ sudo -u ha2n-copilot sandbox.sh …             (pískoviště, BEZ tokenu k repu)
    │    čistý klon → Copilot CLI implementuje → unit testy / validate.py (Python 3.12)
    │    → ven jde jen patch
    ├─ patch: žádné chráněné soubory, max. 40 souborů / 2500 řádků → větev task-12-… z main
    ├─ push + PR (štítek agent) pod tvým účtem
    ├─ čeká na checky (e2e-pi, hassfest, HACS) → když padnou, log jde zpět Copilotovi (max. 3 kola)
    └─ zelené checky → nezávislé review druhým modelem (TASK-33) → komentář v PR s verdiktem;
       blokující nálezy jdou zpět kodéru (1 kolo `review-fix-1`) → checky → znovu review
    └─ jen s /etc/ha2n-coder/automerge: approve → merge vlastního PR → jednou `--next`
  → stav: ha2n-task-status   → Hermes ti napíše výsledek (včetně verdiktu review) a odkaz na PR
```

## Bezpečnost

| Kdo | Co smí | Co nesmí |
|---|---|---|
| `hermes` | spustit `ha2n-run-task` a `ha2n-task-status` (sudo) | číst tokeny, sahat do klonů |
| `ha2n-coder` (orchestrátor) | token k repu, git push, `gh pr create/comment`, `gh pr merge` (jen s auto-merge) | spouštět kód z repa; volá jen git, gh, backlog |
| `ha2n-copilot` (pískoviště) | Copilot, editace kódu, testy | token k repu; `git push`, `gh` a `url` má Copilot zakázané |

- **Token k repu** (fine-grained, jen `ha-2N-intercom`): Contents + Pull requests RW, **bez Workflows
  a Administration**. Na `.github/workflows/` nesáhne a nastavení repa nezmění.
- **Token pro Copilot:** jen *Copilot Requests*, žádná práva k repům.
- **Chráněné cesty** v patchi zastaví běh ještě před pushem: `.github/`, `e2e/ci/`, `e2e/scripts/`,
  `e2e/run.sh`, `e2e/nightly.sh`, `e2e/e2e.sh`, `e2e/staging/`, `tools/coder/`, `CLAUDE.md`,
  `backlog/config.yml`.
- **Kodér bez `/etc/ha2n-coder/automerge` nikdy nemerguje.** Na `main` nastav ruleset bez výjimek (níž), pak
  token do `main` nepushne ani omylem; merge jde vždycky přes PR.
- Copilot si může upravit testy tak, aby prošly. Proto každé PR kodéra prochází nezávislým review
  druhým modelem (viz níž); Claude reviewuje navíc na tvůj pokyn. Auto-merge je jen opt-in a jen po `approve`.

## Instalace (jednorázově, jako uživatel se sudo)

```bash
git clone https://github.com/mastalir1980/ha-2N-intercom.git ~/ha-2n-intercom-install
cd ~/ha-2n-intercom-install
sudo bash tools/coder/install-vm.sh hermes
sudo ha2n-coder-set-token repo       # vlož token ha2n-coder-repo (nezobrazí se)
sudo ha2n-coder-set-token copilot    # vlož token copilot-cli-vm
sudo bash tools/coder/install-vm.sh hermes   # podruhé: self-check už vidí tokeny
```

**Model:** bez nastavení používá Copilot svůj výchozí model. Konkrétní model nastavíš jako root:
`echo <model-id> | sudo tee /etc/ha2n-coder/model`. Seznam ID modelů: `copilot help config` (u klíče `model`). Úroveň reasoningu: `echo high | sudo tee /etc/ha2n-coder/effort`
(none, minimal, low, medium, high, xhigh, max).
Pískoviště se před každým během maže, takže model vybraný ručně v Copilotu se neudrží. Platí jen tenhle soubor.

**Cena běhů (AI Credits):** Copilot na konci každého volání vypíše řádky `AI Credits` a `Tokens`
(proto kodér nepoužívá přepínač `-s`, ten by je potlačil). Po každém volání z nich `ha2n-run-task`
zapíše jeden řádek do `/var/lib/ha2n-coder/cost.csv`. Soubor zůstává jen na VM, nikdy se nepushuje
ani nedává do komentářů u PR (repo je veřejné).

| Sloupec | Význam |
|---|---|
| `time`, `run`, `task` | kdy, které id běhu, který úkol |
| `label` | `implement`, `local-fix-N` (opravy po lokálních bránách), `ci-fix-N` (opravy po červených checkách), `review-N` (volání reviewera) nebo `review-fix-1` (oprava po review) |
| `model`, `effort` | co bylo nastaveno v `/etc/ha2n-coder/model` a `/etc/ha2n-coder/effort` (u `review-N` z `review-model` a `review-effort`; prázdné = výchozí) |
| `ai_credits`, `duration` | spotřeba a doba, jak je Copilot vypsal |
| `tokens_in`, `tokens_out` | tokeny; Copilot je zaokrouhluje (14,9k = 14900) |

Ceny jsou v kreditech, přepočet na peníze závisí na tvém tarifu. Když Copilot souhrn nevypíše,
řádek se zapíše s prázdnými hodnotami a běh pokračuje. Součet za běh: `ha2n-task-status --list`
(sloupec `cr`) a `ha2n-task-status <run-id>` (rozpis po voláních).

**Review druhým modelem (TASK-33):** po zelených checkách spustí orchestrátor v pískovišti jedno review
jiným modelem, než který implementoval (doporučení: model Claude ze seznamu Copilot CLI, aby review
pocházelo od jiného výrobce než GPT kodér). Zapíná se souborem, bez něj se review přeskočí
(běh pak končí jako dřív, ve zprávě stojí `review skipped`):

```bash
echo <model-id> | sudo tee /etc/ha2n-coder/review-model     # povinné pro review
echo high       | sudo tee /etc/ha2n-coder/review-effort    # volitelné (stejné hodnoty jako effort)
```

The reviewer receives the task, the full diff against `origin/main` and the rules from `CLAUDE.md`
(architecture, definition of done), and writes this JSON contract:

```text
{verdict: approve|changes,
 findings: [{severity: blocking|minor, file, line, summary}],
 criteria: [{id: 1, status: proven|manual|unproven, evidence: "..."}]}
```

`criteria` must include every task criterion exactly once, including already checked ones, with numeric IDs,
known statuses and string evidence (non-empty for `proven`). `proven` names an objective test/check and its
result; a green suite alone does not prove behaviour it does not cover. A trailing `[unit]`/`[e2e]` verifier
tag requires automated proof; if missing, the criterion adds a blocking finding even if the reviewer says
`approve`. `[tester]`/`[jan]` criteria must be `manual`. Untagged criteria may remain `manual` or `unproven`
without blocking an otherwise correct change.

All reviewer file changes are discarded. Verdict, findings and per-criterion evidence are posted in one PR
comment (no costs or VM data; links, tokens and mentions are sanitized, including evidence later stored in
the task). Invalid/incomplete output is `review failed`, never approval, and no criteria are ticked.
Blocking findings return to the coder for one `review-fix-1` round (separate from the three CI fix rounds),
followed by checks and another review. Task finalization requires `approve` when review is configured.
Review nemá token k repu, `git push`, `gh` ani `url` mají zakázané jako u kodéra.

Aktualizace po změně v `tools/coder/`: `git pull` v instalačním klonu a znovu `install-vm.sh`.

**Verze `backlog.md`:** orchestrátor je ověřený s `backlog.md` **1.48.0** a **1.53.0**. Výstup CLI se mezi
verzemi liší: 1.48 vypisuje řádek `Dependencies: TASK-x` a nezná `--json`; 1.53 má `task view --json` a v `--plain`
místo toho strom `Depends on (…):`. Orchestrátor čte závislosti přednostně z `--json` (pole `dependencies`
a `status` každé závislosti) a jinak z obou textových podob; regresní testy pokrývají všechny tři.
Self-check v `install-vm.sh` vypíše nainstalovanou verzi. Před upgradem na jinou verzi spusť testy orchestrátoru
a na VM zkontroluj `ha2n-run-task --next` se zapnutým `autostart` na úkolu se závislostí.

**Ruleset na `main`** (GitHub → Settings → Rules → Rulesets → New branch ruleset):
- Target: `main`, Enforcement: **Active**, Bypass list: **prázdný**,
- zapnout *Restrict deletions*, *Block force pushes*, *Require a pull request before merging*
  (Required approvals = 0, protože vlastní PR si schválit nemůžeš).

## Jak to používat

- **Připravený úkol** = stav *To Do*, přiřazený `@copilot`, hotové závislosti, bez štítků `on-hold` a `manual-path`,
  splněná Definition of Ready z `CLAUDE.md`. Připravuje ho Claude. Kodér ho vybere sám (viz *Automatický start*).
- Spuštění (Hermes nebo ty v terminálu):
  `sudo -n -u ha2n-coder /usr/local/bin/ha2n-run-task TASK-12`
- Stav: `sudo -n -u ha2n-coder /usr/local/bin/ha2n-task-status` (nebo `--list`).
- Výsledek je vždycky jeden z těchto:
  - `green`: PR s odkazem čeká na review (s auto-merge i s důvodem, proč se nemergnulo),
  - `merged`: kodér PR sám mergnul (auto-merge); ve zprávě je odkaz na PR a co udělal `--next`, run id dalšího
    běhu je v řádku `next=` (prázdný, když se nic nespustilo),
  - `stopped`: s důvodem (úkol není připravený, Copilot narazil na nejasnost, patch sahá na chráněné soubory…),
  - `review`: checky jsou zelené, ale review neschválilo (blokující nálezy zůstaly i po opravě, nebo review
    selhalo). Nálezy jsou v komentáři v PR a ve zprávě; úkol zůstává *In Progress* a rozhoduješ ty,
  - `failed`: checky ani po 3 opravách nejsou zelené.

  Verdikt review (`approve`, `changes`, `failed` nebo `skipped`) je v řádku `review=` stavu (`ha2n-task-status`).
- Logy celého běhu: `/var/lib/ha2n-coder/runs/<run>/` (prompt, výstup Copilotu, brány, patche,
  checky).
- Pokud je vlastní klon poškozený, obnovíš ho příkazem `sudo rm -rf /var/lib/ha2n-coder/repo`; další běh ho znovu naklonuje (nejdřív ověř, že žádný běh neprobíhá).
- After all checks (including `e2e-pi`) are green and review says `approve` (or is disabled), the coder adds
  **one final commit**: only `proven` criteria are ticked, and the final summary records the PR, checks,
  fix-round count and one `AC #n: evidence (status)` line per criterion. Without a configured review-model,
  nothing is ticked; every criterion is recorded as unproven and the task becomes *To Test*.
  *Done* requires every criterion to be proven and no `manual-close` label; otherwise the status is *To Test*.
  `manual-close` remains an explicit marker requiring Jan's verification, even when all criteria are proven.
  Tasks already *Done* or *To Test* are left unchanged.
  *To Test* on `main` means merged with green automated checks but outstanding evidence/manual verification;
  the final commit records that status in advance. Jan confirms manual checks before moving it to *Done*.
  Nothing changes on `main` until the PR is merged. Finalization failures leave the run `green` with an
  explicit instruction to finalize by hand. Parent tasks (such as TASK-2) are closed manually.
- GitHub na posledním commitu pustí checky znovu (filtr cest hodnotí celý diff PR). Bez auto-merge na ně kodér
  nečeká; s auto-merge ano (viz *Auto-merge*).

## Automatický start (časovač)

> Režim Backlogu. Úkoly z Jiry spouští automaticky Hermes (viz *Pro Hermese → Automatický start z Jiry*);
> časovač zmizí s režimem Backlogu (HA2N-35). Oba používají stejný soubor `autostart`, takže dokud časovač
> existuje a v `backlog/` jsou úkoly ve stavu To Do, vypni ho před zapnutím autostartu:
> `sudo systemctl disable --now ha2n-coder-next.timer` (další `install-vm.sh` ho zase zapne).

Na VM běží systemd časovač `ha2n-coder-next.timer` (5 min po startu, pak každých 10 min). Spouští
`ha2n-run-task --next`: vezme připravený úkol (viz výše) a spustí ho stejně jako ruční běh. Zapnutý je
ale jen po vytvoření souboru `/etc/ha2n-coder/autostart`; bez něj nedělá nic (ani nic nezapisuje).

- Zapnout: `sudo touch /etc/ha2n-coder/autostart`
- Vypnout: `sudo rm /etc/ha2n-coder/autostart` (běžící úkol se tím nezastaví; dokončí se)
- Denní limit: `/etc/ha2n-coder/max-runs-per-day` (jedno číslo, výchozí 3). Počítají se automatické starty za posledních 24 h.
  Při dosažení limitu časovač jen zapíše zprávu a skončí.
- Pořadí: nejdřív úkol z nejstaršího otevřeného milníku (podle verze), pak z dalších milníků, nakonec úkoly bez milníku.
  Uvnitř skupiny podle priority (High, Medium, Low), pak podle čísla úkolu.
- Běh spuštěný časovačem má v `ha2n-task-status --list` značku `auto`.

Pojistky proti smyčkám:

- Běží nejvýš jeden úkol. Když běží jiný běh (zámek `run.lock`), časovač nic nespustí.
- Úkol, jehož nejnovější běh už existuje (ať skončil jakkoli: `green`, `review`, `stopped`, `failed`, nebo
  spadl uprostřed), se znovu nespustí. Počká, dokud se soubor úkolu v Backlogu na `origin/main`
  nezmění po začátku toho běhu (rozhoduje čas, kdy změna dorazila na `main`; u starších běhů bez řádku
  `started=` ve `status` se začátek bere z run id). Nový pokus tedy znamená úpravu úkolu (Claude nebo ty).
  Výjimka: běh, který skončil `stopped` ještě před volbou větve (např. ready check odmítl nehotové závislosti),
  nic neudělal a úkol neblokuje. Takový úkol se stane připraveným změnou jiného úkolu (závislost je Done),
  ne svého souboru.
- Ruční `ha2n-run-task TASK-N` tyto pojistky obchází (limit a pravidlo opakování hlídá jen `--next`).
  Připravenost úkolu (stav, přiřazení, hotové závislosti) kontroluje stejně.
- Chyba konfigurace (nečíselný `max-runs-per-day`) skončí chybou a nic nespustí.

## Auto-merge (TASK-46)

Volitelné. Zapíná se souborem `/etc/ha2n-coder/automerge` (vlastník root), `install-vm.sh` ho nikdy nevytvoří,
jen v self-checku vypíše, jestli je zapnutý. Bez souboru se kodér chová jako dřív (`green`, PR čeká na tebe).

- Zapnout: `sudo touch /etc/ha2n-coder/automerge`, vypnout: `sudo rm /etc/ha2n-coder/automerge`
  (kontroluje se až těsně před mergem, takže vypnutí platí i pro běžící běh).
- Merguje se jen PR, které otevřel ten samý běh, a jen když:
  - jsou všechny checky včetně `e2e-pi` zelené na hlavním commitu PR,
  - je nastavený `review-model` a review dalo `approve` (bez review se nemerguje nikdy),
  - úkol nemá štítek `release` ani `manual-path`,
  - diff PR nesahá na chráněné cesty (stejný seznam jako u patche),
  - hlavní commit se od checků nezměnil: `gh pr merge --merge --match-head-commit <sha> --delete-branch`.
- Po mergi GitHub smaže větev PR na remote (`--delete-branch`). Lokální klon a pracovní adresáře běhu se
  uklízejí jako dřív. U nezamergovaného PR větev zůstává.
- The finalization commit is a new head, so GitHub runs checks on it again (including `e2e-pi`).
  The coder waits for these checks before auto-merge, including for `manual-close` tasks that now get
  a *To Test* commit with proven criteria ticked and per-criterion evidence. It never sets them *Done*.
- Odmítnutý merge (konflikt, ochrana větve, změněný hlavní commit, červené nebo nedokončené checky na zavíracím
  commitu): stav zůstane `green`, důvod je ve zprávě i v komentáři u PR. Žádné opakování, PR čeká na tebe.
- Po úspěšném mergi: stav `merged` a **jednou** `ha2n-run-task --next`. Ten dál platí celý: bez
  `/etc/ha2n-coder/autostart` nic nespustí (auto-merge bez autostartu tedy jen merguje), denní limit
  a pravidla připravenosti zůstávají. Spuštěný běh má značku `auto` a počítá se do denního limitu.
  Výstup `--next` je v `runs/<run>/next.log`.
- Release (štítek `release`) a tagování dělá vždy Jan, stejně jako ověření úkolů v *To Test* na zařízení.

## Úkol z Jiry: snapshot na stdin (TASK-83)

Úkoly se stěhují z Backlog.md do Jiry. Kodér token k Jiře nemá a mít nesmí: úkol přečte Hermes přes
Atlassian MCP, předá ho kodéru jako JSON na stdin a výsledek zapíše do Jiry sám. Režim Backlogu (`TASK-N`, `--next`)
funguje dál beze změny až do přepnutí.

```bash
sudo -n -u ha2n-coder /usr/local/bin/ha2n-run-task --task-stdin HA2N-<n> < task.json
```

Snapshot (nejvýš 256 KB):

```json
{"key": "HA2N-9", "summary": "…", "status": "To Do", "labels": ["exec-koder", "camera"],
 "fixVersion": "v1.7.0", "priority": "High", "updated": "2026-11-23T10:00:00Z",
 "description": "markdown",
 "acceptance_criteria": [{"id": 1, "text": "… [unit]", "checked": false}],
 "plan": "markdown",
 "blocked_by": [{"key": "HA2N-4", "status": "Done"}]}
```

- **Kontrola proběhne hned, ještě v popředí.** Odmítnutí vypíše důvod na stderr, skončí kódem 2 a žádný běh
  nevznikne. Podmínky: `key` se shoduje s argumentem, `status` je `To Do`, štítek `exec-koder`, žádný štítek
  `on-hold` ani `manual-path`, všechny `blocked_by` jsou `Done`, aspoň jedno kritérium (číselné `id`, `text`),
  `updated` je čas ISO 8601. `fixVersion`, `priority`, `description` a `plan` smí být `null`.
- V adresáři běhu je `task.json` (snapshot) a `task.txt`: stejná podoba, jakou tiskne `backlog task view --plain`,
  takže prompty, parser kritérií i review pracují beze změny. Prompt dostane navíc poznámku, že úkol není v Backlogu
  a příkazy `backlog` se pro něj nepouštějí. Větev se jmenuje `ha2n-<n>-<slug>`.
- **Platí denní limit i pojistka proti opakování** (v režimu Backlogu je hlídá jen `--next`): běh se počítá do
  `max-runs-per-day` a v `--list` má značku `auto`. Úkol, který už běh měl, se spustí znovu, až když je `updated`
  ve snapshotu novější než začátek toho běhu. Pozor: `updated` v Jiře posune i komentář nebo změna stavu.
- **Zavření:** kodér nedělá žádnou úpravu Backlogu ani commit navíc. Po zelených checkách a `approve` (nebo bez
  review-modelu) zapíše `close.json`:

  | Pole | Význam |
  |---|---|
  | `key`, `run` | klíč úkolu a id běhu |
  | `status` | cílový stav podle stávajících pravidel: `Done`, nebo `To Test` (neprokázané kritérium, `manual-close`, bez review) |
  | `criteria` | každé kritérium: `id`, `text`, `status` (`proven`/`manual`/`unproven`), `evidence` |
  | `summary` | text závěrečného shrnutí (checky, PR, řádky `AC #n`) |
  | `pr`, `head` | odkaz na PR a commit, na kterém byly checky zelené |
  | `merged` | `true` po auto-merge, jinak `false` (merguješ ty) |

  Běh ve stavu `review`, `stopped` nebo `failed` `close.json` nemá.
- `ha2n-task-status --close-json <run-id>` vypíše `close.json`. `ha2n-task-status --pending-close` vypíše běhy,
  jejichž `close.json` má `merged: false` (run id, klíč, stav, PR, oddělené tabulátorem).
- Pravidla auto-merge se nemění; štítky `release` a `manual-path` se čtou ze snapshotu. Protože chybí zavírací
  commit, merguje se přímo commit, na kterém checky doběhly. Po mergi kodér `--next` nespouští: další úkol
  vybírá volající z Jiry (*Pro Hermese → Automatický start z Jiry*, `ha2n-task-status --can-start`).
- `sudoers` z `install-vm.sh` neomezuje argumenty, takže volání výše smí uživatel `hermes` bez další změny.

## Regresní testy orchestrátoru

```bash
python3 -m unittest discover -s tools/coder/tests
```

Testy běží celé v dočasných adresářích s lokálním bare repozitářem a stuby `sudo`, `gh`,
`backlog`, `copilot` a `sleep` na `PATH`. Nepřistupují na VM ani k síti či skutečným tokenům.
Bez Bash 4+ nebo `flock` se korektně přeskočí (systémový Bash na macOS je 3.x).
Ověřují úklid zamítnutého patche i další běh po změně stejného souboru na `main`. Testy `--next` ověřují
vypínač, denní limit, zámek běhu, přeskočení `on-hold`/`manual-path`/cizího přiřazení/nesplněných závislostí,
pořadí podle milníku a priority a zákaz opakování po ukončeném běhu (kromě zastavení v ready checku). Závislosti
se testují ve všech třech podobách výstupu `backlog` (řádek, strom, `--json`) pro `--next` i ruční start. Stejná sada pokrývá celý
průběh review (TASK-33) od PR po zavření úkolu: approve, changes → oprava → approve, changes bez opravy,
chybějící `review-model`, nečitelný výstup, selhání reviewera, oddělený rozpočet oprav CI, štítky v `cost.csv`
a `bash -n` všech skriptů. Auto-merge (TASK-46): vypnutý přepínač, approve → merge přesně ověřeného commitu
a smazání větve na remote, a jednou `--next` (spuštění dalšího úkolu, vypnutý autostart, denní limit), chybějící review nebo `changes`, štítky
`release`/`manual-path`, chráněné cesty, změněný hlavní commit, odmítnutý merge, červené checky na zavíracím commitu
a `manual-close`. `sandbox.sh` samotný běží jen na VM (`bash -n` v testech).
Per-criterion evidence (TASK-36): all proven → Done with every criterion ticked; mixed/manual/unproven or
no review-model → To Test with only proven criteria ticked; manual-close → To Test even with full proof.
Malformed/incomplete criteria fail review without ticking anything; automated verifier tags without proof
block review, manual tags cannot be marked proven, and Done/To Test tasks remain unchanged.
Snapshot z Jiry (TASK-83): každé odmítnutí snapshotu, uložení a vykreslení `task.txt`, `close.json` bez
zavíracího commitu (Done i To Test), `--close-json` a `--pending-close`, denní limit, pojistka podle `updated`
a auto-merge se štítky ze snapshotu.

Proměnná `HA2N_CODER_TEST_ROOT` přesměruje pracovní adresáře, cestu k testovací náhradě tokenu
a přidá testovací `bin` na `PATH`; kontrola uživatele zůstává platná. Je jen pro testy:
produkční `sudo` ji díky `env_reset` odstraní. Nepřidávej ji do `env_keep` ani ji nepředávej
přes `sudo -E`; bez ní zůstávají produkční cesty a `PATH` beze změny.
Před změnou `PATH` se účet ověří přes `/usr/bin/id -un` a produkčnímu uživateli `ha2n-coder` se nastavený testovací override vždy odmítne.

## Pro Hermese (instrukce, které mu dáš)

> Když tě Jan požádá „vezmi TASK-N“ / „pusť kodéra na TASK-N“, spusť
> `sudo -n -u ha2n-coder /usr/local/bin/ha2n-run-task TASK-N` a pošli mu vypsané run id.
> Pak každých 5 minut spusť `sudo -n -u ha2n-coder /usr/local/bin/ha2n-task-status` a jakmile je
> `state` `green`, `merged`, `review`, `stopped` nebo `failed`, pošli Janovi `message`, `pr` a verdikt review (řádek `review=`:
> `approve`/`changes`/`failed`/`skipped`) jednou zprávou. U `merged` napiš, že kodér PR sám mergnul, přidej odkaz
> na PR (`pr=`) a další spuštěný úkol: run id z řádku `next=` (když je prázdný, napiš důvod ze zprávy, např. autostart
> vypnutý nebo nic připraveno). Stav `merged` hlásíš za každé run id jen jednou; další běh z `next=` hlásíš zvlášť,
> až skončí. Běhy spuštěné časovačem (značka `auto`) hlásíš stejně:
> každých 5 minut spusť `sudo -n -u ha2n-coder /usr/local/bin/ha2n-task-status --list`; u každého run id, které
> dosáhlo konečného stavu a ještě jsi ho nehlásil, spusť `ha2n-task-status <run-id>` a pošli Janovi totéž.
> Hlídej si, které run id jsi už nahlásil. Časovač sám nic
> neohlašuje. Ty ho nespouštíš (`--next`), ale můžeš pustit `ha2n-run-task TASK-N`, když Jan výslovně požádá.
> Jiné příkazy s `ha2n-coder` ani `ha2n-copilot` nespouštěj, tokeny nečti, sám nic nemerguj.

### Úkol z Jiry (TASK-83)

> Když tě Jan požádá „vezmi HA2N-N“ / „pusť kodéra na HA2N-N“ (totéž pro testovací projekt `HA2NTEST`), přečti
> issue přes Atlassian MCP (popis ve formátu markdown, včetně odkazů mezi issues) a slož z ní snapshot:
> - `key`, `summary`, `status` (název stavu), `labels`, `priority` (název), `updated` tak, jak je Jira vrátila.
> - `fixVersion`: název první verze z Fix versions, jinak `null`.
> - `description`: text sekce `## Description` z popisu (bez nadpisu); když sekce chybí, celý popis.
> - `acceptance_criteria`: řádky `- [ ] #n text` a `- [x] #n text` ze sekce `## Acceptance Criteria`;
>   `id` = n, `text` = zbytek řádku včetně značky `[unit]`/`[e2e]`/`[tester]`/`[jan]`, `checked` podle křížku.
>   Jira je vrací pozměněné, např. `* \[ \] #1 text \[unit\]`: odrážka `*` je totéž co `-` a zpětná lomítka
>   před hranatými závorkami a podtržítky odstraň.
> - `plan`: text sekce `## Implementation Plan`, jinak `null`.
> - `blocked_by`: issues, které tuhle blokují (odkaz typu Blocks, „is blocked by“), každá jako `key` a název stavu.
>
> Nic si nedomýšlej a nic neopravuj: co v issue není, do snapshotu nepatří. Snapshot ulož do dočasného souboru a spusť
> `sudo -n -u ha2n-coder /usr/local/bin/ha2n-run-task --task-stdin HA2N-N < task.json`.
> - Kód 2: běh nevznikl. Pošli Janovi důvod ze stderr a issue neměň.
> - `started <run-id>`: přepni issue do `In Progress`, přidej komentář s run id a pošli run id Janovi.
>
> Stav sleduj stejně jako u Backlogu (`ha2n-task-status <run-id>` každých 5 minut). V konečném stavu:
> - `merged`: přečti `ha2n-task-status --close-json <run-id>`. Issue přepni do stavu z pole `status`, v popisu
>   zaškrtni (`- [x]`) jen kritéria se `status` `proven` a přidej komentář: `summary`, odkaz `pr` a u kritérií
>   `manual`/`unproven`, co zbývá ověřit. Další úkol vybírej jen podle *Automatický start z Jiry* níže
>   (při `--can-start` `no` nebo bez autostartu čekej na Jana).
> - `green`: přečti `close.json` stejně, přidej komentář se `summary` a odkazem `pr` a napiš Janovi, že PR čeká
>   na jeho merge. Issue nech v `In Progress`. Až Jan potvrdí, že PR mergnul, udělej totéž co u `merged`.
>   Co ještě čeká, vypíše `ha2n-task-status --pending-close`.
> - `review`, `stopped`, `failed`: `close.json` není. Přidej komentář s `message` (a `pr`, když existuje), issue nech
>   v `In Progress` a pošli to Janovi. Zpět do `To Do` ji vrací jen Jan; tím povolí další pokus.
>
> Do Jiry nikdy nepiš tokeny, názvy strojů, adresy v síti ani cesty z VM. Jiné issue než tu, kterou běh řeší, neměň.

### Automatický start z Jiry (HA2N-33)

> Každých 10 minut spusť `sudo -n -u ha2n-coder /usr/local/bin/ha2n-task-status --can-start`. Příkaz čte jen stav
> na VM (soubor `/etc/ha2n-coder/autostart`, zámek `run.lock`, denní limit `max-runs-per-day`) a vypíše `yes`
> (kód 0), nebo `no <důvod>` (kód 1). Při `no` nic nespouštěj, nic nehlas a do Jiry nic nepiš; zkus to znovu
> za 10 minut. Při `yes`:
> 1. Vyhledej přes Atlassian MCP kandidáty:
>    `project = HA2N AND status = "To Do" AND labels = exec-koder AND (labels not in (on-hold, manual-path) OR labels is EMPTY)`.
>    Testovací projekt `HA2NTEST` se automaticky nespouští, jen když o to Jan výslovně požádá (pak v dotazu `project = HA2NTEST`).
> 2. Seřaď je: nejdřív issues, jejichž Fix version je nejstarší nevydaná verze (podle čísla verze, např. `v1.6.1`
>    před `v1.7.0`), pak issues z dalších nevydaných verzí (zase podle čísla), nakonec issues bez Fix version. Uvnitř
>    skupiny podle priority (Highest, High, Medium, Low, Lowest), pak podle čísla klíče (HA2N-9 před HA2N-10).
> 3. Přeskoč issue s odkazem Blocks („is blocked by“), jehož blokující issue není `Done`.
> 4. První kandidát: slož snapshot a spusť ho stejně jako ruční start (*Úkol z Jiry* výše):
>    `sudo -n -u ha2n-coder /usr/local/bin/ha2n-run-task --task-stdin HA2N-N < task.json`.
>    Kód 2 (např. úkol se od posledního pokusu nezměnil, denní limit): běh nevznikl, issue neměň a zkus dalšího
>    kandidáta, za jednu kontrolu nejvýš 3. Důvody odmítnutí Janovi neposílej; při další kontrole se úkol odmítne znovu.
> 5. `started <run-id>`: postupuj stejně jako ruční start (issue do `In Progress`, komentář s run id) a pošli Janovi
>    run id s poznámkou, že jde o automatický start. Konečný stav hlásíš a do Jiry zapisuješ stejně jako u ručního
>    startu. Za jednu kontrolu spusť nejvýš jeden běh.
>
> Denní limit a pojistku proti opakování nezměněného úkolu hlídá kodér, nic z toho neobcházej. Když `--can-start`
> říká `no`, nespouštěj nic ani na vlastní pěst. Jan autostart vypne `sudo rm /etc/ha2n-coder/autostart`;
> běžící běh se dokončí, další už nezačne. Na příkaz „vezmi HA2N-N“ dál spouštíš ručně i bez autostartu.

