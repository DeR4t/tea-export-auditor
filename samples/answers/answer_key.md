# Answer key - sample packets

## Packet 01 (clean)
No real mismatches. A correct tool run should raise NO flags.
Files: p01_invoice.pdf, p01_packing_list.pdf, p01_bill_of_lading.pdf

## Packet 02 (seeded errors)
Files: p02_invoice.pdf, p02_packing_list.pdf, p02_bill_of_lading.pdf
(p02 invoice is identical to p01.)

| # | Where | Seeded issue | Should flag? |
|---|-------|--------------|--------------|
| 1 | Packing list, total packs | 17,800 vs invoice 18,000 (lot 2 shows 5,800 vs 6,000) | YES - quantity mismatch |
| 2 | Bill of lading, gross weight | 1,800.00 kg = the NET weight, vs gross 2,175.00 kg on invoice and packing list | YES - weight basis / value mismatch |
| 3 | Bill of lading, port of discharge | Southampton vs Felixstowe on invoice and packing list | YES - port mismatch |
| 4 | Bill of lading, consignee | "Thames Tea Traders Limited" vs "Thames Tea Traders Ltd" | NO - harmless wording variant (false-alert test) |

Missing-certificate check (both packets): the invoice references a certificate of origin and a Tea Board export permit. Other items on your checklist are not referenced in these documents.
