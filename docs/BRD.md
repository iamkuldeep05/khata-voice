# Business Requirements Document (BRD) — Khata Voice

## 1. Executive Summary
**Khata Voice** is a real-time, voice-first operational assistant and ledger platform built for Indian *kirana* (neighborhood grocery) stores and small distributors. It enables shopkeepers to record customer credit (*udhaar*), update inventory, handle policy approvals, and reverse mistakes hands-free using natural Hindi, English, and Hinglish speech.

## 2. Problem Statement
Indian kirana shopkeepers and small distributors handle high-frequency, multi-item transactions while physically serving customers, packing goods, and managing cash:
- **Manual friction**: Paper *khatas* (ledgers) and mobile accounting apps require typing with occupied hands, causing forgotten entries, arithmetic mistakes, and delayed stock updates.
- **Language barrier**: Standard SaaS tools assume English typing fluency, whereas daily shop floor communication happens in conversational Hindi and Hinglish with rapid mid-sentence corrections.
- **Credit & stock leakage**: Unchecked credit-limit breaches, unrecorded stock deductions, and lack of low-stock alerts erode already thin retail margins.
- **Trust & auditability**: Voice systems without strict confirmation, atomic execution, and undo mechanisms risk costly financial errors.

## 3. Business Objectives
1. **Hands-Free Transaction Speed**: Reduce credit + inventory recording time compared to manual register/app entry while maintaining zero unconfirmed mutations.
2. **Conversational Naturalness**: Support Hindi/Hinglish code-switching, mid-sentence self-corrections, and barge-in interruptions via native bidirectional audio (`gemini-3.8-live`).
3. **Financial & Inventory Integrity**: Prevent negative stock, enforce customer credit limits, require explicit spoken confirmation, and preserve an immutable audit trail.
4. **Owner Oversight (HITL)**: Route credit-limit breaches and policy exceptions to an owner approval queue (web dashboard, with WhatsApp as an optional stretch channel).
5. **Measurable Impact**: Benchmark end-to-end latency, entity accuracy, automation rate, and estimated cost per transaction using reproducible evaluation datasets.

## 4. Target Users & Personas
| Persona | Role | Primary Needs |
| :--- | :--- | :--- |
| **Shopkeeper / Counter Operator** | Speaks Hindi/Hinglish commands at the counter | Fast hands-free credit & stock entry, clear spoken read-back, easy corrections and undo |
| **Store Owner** | Manages credit risk, stock replenishment, and overrides | Real-time dashboard visibility, approval queue for credit breaches, low-stock reorder alerts, immutable audit logs |
| **Small Distributor Operator** | Handles repeat B2B/retailer orders | Quick customer balance lookup, duplicate-name disambiguation, atomic credit + inventory updates |

## 5. Scope
### In Scope (Hackathon Prototype — Due 6 Dec 2026, 8 PM IST)
- Bidirectional real-time voice session (AudioWorklet 16 kHz in / 24 kHz out) over WebSocket + Gemini Live API.
- Hindi, English, and Hinglish voice understanding with mid-sentence correction and interruption handling.
- Customer search, duplicate-name disambiguation, balance/credit-limit checks.
- Product search, stock validation, atomic credit + inventory updates, negative-stock prevention, and reorder alerts.
- Controlled 10-tool backend execution pipeline with explicit pending-transaction confirmation and compensating undo.
- Human-in-the-loop web approval queue with post-approval condition revalidation.
- Real-time operational dashboard (overview, customer ledger, inventory, low-stock alerts, transaction history, approvals, agent action timeline, latency metrics).
- Reproducible 25-utterance benchmark (clean + market-noise conditions) exported to CSV.

### Out of Scope (Post-Prototype / Stretch)
- Full multi-tenant onboarding, GST invoicing/e-way bill filing, and payment gateway settlement.
- WhatsApp Business API webhook integration (optional stretch channel; web approval workflow works standalone).

## 6. Success Criteria
- Live voice demo completes credit + inventory update with mid-sentence correction, spoken read-back, confirmation, dashboard update, and undo.
- Zero unconfirmed or duplicate database mutations.
- Credit-limit breach pauses execution and triggers owner approval before atomic commit.
- Measured benchmark CSVs generated with zero fabricated numbers.
