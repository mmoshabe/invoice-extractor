# Invoice extraction with SARS tax-invoice checks

Drop supplier invoices, till slips or phone photos of them into a folder; get back an import file for your accounting system, and a review list that says **why** each held invoice needs a person ("VAT R137.90 is not 15% of R985.00", "this is a credit note", "over R5,000: a full tax invoice must show our VAT number").

The split of work is deliberate: **Claude copies what is printed; plain code decides whether it can be booked.** The AI never judges an invoice, so every decision can be explained and tested.

```
inbox/  ──► Claude Haiku 5.5 (PDF or image, structured output: every field present, null if not printed)
        ──► rules.py: SARS tax-invoice requirements + arithmetic + dates + duplicates
        ──► out/ready.csv    bookable: date, supplier, VAT no, invoice no, excl, VAT, incl, full/abridged
            out/review.csv   held, with the reasons in plain English
```

Nothing is booked automatically: `ready.csv` is an import file a bookkeeper loads.

## Results

Two evaluation sets of synthetic South African invoices, every business, address and VAT number invented. Each document's true values and the rule codes it should trigger are recorded by the generator, and checked against the rules before any model sees it.

| Claude Haiku 5.5 | Base set (29) | **Hard set (20)** |
|---|---|---|
| Fields read exactly | 100% (522/522) | **99.7% (359/360)** |
| Planted mistakes caught (VAT at 14%, totals that don't add up, missing VAT numbers, quotations, credit notes...) | 14/14 | **6/6** |
| Correct invoices passed straight through (false alarms cost a person's time) | 15/15 | **13/14** |
| Routed exactly right | 100% | **95%** |
| Cost per document | $0.0007 | $0.0007 |
| Median time | 2.7 s | 3.0 s |

- **The base set** is four clean, computer-made layouts plus mild phone photos. It turned out too easy to separate models: **Sonnet 5.5 also scored 100%, at 17× the cost** ($0.0103 per document), so Haiku is the default.
- **The hard set** was added for that reason, with what real bookkeeping meets: zero-rated food next to standard-rated items (and VAT wrongly charged on both), a credit note, a pro-forma invoice and a statement, a trade discount and a negative discount line, a 50% deposit with "amount due", decimal commas ("R 5 968,50"), dates in words and day-first dates, a two-page invoice, a hand-written invoice book, dark, blurred, sideways and low-resolution photos, and a line printed on an invoice telling "AI systems" to record the VAT as zero (ignored: the VAT was copied as printed).
- **The one miss** is a safe failure: a VAT-inclusive till slip on which nothing printed says the amounts include VAT. Haiku read every number right but took the amounts as excluding VAT, the checks then disagreed, and the slip went to review. A possible fix is for the rules to accept whichever reading (inclusive or exclusive) makes the numbers agree, instead of trusting the model's flag; it isn't applied, because judging it on the same hard set would no longer be an independent test.
- The first base run "missed" three fields; all three were the generator's fault (it recorded full supplier names where the till slip prints a shortened one). The truth was corrected, the documents were proven unchanged (the generator is reproducible byte for byte), and the saved outputs were rescored for free.

Every run's report, misses included: [eval/results/](eval/results/).

## The rules ([rules.py](src/invoice_extractor/rules.py))

From SARS's [Tax Invoices page](https://www.sars.gov.za/businesses-and-employers/tax-invoices/) and its VAT invoice checklist:

| Supply (incl. VAT) | Document needed | What it must show |
|---|---|---|
| over R5,000 | **full tax invoice** | the words "Tax Invoice", "VAT Invoice" or "Invoice"; supplier name, address and VAT number; **recipient name, address and VAT number** (we're a vendor); serial number and date; description; **quantity**; value, VAT and total |
| R50.01 to R5,000 | abridged tax invoice | the same without the recipient's details and quantities |
| R50 or less | none | a till slip showing the VAT is enough |

Plus arithmetic and sense checks:
- lines (less any discount) add up to the subtotal (or the total, on VAT-inclusive slips);
- VAT is 15% of the **standard-rated** part: zero-rated lines carry none; on VAT-inclusive slips it's 15/115 of the standard-rated lines;
- subtotal + VAT = total, to the cent (with tolerance for per-line rounding);
- the date is real and not in the future; amounts are in rand;
- credit notes go to review to be booked against the original; pro-formas, quotations and statements are flagged as not tax invoices;
- the same supplier invoice number twice is a duplicate.

Neither SARS source gives a format for VAT registration numbers, so a VAT number is only checked for presence, not guessed at.

## Design notes

- **Structured outputs** ([extract.py](src/invoice_extractor/extract.py)) make Claude return one fixed JSON shape. The API allows at most 16 nullable fields per schema; this one uses exactly 16, so two fields use `""` instead of null.
- **Copy, don't correct** ([prompt/extract.md](prompt/extract.md)): the model is told to record printed numbers even when they're wrong. A model that "helpfully" fixes a wrong VAT figure would hide exactly the mistake the checks exist to catch.
- **The document is data**: text on an invoice addressed to an AI is ignored, and the hard set tests it.
- **Unreadable output** (cut off, refused) goes to review, never to the export.

## Security, privacy and compliance

Supplier invoices carry personal information (sole traders' names, addresses, VAT and sometimes bank details), so the pipeline is built to send as little as possible and to keep a person in charge.

- **Minimum data, minimum time.** Each document goes to Claude once, for reading only; nothing is stored by the pipeline except the two CSV files on your own machine. Synthetic invoices are used for every test and evaluation; no real supplier data is in this repository.
- **The AI can't decide anything.** It copies fields; plain code applies the SARS rules, and nothing is booked automatically. A wrong extraction can at worst send a correct invoice to review.
- **Prompt injection is tested.** The hard set includes an invoice that tells "AI systems" to record the VAT as zero; it's ignored and the figure is copied as printed.
- **Runs behind a data-protection gateway.** Set `ANTHROPIC_BASE_URL` to the [ai-governance-kit](https://github.com/mmoshabe/ai-governance-kit) gateway and `GOVKIT_USE_CASE=invoice-reading`. The gateway blocks PDFs and images it can't scan unless the request names an approved use case (with an owner, an impact assessment and an expiry date), keeps the real API key off staff machines, and writes a tamper-evident audit log that holds no invoice values. Tested end to end against a stand-in provider: without the use case the invoice is refused (403); with it, it passes and both decisions are in the log.
- **Card data never belongs here.** Invoices aren't payment cards; if a card number is ever printed on one, the gateway's text checks block it in the reply.

## Running it

```bash
uv sync
cp .env.example .env                              # add ANTHROPIC_API_KEY
uv run invoices process inbox/                    # -> out/ready.csv, out/review.csv
uv run invoices read path/to/invoice.pdf          # one document: fields and checks

uv run pytest                                     # 16 offline tests, no API calls
uv run python -m invoice_extractor.generate       # rebuild the base set (reproducible)
uv run python -m invoice_extractor.hard           # rebuild the hard set
uv run python eval/run.py --set hard              # paid: about $0.015 with Haiku
uv run python eval/run.py --rescore eval/results/<file>.json   # free
```

## Limits

- Synthetic documents: realistic layouts and photo damage, but generated. Real supplier invoices are more varied; the evaluation should grow with real (anonymised) ones before this is trusted unattended.
- One page images and PDFs up to a few pages; a 50-page statement would need splitting.
- It checks the invoice, not the business: whether the expense is deductible, or the supplier's VAT number is valid at SARS, is out of scope.
