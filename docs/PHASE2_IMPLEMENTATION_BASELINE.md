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

## Finance acceptance audit — current branch review

This section records implementation evidence against the final requirements; it is not a completion sign-off.

### Verified in code

- Operating expenses record division, date, category, description, amount, Cash/Bank/UPI/Other method, reference, optional supplier/order links and actor. Expense entries are append-only and audited.
- Founder approval is required when a Manager expense exceeds the configured division limit or no limit is configured. Approval/rejection decisions require a reason and are retained.
- Supplier invoices and supplier payments are linked to purchase orders/invoices. Customer receipts are linked to sales orders.
- Cashbook reporting exposes customer receipts, supplier payments, approved operating expenses, receivables, payables and payment-method totals.
- Cash/Bank/UPI opening balances are Founder-configured; account balances are derived from opening balance and recorded movements. Missing opening balances are shown as unconfigured, not assumed to be zero.
- Daily and monthly sales/receipt/expense/supplier-payment summaries and division-level sales, receivables, expenses and supplier payments are implemented.
- Statement reconciliation models, API actions and automated tests cover statement lines, matching, duplicate-match prevention, unmatched transactions and zero-variance completion.
- Gross profit is withheld unless all in-period orders have linked job cards and all job costs are complete. Job-cost completeness checks material rates, labour rates, open timers, physical material reconciliation and current cost closure.

### Remaining finance acceptance gaps

- **Net profit is not calculated.** The report deliberately returns net_profit as null; operating-expense allocation and the treatment of costs already included in job costing need a verified, non-duplicating rule.
- **Department revenue allocation policy is confirmed and implemented in the Phase 2 branch.** The Founder manually allocates each Sales Order total across active departments in the same division. The API enforces an exact sum equal to the order total, stores immutable revisions and audit events, and the Finance report exposes department allocated order revenue and gross-profit readiness. Authenticated UI/report acceptance and exact-head CI remain required before sign-off.
- **Profit and loss acceptance remains partial.** Sales, gross-profit status, expenses, receivables and payables are exposed, but a complete P&L including a verified net-profit figure is not yet available.
- The cashbook is an operational cash-movement report, not a complete double-entry general ledger. This is an implementation boundary; the final requirements must be checked before treating a general ledger as an additional acceptance requirement.

### Decisions that must not be guessed

1. Department revenue allocation is decided: Founder manually allocates the full order total per Sales Order. Do not infer equal splits or job-cost-ratio splits.
2. Which expense categories/entries are operating overhead versus direct job costs, and how to prevent duplicate inclusion.
3. Which tax/revenue basis is to be used for P&L reporting where order totals include tax.

Until those rules are confirmed against the source specification or by the Founder, the application must display profit as pending rather than fabricate a value.

## Module compliance audit — evidence reviewed

### Inventory and material ledger — code/UI review
- Material master includes division, category, brand, thickness/specification, variant/colour, unit, paired sheet dimensions, optional minimum stock and storage location. Stock quantity is ledger-derived.
- Purchase and retail rates are separate effective-dated records; stock valuation reports value only when every active ledger cost layer has a known rate.
- Stock movements are immutable and corrected through reasoned reversal entries. Physical stocktakes retain immutable count details and require an approved adjustment movement for non-zero variance.
- Reusable offcuts retain dimensions, usable area, quantity, storage location, source job and source-issue rate snapshot. Database constraints prevent usable area exceeding the physical rectangle. Offcut reuse is a separate stock movement and lifecycle transition.
- Inventory workspace exposes material, movement, rate, offcut and stocktake views. This is code/UI evidence only; full browser workflow and permission matrix still require acceptance evidence.

### Purchasing — code review
- Supplier, purchase request, approval, purchase order, supplier invoice, goods receipt and supplier payment entities/services exist.
- GRN posting rechecks cumulative received quantities under a purchase-order row lock, rejects over-receipt, posts only accepted quantities to stock and updates PO partial/full receipt status.
- Supplier payments are invoice-linked and cannot exceed the outstanding invoice balance.
- Purchasing end-to-end browser acceptance and role/division denial coverage remain part of the final test audit.

