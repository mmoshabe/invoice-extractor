# hard set · claude-haiku-5-5 · 20 documents (rescored)

| Metric | Value |
|---|---|
| documents | 20 |
| fields_read_exactly | 100% (359/360) |
| documents_with_every_field_right | 95% (19/20) |
| planted_mistakes_caught | 100% (6/6) |
| clean_invoices_passed | 93% (13/14) |
| exact_routing | 95% (19/20) |
| photos_exact_routing | 86% (6/7) |
| pdfs_exact_routing | 100% (13/13) |
| model | claude-haiku-5-5 |
| cost_usd_total | 0.01405 |
| cost_usd_per_document | 0.0007 |
| latency_s_p50 | 3.0 |

| Field | Read exactly |
|---|---|
| document_label | 100% (20/20) |
| supplier.name | 100% (20/20) |
| supplier.address | 100% (20/20) |
| supplier.vat_number | 100% (20/20) |
| recipient.name | 100% (20/20) |
| recipient.address | 100% (20/20) |
| recipient.vat_number | 100% (20/20) |
| invoice_number | 100% (20/20) |
| issue_date | 100% (20/20) |
| currency | 100% (20/20) |
| discount_excl_vat | 100% (20/20) |
| subtotal_excl_vat | 100% (20/20) |
| vat_amount | 100% (20/20) |
| total_incl_vat | 100% (20/20) |
| line_count | 100% (20/20) |
| line_amounts | 100% (20/20) |
| line_zero_rated | 100% (20/20) |
| amounts_include_vat | 95% (19/20) |

## Documents with a wrong field or wrong routing (1)

- **h03** (till slip photo, VAT-inclusive, zero-rated items, photo, planted: none): rules ['lines_dont_add_up', 'vat_mismatch'], expected none. Wrong fields: amounts_include_vat: read false, truth true
