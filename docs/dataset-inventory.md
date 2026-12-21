# Dataset Inventory — Dellivery AI NDR Challenge (`dellivery-v1`)

## Source

- **Official GitHub Release:** https://github.com/neeraj0786/aiopen-r2-datasets/releases/tag/dellivery-v1
- **Release Name:** Dellivery NDR pilot pack v1 (FDE Build)
- **Tag:** `dellivery-v1`
- **Archive Asset:** `dellivery_pack_v1.zip`
  - **Size:** 105,649 bytes (~104 KB)
  - **Expected SHA-256 (GitHub release metadata):** `99d973cbcc404796a2636d401522fd0c63b104ad7c20dac363042fd61349bcd2`
  - **Verified SHA-256 (local file):** `99d973cbcc404796a2636d401522fd0c63b104ad7c20dac363042fd61349bcd2` (exact match)
  - **Archive Status:** Already present at `data/raw/dellivery_pack_v1.zip`; verified against official release digest and extracted cleanly into `data/raw/dellivery_pack_v1/` without modifying the original archive or inner files.
- **TMS Sandbox URL (referenced in release body & README):** https://d1koyi9gmfyw6w.cloudfront.net/ (unreachable from this environment; see [tms-api-analysis.md](tms-api-analysis.md))

## Storage Layout

Raw files are excluded from Git via `.gitignore` (`data/raw/` and `*.zip`) because `ndr_events.jsonl` contains customer names, 10-digit phone numbers, and street addresses.

| Expected Asset | Repository Path | Format | Size (bytes) | Records / Lines | Status |
| --- | --- | --- | ---: | ---: | --- |
| Original Release Archive | `data/raw/dellivery_pack_v1.zip` | ZIP archive | 105,649 | 5 files inside | Verified |
| Pack README | `data/raw/dellivery_pack_v1/README.md` | Markdown | 626 | 9 lines | Extracted |
| Client Brief | `data/raw/dellivery_pack_v1/client_brief.md` | Markdown | 1,542 | 23 lines | Extracted |
| Kickoff Transcript | `data/raw/dellivery_pack_v1/kickoff_transcript.md` | Markdown | 2,335 | 32 lines | Extracted |
| 2,000 NDR Shipment Events | `data/raw/dellivery_pack_v1/ndr_events.jsonl` | JSON Lines (UTF-8) | 932,981 | 2,000 JSON objects (0 malformed) | Extracted |
| 300 Customer Conversations (Gold Outcomes) | `data/raw/dellivery_pack_v1/sample_conversations.jsonl` | JSON Lines (UTF-8) | 95,425 | 300 JSON objects (0 malformed) | Extracted |

## Checklist of Expected Assets

- [x] Client brief (`client_brief.md`) — present and inspected
- [x] Kickoff transcript (`kickoff_transcript.md`) — present and inspected
- [x] 2,000 NDR shipment events (`ndr_events.jsonl`) — present and inspected (2,000/2,000 valid lines)
- [x] 300 customer conversations with gold-standard outcomes (`sample_conversations.jsonl`) — present and inspected (300/300 valid lines)

## Privacy & Git Hygiene

- `data/raw/` contains customer-level fields in `ndr_events.jsonl` (`customer.name`, `customer.phone`, `address.line1`, `address.city`, `address.pincode`). Although IDs use the `NDRSAMPLE` / `DLVSAMPLE` prefix (indicating synthetic/sample data), raw data must remain out of Git per legal constraints in `client_brief.md` and `kickoff_transcript.md`.
- `.gitignore` excludes `data/raw/`, `*.zip`, `.env*`, keys, logs, and local databases.
- Original file contents and filenames inside `data/raw/dellivery_pack_v1/` were not modified.