### CNC / machine costing — code review
- Founder-only seeding is limited to the five rates supplied in the requirements: laser cutting 20/minute, laser engraving 25/minute, CNC Multy Wood 5mm and 6mm 50/sq ft, and 8mm 60/sq ft. No other rate is seeded.
- Machine rates are division-scoped and effective-dated; machine operation records snapshot the effective rate and calculation basis. Laser operations require minutes; CNC requires processed square feet.
- Machine operation and rate history are immutable. UI and full production-to-cost closure still require end-to-end acceptance.

### Quality control — code/UI review
- Checklist contains all eleven required categories: design, measurements, cutting, assembly, sticking, polishing, finishing, colour, electrical/LED, appearance and packing.
- Inspection requires a result for every checklist item, reason for not-applicable items, photo/evidence, and a rework defect/stage for each failed item. Re-inspection references the latest failed/rework inspection and requires assigned rework stages to be completed.
- Inspection records are immutable; passed latest QC and completed packing are prerequisites for delivery creation.
- The UI represents an uninspected job by absence of an inspection record; persisted inspection statuses are Passed, Failed and Rework Required. Confirm whether the specification's "Pending" label is intended as a pre-inspection UI state or a persisted inspection status before treating this as a gap.

### Delivery and installation — code/UI review
- Delivery records capture address, contact, installation requirement, schedule, assigned staff, evidence and customer confirmation.
- Service transitions enforce Ready → Scheduled → Out for Delivery → Delivered; installation-required jobs then proceed through Installation Pending → Installation Completed.
- Scheduling requires date/time and a division-authorized assignee. Dispatch rechecks payment/approved credit; handover requires customer confirmation and evidence. Delivery creation requires latest QC pass and completed packing.
- Confirmed delivery/installation photos or evidence are required at completion. Full E2E and permission-denial acceptance remain outstanding.

These findings are implementation evidence, not Phase 2 sign-off. The final gate still requires complete source-PDF traceability, UI workflows, authorization tests and exact-head CI.

## Browser and integration acceptance — test-boundary audit (2026-12-16)

### Current evidence classification
- `.github/workflows/backend-ci.yml` runs Django system checks, migration consistency, the full Django test suite on SQLite and PostgreSQL, the React production build, and Playwright browser tests.
- `frontend/e2e/phase2-workspaces.spec.js` installs a catch-all `page.route("**/api/**", ...)` handler and returns in-memory fixture data for the Phase 2 APIs. Its assertions are valid browser/UI workflow checks, but API calls do not reach Django, PostgreSQL, or the real authorization services.
- Therefore, the current Playwright suite must be described as **mock-backed UI workflow coverage**, not full-stack E2E coverage. The green CI run does not close the full-stack browser acceptance gate.

### Required full-stack browser acceptance before Phase 2 sign-off
1. Add a separate Playwright integration profile that starts the real Django API and React app against a disposable PostgreSQL database; do not install a catch-all API route mock in this profile.
2. Create test identities and business fixtures through Django test setup or supported API workflows, not fabricated browser-only responses.
3. Exercise real request → approval → PO → invoice → GRN posting → stock ledger → supplier payment, and QC failure → rework → reinspection → delivery → installation transitions.
4. Verify persisted results by querying the API after each workflow, including stock balances, invoice outstanding amounts, immutable history and delivery event sequence.
5. Add negative browser/API cases for cross-division access and missing permissions for each operational action. Assert server-side 403/404 behavior and verify no state mutation occurred.
6. Run this profile in CI as a distinct required job, with a unique test database and deterministic cleanup. Keep mock-backed UI tests as a fast, separate suite.
7. Record test names, exact tested commit, database engine, and job URL in the acceptance evidence. Do not mark the full-stack gate complete until the non-mocked job is green on the exact PR head.

This is a test-coverage gap and an explicit acceptance task; it is not evidence that the current backend workflow or existing mocked UI tests are failing.

### Live API integration smoke profile — initial implementation
- A separate Playwright profile now starts the real Django development server against a disposable PostgreSQL database in CI; it does not install API route mocks.
- Initial live checks cover the real CSRF endpoint, anonymous session identity rejection, and invalid-credential login rejection.
- This is an initial live HTTP/API integration smoke gate only. It does **not** yet exercise authenticated Inventory/Purchasing/QC/Delivery workflows or replace the required full-stack business-flow and cross-division authorization browser tests above.
