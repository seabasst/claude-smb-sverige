# Bokio MCP: verktygsreferens

Gäller [klowdo/bokio-mcp](https://github.com/klowdo/bokio-mcp) (Go), som exponerar Bokios publika API. Verktygsnamnen nedan är de som servern faktiskt registrerar. Verifierad mot serverns källkod 2026-12-01.

## Förutsättning

Bokio MCP installerad med `BOKIO_INTEGRATION_TOKEN` och `BOKIO_COMPANY_ID`. Se [INSTALLATION.md](../INSTALLATION.md).

Kör med `BOKIO_READ_ONLY=true`. Ingen skill här behöver skriva i Bokio, och servern har skrivverktyg för verifikationer och bankbetalningar.

## Huvudregeln: räkna ur SIE-filen

Bokio API har ingen resultatrapport, balansrapport eller saldofråga per period, och `bokio_journal_entries_list` har bara sidindelning, inget datumfilter. Hela huvudboken finns däremot i SIE-filen per räkenskapsår. Alla skills som behöver saldon eller periodsummor använder därför:

```bash
python3 ~/.claude/skills/sie4-export-revisor/sie_saldon.py \
  --env-file ~/bokio-mcp/.env --from 2026-10-01 --to 2026-12-31 --konton 2610-2650
```

| Flagga | Vad den gör |
|---|---|
| `--from`, `--to` | Period. Måste ligga inom ett räkenskapsår |
| `--konton` | Kontointervall, t.ex. `3000-8999` eller `1930,2440` |
| `--rader` | Listar verifikationsraderna i perioden (för stickprov) |
| `--json` | Maskinläsbart |
| `--file` | Läs en lokal SIE-fil i stället för att hämta från Bokio |
| `--selftest` | Kör skriptets inbyggda test |

Utdata per konto: IB (balanskonton), periodens rörelse och saldo per `--to`. Debet positivt, kredit negativt. Skriptet stämmer alltid av sin tolkning mot filens egna `#UB`/`#RES` och skriver `Kontroll ... OK` eller antal fel på stderr. Står det FEL: lita inte på siffrorna.

Samma sak går via MCP:n (`bokio_fiscal_years_list` och sedan `bokio_sie_download`), men filen kommer då base64-kodad i svaret och tar mycket kontext. Använd skriptet.

## Läsverktyg

| Verktyg | Vad det ger | Används av |
|---|---|---|
| `bokio_company_information_get` | Namn, org.nr, momsinställningar | moms-redovisning (momsperiod) |
| `bokio_fiscal_years_list` / `_get` | Räkenskapsår med id | sie4-export-revisor |
| `bokio_sie_download` | SIE-fil för ett räkenskapsår (base64) | via skriptet ovan |
| `bokio_chart_of_accounts_list`, `bokio_accounts_get` | Kontoplan, ett konto | alla (kontonamn) |
| `bokio_journal_entries_list` / `_get` | Verifikationer, sidvis, utan datumfilter | stickprov på enskild verifikation |
| `bokio_journal_entries_comments_list` | Kommentarer på verifikation | manadsbokslut |
| `bokio_invoices_list` / `_get` | Kundfakturor | faktura-paminnelse, kassa-prognos, manadsbokslut |
| `bokio_invoices_payments_list`, `bokio_invoices_settlements_list` | Inbetalningar och avräkningar på faktura | faktura-paminnelse |
| `bokio_invoices_line_items_list` | Fakturarader | marginal-analys |
| `bokio_credit_notes_list` / `_get` | Kreditfakturor | faktura-paminnelse |
| `bokio_customers_list` / `_get` | Kunder | faktura-paminnelse, f-skatt-bolagskontroll |
| `bokio_suppliers_list` / `_get` | Leverantörer | f-skatt-bolagskontroll |
| `bokio_supplier_invoices_list` / `_get` | Leverantörsfakturor | kassa-prognos, manadsbokslut |
| `bokio_bank_payments_list` / `_get` | Betalningsuppdrag till mottagare (belopp, betaldatum, status), inte bankens transaktionsflöde. Ger 403 om integrationen saknar behörighet | kassa-prognos |
| `bokio_uploads_list` / `_get` / `_download` | Uppladdade underlag | manadsbokslut (kvittokontroll) |
| `bokio_items_list` | Artiklar | vid behov |
| `bokio_tag_groups_list` | Taggar och dimensioner | vid behov |

## Skrivverktyg (blockeras av BOKIO_READ_ONLY=true)

`bokio_journal_entries_create`, `_reverse`, `_tags_set`, kommentarer, `bokio_bank_payments_create` och `_create_bulk`, skapa, uppdatera, publicera och radera för fakturor, kreditfakturor, kunder, leverantörer, leverantörsfakturor, artiklar och taggar, samt `bokio_uploads_create` och `bokio_connections_delete`. En bokförd verifikation kan inte raderas, bara vändas med en ny.

## Finns inte i API:t

| Saknas | Gör så här i stället |
|---|---|
| Resultat- och balansrapport, saldon per datum | `sie_saldon.py` |
| Bankens transaktionsflöde och Bokios "Att göra"-lista (omatchade transaktioner) | Banksaldo och kontoutdrag från användaren, eller Bokio i webbläsaren |
| Anställda, lönekörningar, lönebesked per person | Bokio Lön i webbläsaren eller lönebesked från användaren. Kontosummor (7xxx, 2710, 2730) via `sie_saldon.py` |
| Skattekontot hos Skatteverket | Användaren hämtar utdrag från Skatteverkets e-tjänst. Bokförd 1630 via `sie_saldon.py` |
| Bokios momsrapport | Räkna rutorna ur 26xx-kontona med `sie_saldon.py` |

## Fallgropar

- **Momsavslut i perioden.** Bokio bokar momsredovisningen som en verifikation på periodens sista dag mot 2650, och en annullering som en egen verifikation. Kör `--rader --konton 2610-2650` och se om det finns verifikationer med texten "Momsredovisning" eller "Annullering av" innan du summerar 26xx.
- **Perioder över årsskifte.** Skriptet arbetar per räkenskapsår. Kör en gång per år och lägg ihop.
- **Valuta.** SIE-beloppen är i SEK enligt bokföringen. Originalvaluta finns bara på underlaget.

## Felsökning

| Symptom | Orsak |
|---|---|
| `401` från API:t | Token ogiltig eller återkallad. Skapa ny integration i Bokio och uppdatera `.env` |
| `Company ID is required` | `BOKIO_COMPANY_ID` saknas i miljön |
| `Inget räkenskapsår i Bokio täcker ...` | Fel datum, eller året är inte skapat i Bokio |
| Skrivverktyg nekas | `BOKIO_READ_ONLY=true`, som avsett |
