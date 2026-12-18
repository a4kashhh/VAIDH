# Sample Data Directory

This directory contains fictional legal scenarios and sample source files used by the `python -m app.seed` command to populate the local VAIDH workspace.

- **`seed_data.json`** — Sample law firms, clients, matters, demo user accounts, and matter role memberships.
- **`source_manifest.json`** — Logical source IDs, revisions, replacement relationships, and SHA-256 checksums.
- **`ai_cases.json`** — Behavioural test cases for AI rewrite lifecycle handling (delayed replies, duplicate deliveries, cancellations, retries, revoked access, and changed contexts).
- **`sources/`** — Sample `.docx` and `.pdf` legal documents (including bilingual English/Hindi formatting samples and a replacement agreement revision `07_acquisition_agreement_v2.docx`).
