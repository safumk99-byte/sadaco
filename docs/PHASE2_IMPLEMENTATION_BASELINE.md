# Phase 2 — Factory & Finance Implementation Baseline

Status: implementation branch opened from the Phase 1 CI-green commit.

## Source of truth

Implement only the approved SADACO ERP Final Requirements & Functional Specification. Phase 2 scope is Inventory, Purchasing, CNC, Quality Control, Accounts, Delivery and Installation. Do not import the legacy `feature/phase-2-department-access` implementation: it has a divergent history and a different application layout from the current Phase 1 foundation.

## Non-negotiable controls

- Preserve the Phase 1 Django + PostgreSQL backend, React + Vite frontend, UUID identities, division-scoped role permissions and immutable audit-event pattern.
- Every operational record is division-scoped and linked to the relevant order, job, supplier, material, staff member or financial account where applicable.
- Stock, payment, invoice, rate and approval history must be traceable. Posted ledger entries are corrected by reversal/adjustment, never silent deletion or rewriting.
- Only a locked, approved design can be released into production. QC must pass before delivery. Delivery/final-payment rules remain enforced by the Phase 1 order lifecycle.
- Founder has cross-division visibility and configuration authority. Manager and staff access is permission- and division-scoped.
- No invented rates, thresholds, reorder quantities, overhead percentages, work-based payment rates or supplier data. Unspecified values remain configurable or blank.

## Delivery sequence

### P2.1 Inventory foundation
1. Material groups/categories and material master: brand, thickness/specification, variant/colour, unit, sheet dimensions/area, location and minimum stock.
2. Separate purchase and retail rates with effective-dated history. A missing rate is unavailable/null, never zero.
3. Append-only stock ledger: opening, purchase receipt, job issue, return, reusable offcut, wastage, adjustment and closing/reconciliation.
4. Link issues/returns to job/order and employee; snapshot the historical rate at issue time.
5. Offcut register with material/specification, dimensions, usable area, location and lifecycle; reusable offcuts re-enter stock.
6. Division-scoped APIs, Founder controls, audit events, stock balance derivation, low-stock alerts and tests for concurrent/invalid movements.

### P2.2 Purchasing
Supplier master; purchase request → approval → purchase order → invoice → goods receipt → stock update → supplier payment. Enforce Founder-configured Manager limits, receipt discrepancies and invoice/payable links.

### P2.3 CNC and machine operations
Machine registry and configurable operation/rate settings; CNC/laser job scheduling, approved file linkage, material/thickness/area, cutting and engraving minutes, operator, start/end, downtime, waste and evidence. Keep unspecified machine rates configurable.

### P2.4 Quality control
Checklist for design, measurements, cutting, assembly, sticking, polishing, finishing, colour, electrical/LED, appearance and packing. Record inspector, date, remarks and photos. States: Pending, Passed, Failed, Rework Required. Failed/rework QC returns to production; delivery is blocked until pass.

### P2.5 Accounts
Traceable income, expenses, customer/supplier accounts and Cash/Bank/UPI entries. Support receipts, payments, references, reconciliation, receivables/payables and daily/monthly summaries. Distinguish turnover, gross profit, net profit, cash, receivables and payables; do not double-count labour.

### P2.6 Delivery and installation
Statuses: Ready, Scheduled, Out for Delivery, Delivered, Installation Pending, Installation Completed. Capture address, contact, schedule, assigned staff, photos and customer confirmation. Enforce QC clearance and existing payment/approved-credit rules.

## Phase acceptance gates

- Django system checks and migration consistency pass on SQLite and PostgreSQL.
- Automated API tests cover valid workflows, invalid transitions, division isolation, role/permission denial, audit history, reversal rules and edge cases.
- React production build and Playwright tests cover complete user workflows and denied actions.
- No phase is marked complete based only on model/API existence; end-to-end workflow, authorization, data integrity and UI must pass.
- Each module must have documented API, model constraints, permission matrix, audit coverage and test evidence before the next module is accepted.

## Phase 2 initial work order

Start with P2.1 Inventory because purchasing, job material issues, CNC consumption, offcuts, job costing and stock valuation depend on a reliable material master and stock ledger. Do not implement costing formulas by assumption; use only the supplied formula/rate appendix and leave unsupplied values configurable.
