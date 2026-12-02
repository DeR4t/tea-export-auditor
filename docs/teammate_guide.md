# Teammate guide: building the test packets

Goal: about 15 more synthetic packets (3 documents each) with answer keys, by Friday 4 Dec. You do not draw documents by hand. You write one small JSON file per packet and a script makes the three PDFs and the answer key.

All data is made up. Never use real company names, real invoices or real people.

## One-time setup
1. Install Python 3.11 or newer.
2. Download the project from https://github.com/DeR4t/tea-export-auditor (Code > Download ZIP) and unzip it, or use the zip Dev sends you.
3. Open a terminal in the project folder and run: `pip install -r requirements-tools.txt`

## Make a packet
1. Copy `specs/p04.json` to a new file, for example `specs/p06.json`, and change the `id` to `p06`.
2. Run: `python tools/make_packet.py specs/p06.json`
3. It writes `samples/p06_invoice.pdf`, `samples/p06_packing_list.pdf`, `samples/p06_bill_of_lading.pdf` and `samples/answers/p06.json`. Open the PDFs and check they look right.

## What goes in a spec
- `id`: p06, p07 and so on.
- `style`: `classic` or `compact`. They use different labels (for example "Consignee" vs "Buyer / Consignee", "Gross wt" vs "G.W."). Alternate them.
- `shipment` (optional): changes to the default shipment. You can change `consignee_name`, `consignee_address`, `pod`, `pol`, `vessel`, `voyage`, `invoice_no`, `pl_no`, `bl_no`, `buyer_ref`, `date`, `bl_date`, `container`, `seal`, `certificates`, and the `lots` list (desc, packs, per_carton, net kg, gross kg, price). Packs must divide evenly by per_carton.
- `errors` (optional): a list of seeded problems. Each has `doc` (invoice, packing_list or bill_of_lading), `field`, `value` (what that document wrongly shows), and optionally `note`, `expected_status` and `harmless`.
- `degrade` (optional): turns one document into a bad scan. `{"bill_of_lading": "blur"}`. Options: `blur`, `rotate`, `lowres`, `heavy` (worst).
- `notes`: a sentence about what the packet tests.

Fields you can seed an error in: consignee_name, port_of_loading, port_of_discharge, vessel_and_voyage, total_quantity, total_packages, total_net_weight, total_gross_weight, total_value (invoice only), document_date. Net weight is only on the invoice and packing list. The B/L has no net weight and no value.

## Statuses
- A wrong value (different port, quantity, weight): leave `expected_status` out. It defaults to `mismatch`.
- A tiny typo in a name (for example "Thames Tea Trader Ltd"): set `"expected_status": "needs_review"`, because the tool should ask a person rather than decide.
- A harmless variant (Ltd vs Limited, extra country name): set `"harmless": true`. The tool must NOT flag it.

## The mix we need (ids p06 to p18)
| ids | what | count |
|---|---|---|
| p06, p07, p08 | clean, no errors, vary buyer, port, vessel, quantity and style | 3 |
| p09 to p14 | exactly one seeded error each. Use a different field every time | 6 |
| p15, p16, p17 | three or more errors each, including one harmless variant | 3 |
| p18 | degraded: `rotate` or `lowres` on one document | 1 |

p03 (clean), p04 (two errors and one harmless variant) and p05 (blurred B/L) already exist as examples.

## Make it varied
Change quantities, weights, prices, ports (Felixstowe, Southampton, London Gateway, Tilbury, Liverpool), vessels, buyers and dates. Some packets should have one lot, some two or three. Keep the net weight below the gross weight.

## Hand back
Send Dev a zip of the whole `specs/` folder and `samples/` folder (the new PDFs and `samples/answers/*.json`). Do not edit the PDFs afterwards: if something is wrong, fix the spec and run the script again.

## Also
- Research Great Britain's import requirements for tea from official sources (gov.uk, HMRC). List each requirement with its link, and note if you are unsure.
- Note the exact fields the hackathon submission portal asks for.
