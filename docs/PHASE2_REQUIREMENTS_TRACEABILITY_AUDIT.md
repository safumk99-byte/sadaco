# SADACO Phase 2 — Requirements Traceability Audit

**Audit date:** 2026-12-24  
**Source of truth:** `SADACO_ERP_Final_Requirements_v2.pdf` (Final Requirements & Functional Specification)  
**Implementation branch reviewed:** `phase-2/factory-finance`  
**Related live browser test branch:** `phase-2/live-authenticated-e2e`  
**Status:** Updated with 2026-12-24 exact-head CI evidence — NOT a Phase 2 completion sign-off.



## Export data acceptance update — 2026-12-25

- Commit `7c94d5944d185c591d545b3431320fb16b9d23c4` adds assertions that exported CSV and XLSX material-rate rows exactly match source material, division, rate type, rate, effective date and source reference.
- The same test verifies that a date-filtered empty result still returns the complete CSV header row.
- This supplements existing checks for all five export datasets, all three formats, authenticated downloads and division/permission denial.
- This new data-value/empty-result acceptance test is **pending exact-head CI**; do not mark export data correctness closed until that run passes.

## Exact-head CI update — 2026-12-25

- Commit `84ffcf28407ec8c0c73210cf8ba679200ecf4e3d` passed Backend CI run `51723012804` (#1198).
- Django checks, migration consistency, SQLite migrations/tests, PostgreSQL migrations/tests, React production build, mock-backed browser tests, and the non-mocked authenticated live Django API Playwright job all passed.
- The live job ran 16 tests; all 16 passed. Coverage included authenticated inventory and purchasing workflows, expense approval/cashbook behavior, production costing, QC/rework/delivery/installation, stocktake approval, department revenue allocation, costing templates/pricing modes, exports, finance reconciliation, and permission/division-scope assertions.
- The PostgreSQL-only simultaneous outbound API acceptance test ran as part of the PostgreSQL test job. Its worker-thread cleanup was corrected to close each thread's own Django connection explicitly. The overall PostgreSQL job passed, so the earlier test-database teardown failure is resolved on this exact commit.
- **Concurrency gap reclassified as acceptance-tested:** the deterministic 10-unit / two competing 7-unit outbound API test passed within the successful PostgreSQL job. This closes only the specific simultaneous stock-posting acceptance case; it does not close the broader staff permission matrix.
- PR #2 remains Draft/Open/Unmerged. Green CI is not a Phase 2 completion sign-off.

## Evidence reviewed

- Phase 2 implementation baseline and its module-level code/UI review.
- PR #2 changed-file inventory, including Inventory, Purchasing, Machine Operations, QC, Delivery, Finance, Job Costing, migrations, tests and React workspaces.
- PR #3 authenticated Playwright workflows and CI run #1028 on head `1f91bc63f79f1c51b30e8942c049906f1e807446`.
- Targeted review of `job_costing_models.py`, `job_costing_services.py`, `job_costing_views.py`, `finance_report_views.py`, `finance_services.py`, `inventory_views.py`, machine scheduling views and the Inventory, Production and Finance workspaces.

## Requirements traceability

| Requirement area | Evidence found | Audit result / remaining acceptance |
|---|---|---|
| Inventory material master, separate purchase/retail rates, sheet area, stock ledger, low-stock and valuation | Inventory models/services/API and Inventory workspace expose material attributes, rate history, ledger-derived stock, low-stock filtering and valuation completeness. | Code/UI evidence exists. Complete acceptance still needs the full role/permission matrix, invalid/concurrent movement cases and export evidence. |
| Offcuts, returns, wastage and physical stocktake | Offcut lifecycle, source-issue links, immutable movements, stocktake approval and reversal are implemented. PR #2 production costing E2E exercises offcut return/consume and material reconciliation. Exact-head PR #2 workflow #1161 adds authenticated stock reversal acceptance: required reason, immutable compensating entry linked to the original movement, correct direction/quantity and duplicate-reversal rejection. | Core reversal path has live authenticated evidence. Backend tests cover offcut return/reversal sequencing; Workflow #1183 adds authenticated API evidence for stocktake adjustment reversal. Remaining acceptance is the distinct staff-level permission and concurrent/invalid movement matrix. |
| Purchasing and suppliers | Supplier, request, approval, PO, invoice, GRN, accepted/rejected quantity and invoice-linked payment workflows exist. PR #3 exercises authenticated request → approval → PO → invoice → GRN → stock posting → payment, with division isolation. | Main workflow has live authenticated E2E evidence. Additional role-denial and edge-case coverage must be checked against every action. |
| CNC / laser and machine scheduling | Effective-dated machine rates, immutable operation snapshots, machine registry, schedule lifecycle, maintenance state and evidence are implemented. PR #3 exercises CNC/laser costing and schedule start/hold/resume/complete. | Main live path exists. Verify every supplied rate, multiple operations, maintenance/overlap denial and staff permissions on exact head. |
| Job costing — actuals | Job cost calculation aggregates material, wastage, machine, labour and additional cost adjustments; estimates retain physical planning dimensions and revisions; closure checks rate completeness, open timers and material reconciliation. | Authenticated live E2E now covers material issue/consumption/wastage/offcut reconciliation, multiple machine operations, labour timer/rate snapshot, estimate-vs-actual across additional cost categories, job-cost closure/variance and post-closure mutation denial (PR #2 run #1154, 16 passed). Remaining: independently audit the category-to-formula mapping against every Appendix formula and test exceptional cases such as overlapping timers and machine maintenance/overlap denial. |
| QC and rework | Checklist, immutable inspection history, failed/rework/pass transitions and delivery prerequisites are implemented. PR #3 production E2E exercises fail → rework → reinspection pass. | Main live path exists. Confirm station-level checks, every checklist category, evidence requirements and permission-denial cases. |
| Delivery and installation | Schedule, dispatch, delivered, installation pending/completed, assigned staff, evidence and customer confirmation are implemented. PR #3 exercises the full delivery/handover path. | Authenticated live E2E covers QC failure → rework → reinspection pass → packing → delivery/installation, but the seeded Sales Order has Founder-approved credit. Backend `tests_delivery.py` separately verifies creation is blocked without final payment/approved credit and dispatch re-checks payment/credit after scheduling. Remaining: add an authenticated live API negative test for the denial and retain role/division denial evidence. |
| Finance expenses, approval, cashbook and supplier/customer accounts | Append-only expenses, Founder approval, supplier payments, cashbook, opening account balances, statements and reconciliation are implemented. PR #2 exact-head live E2E run #1115 exercises pending-expense exclusion, Manager approval denial, Founder approval inclusion and Founder rejection exclusion from cashbook; 8 live E2E tests passed. | Authenticated live E2E run #1154 exercises expense approval/rejection and cashbook inclusion/exclusion, Finance role matrix, customer/supplier statements and reconciliation. Remaining: verify edge cases for reversal/correction, cash/bank/UPI account separation and division/department authorization matrix. |
| Gross profit / net profit / P&L | Finance report calculates gross profit only when job-cost coverage is complete. The API explicitly returns `net_profit: null` and a pending status. | **Open requirement gap.** Final specification calls for gross/net profit and P&L. Do not calculate net profit until verified rules prevent double-counting job labour and define treatment of operating expenses, overhead allocation and tax-inclusive order revenue. |
| Department profitability | Founder-approved, revisioned allocation API and Sales Orders UI allocate each order total across active departments in its division. Every allocation revision is append-only, exact-total validated, Founder-only, and audit logged. Finance report shows department allocated order revenue and gross profit only when allocation and department job-cost coverage are complete. | Allocation policy is now confirmed as manual per order by Founder. Authenticated Founder allocation workflow and report verification were exercised in prior exact-head live CI; current PR #2 run #1115 also passes all four CI jobs. Remaining acceptance: expand division/department authorization matrix and retain exact-head evidence. Net profit/tax treatment remains separate and pending. |
| Costing templates and pricing modes | `JobCostingTemplate` model/API and Production workspace support reusable, Founder-managed templates; pricing calculator supports fixed profit, percentage markup, target margin, manual, wholesale, retail and bulk, with discount and separate margin/markup outputs. | PR #2 run #1154 authenticated E2E exercises Founder-managed costing templates and pricing modes, including validation/permission cases. Remaining: explicitly prove applying a saved template populates a job-cost estimate (not merely template CRUD) and verify no unsupplied rate is inferred. |
| PDF / Excel exports | `OperationalExportView` implements material-rates, purchases, stock, job-costing and profitability datasets in CSV/XLSX/PDF with division/permission scoping; Inventory, Purchasing, Production and Finance workspaces expose downloads. Frontend query parameters now use `export_format` to avoid DRF's reserved `format` negotiation parameter. | PR #2 run #1154 authenticated E2E verifies five export datasets in CSV/XLSX/PDF, division scoping/permission denial and React UI download actions. Remaining: verify row-level data correctness against source records and malformed/empty export behavior. |
| Salary / labour allocation | Founder can seed the four supplied monthly salary-derived hourly rates (Manager ₹25,000; Muhaimin ₹15,000; Junaid ₹11,000; Ashiq ₹10,000) using the source-specified default of 214.5 productive hours/month. Founder may configure the monthly productive-hours basis; seeding is division-membership scoped, effective-dated, idempotent and audited. Work-time entries snapshot the applicable rate. Shibili/Sakeer work-based rates remain unset. | Implementation, idempotency, division-scope and configurable-basis tests added. Exact-head CI must pass; Founder must load rates only for divisions where the named employees are assigned. Salary/payroll administration itself remains Phase 3. |
| Finance ledger scope | Cashbook is based on Founder-configured opening balances plus recorded receipts, approved expenses and supplier payments. | It is an operational cash-movement report, not a full double-entry general ledger. Do not describe it as a complete GL unless the source requirements or an approved decision require and implement one. |

## Founder decision and implementation — department revenue allocation

- Founder decision: for each Sales Order, the Founder manually assigns the full order total across one or more active departments in that order's division. The allocation sum must exactly equal `SalesOrder.grand_total`; no equal split or job-cost ratio is inferred.
- API: `POST /api/sales-orders/{id}/department-revenue-allocation/` is Founder-only. `GET` returns the current revision. A correction creates a new revision; previous rows remain immutable.
- Every successful revision records actor, timestamp, before/after allocation snapshot and reason in the audit history. Duplicate departments, inactive/foreign-division departments, non-positive values and mismatched totals are rejected.
- Sales Orders workspace exposes the Founder allocation editor. Finance reports expose department allocation and gross-profit readiness, with `Pending Allocation` when any order in that division lacks an allocation.
- Net profit remains pending until expense classification, overhead allocation, duplicate job-labour treatment and tax/revenue basis are explicitly settled.

## Exact-head CI evidence — refreshed 2026-12-24

**PR #2 prior head:** `8a1330d6b1423d7047f46265069b2fb7b6108d2e`  
**PR #2 prior workflow #1150:** run `51502043915` — all four jobs passed on the prior PR #2 head.

**PR #2 latest tested head:** `9a14034c2207bce9db8b8f54482a86be77cff12f`  
**PR #2 workflow #1154:** run `51531449089` — all four jobs passed (Django/SQLite, React build/browser tests, PostgreSQL, authenticated live API E2E); live Playwright: **16 passed (29.8s)**. Test #13 is the newly added authenticated stocktake draft → approve test.

**PR #4 acceptance head:** `e00e11d7794eb758b2aff76b4dc38703e6e36e98`  
**PR #4 workflow #1151:** run `51510550123` — all four jobs passed:
- Django checks, migration consistency, SQLite migrations and full SQLite test suite — PASS.
- React production build and frontend Playwright browser tests — PASS.
- PostgreSQL checks, migrations and full PostgreSQL test suite — PASS.
- Non-mocked authenticated PostgreSQL Playwright suite — **16 passed**.

Authenticated live E2E evidence in run #1151:
1. Founder-managed costing templates and all pricing modes — PASS.
2. React UI report downloads — PASS.
3. Five operational export datasets in CSV, XLSX and PDF — PASS.
4. Export division scoping and permission denial — PASS.
5. Finance role matrix and statement reconciliation — PASS.
6. Inventory stock ledger and division/permission boundaries — PASS.
7. Purchasing request → approval → PO → invoice → GRN/stock posting → supplier payment — PASS.
8. Expense approval/rejection and cashbook inclusion/exclusion — PASS.
9. Design approval, job card, material issue, actual consumption, wastage and offcut reconciliation — PASS.
10. Multiple machine operations and rate snapshots — PASS.
11. Labour timer/rate snapshot, estimate-vs-actual and additional cost categories — PASS.
12. Job-cost closure, variance and post-closure unauthorized mutation checks — PASS.
13. QC rework/reinspection, packing, delivery and installation lifecycle — PASS.
14. Authenticated stocktake draft → approval — PASS.
15. Founder department revenue allocation, invalid-total rejection and revision history — PASS.
16. Anonymous/invalid-credential API protections — PASS.

PR #3 workflow #1028 on head `1f91bc63f79f1c51b30e8942c049906f1e807446` also passed all four jobs, including authenticated Purchasing and Production E2E tests. However, PR #3 is now **diverged** from the current PR #2 branch (37 commits ahead, 153 behind; merge base `90586a993706097babca3fc6c7bc289ee5af0625`). Its seed and Playwright configuration differ from the current PR #2 fixture. Do not merge PR #3 or force-update it. Its useful workflow coverage is now substantially duplicated by the adapted PR #2/PR #4 live tests.

The exact-head PR #2 run #1154 supersedes earlier acceptance evidence and closes the tested authenticated flows for expense approval/rejection, statement reconciliation, cost snapshots/variance/closure, exports, costing-template/pricing validation and stocktake approval. The delivery payment-denial negative case, saved-template-to-job application, remaining edge-case matrix and final PDF-wide traceability are still open. CI success is not, by itself, Phase 2 sign-off.

## Remaining Phase 2 sign-off work

1. Complete a final line-by-line source-PDF traceability review, checking each requirement against implementation, UI, permission/integrity tests and exact-head CI evidence.
2. Close only genuinely unproven acceptance cases: staff-level permission combinations and concurrent/invalid stock movement API behavior; machine maintenance/overlap denial and timer-overlap costing; QC checklist/evidence combinations and division boundaries. Backend/service tests already cover offcut return/reversal sequencing, stocktake approval/concurrency guards, machine maintenance/overlap, QC evidence/checklist/rework rules, and delivery payment/credit service guards. Workflow #1183 adds authenticated API stocktake adjustment reversal evidence; Workflow #1177 adds authenticated dispatch-time payment/credit denial evidence.
3. Confirm Founder configuration of supplied labour rates only for employees assigned to the relevant division; do not seed unsupported work-based rates.
4. Resolve the known accounting-policy implementation gap before claiming a complete accrual P&L: controlled expense classification, supplier invoice/GRN/stock recognition, auditable overhead allocation, salary/job-labour non-duplication and tax basis. Until then Net Profit must remain Pending/null.
5. Safely retire or reconcile the diverged PR #3 branch without force-pushing or losing its useful test coverage; keep PR #2/PR #4 unmerged until the final review is complete.
6. Run the full CI suite again on the final exact PR head after any required fixes and record the resulting commit/run evidence.

## Founder accounting-basis decision — approved for implementation

- **Management Profit & Loss / profitability reporting basis:** Accrual.
- **Cashbook / cash movement reporting basis:** Cash.
- **Job costing:** Actual captured cost basis; incomplete cost coverage remains explicitly pending.
- **Receivables and payables:** Accrual balances, separately shown from cash receipts/payments.
- The Finance Reports API now identifies its management profitability basis as `accrual`; the Cashbook API identifies its basis as `cash`. This is policy metadata and does not imply a complete accrual P&L is already available.
- Net Profit remains `null` / Pending until expense classification, inventory/purchase recognition, overhead allocation, salary-versus-job-labour non-duplication and tax treatment are explicitly configured and tested. The current sales-order total and job-cost coverage are not sufficient to claim a fully compliant accrual P&L.
- This policy selection does not authorize assumptions about tax-exclusive/inclusive amounts, overhead percentages, expense categories or stock valuation.

## Finance acceptance review — latest verified exact-head CI

**Verified PR #2 head:** `9e8de699ac7392f25d2ca95c9f515f02f403ba40`  
**GitHub Actions run:** [#49945107444](https://github.com/safumk99-byte/sadaco/actions/runs/49945107444) — all four jobs completed successfully on 2026-12-17.

- SQLite Django suite: 328 tests, 1 skipped, no failures.
- PostgreSQL Django suite: 328 tests, no failures.
- React production build and Playwright browser suite: passed.
- Non-mocked authenticated live API E2E: 7 passed, including Founder department revenue allocation, invalid-total rejection, revision correction and Finance report verification.
- Django system checks, migration consistency and database migrations: passed.

### Net profit / P&L — deliberately not calculated

The current API returns `net_profit: null` and a pending status. The UI also labels Net Profit as pending. This is intentional: the source requirements do not fully define the accounting policy needed to derive a defensible net-profit figure from the available operational ledgers.

The following Founder/accounting decisions remain required before enabling a numeric Net Profit:
1. **Expense classification:** identify which expense categories are operating expenses, direct job costs, capital expenditure, financing costs or other non-operating items. A free-text `ExpenseRecord.category` cannot safely establish this classification.
2. **Supplier purchasing treatment:** define whether supplier invoices, supplier payments, GRN/stock valuation and material consumption are recognized in the P&L, and how to avoid counting the same purchase both as stock/material job cost and cash outflow.
3. **Overhead allocation:** define which overhead pools are included and the approved allocation basis across divisions, departments and jobs. No percentage or ratio is assumed.
4. **Payroll and labour non-duplication:** salary/payroll must be recognized once as a business expense; job labour snapshots are cost attribution and must not be posted a second time as salary expense.
5. **Tax and revenue basis:** define whether reports are tax-exclusive or tax-inclusive, the tax components to exclude/include, and whether the P&L is accrual-based or cash-based for revenue and expense recognition.

Until these rules are approved and represented as explicit, auditable configuration/classification data, the system must continue returning `null` for Net Profit rather than presenting an inaccurate number. Cash movement, gross profit (when job-cost coverage is complete), and department gross-profit readiness remain separately reported metrics; none should be labelled Net Profit.

### Accrual P&L source-requirement implementation review

The final requirements specify total production cost as material + machine + labour + consumables + wastage + packing + delivery/installation + allocated overhead; overhead allocation is Founder-configurable and no fixed percentage may be assumed (Appendix A/C; Part B §§27, 38–41).

Code review confirms:
- Job-level actual cost adjustments already support an explicit `overhead` cost type and are included in job costing when an authorized user records an actual amount.
- That mechanism is a manual job-level cost entry. It is **not** a Founder-configured overhead allocation policy: there is no evidenced allocation pool, effective-dated allocation basis, division/department distribution rule or auditable automatic calculation.
- Finance expense categories are free text today; they do not yet carry a controlled P&L classification. Therefore operating expenses cannot safely be mapped into a complete accrual P&L without additional classification configuration.
- Supplier invoice/payments and stock movements are separate operational records. A consistent accrual P&L must use stock/material consumption and recognized supplier liabilities without counting supplier cash payments again as expenses.

**Acceptance boundary:** existing manually entered job overhead remains a valid job cost. Automated overhead allocation, expense classification and consolidated accrual P&L remain open. Do not infer allocation percentages, expense-account mappings, tax treatment or inventory valuation methods.

### Phase 2 sign-off status

Department revenue allocation and its live authenticated acceptance are now implemented and verified on the exact PR head. Net Profit accounting policy is the remaining known business-rule blocker in the finance area. The broader Phase 2 sign-off still depends on the other module-specific acceptance items listed in this audit; green CI is not, by itself, proof that every PDF requirement is closed.

## Exact-head CI update — 2026-12-24 (latest)

**PR #2 tested head:** `af5072999c214f683c1a8a9eb5896b9bb234c305`  
**GitHub Actions workflow #1172:** [run 51553616030](https://github.com/safumk99-byte/sadaco/actions/runs/51553616030) — **all four jobs passed**:
- React production build and frontend browser tests — PASS.
- Django system checks, migration consistency, SQLite migrations and tests — PASS.
- PostgreSQL system checks, migrations and tests — PASS.
- Non-mocked authenticated PostgreSQL API Playwright suite — PASS.

The exact-head run verifies the saved costing-template application flow and its lifecycle guards: missing verified line amounts are rejected; valid supplied amounts create estimate revision rows; inactive templates return 404; applying a template to a closed job returns 400; and a user without access to the job receives 404 before the action-level permission check. The last case is intentionally asserted as 404 because the job queryset is scoped and the object is not visible to that user. Workflow #1171 failed only because the test expected 403; commit `af507299` corrected that assertion to match the API's scoped-object behavior, and #1172 passed.

The live test currently does **not** independently prove the foreign-division template denial, nor does this CI run close the remaining module edge-case matrix or full line-by-line PDF acceptance. Backend lookup is division-filtered, but retain that distinction until an explicit negative live test is added. The delivery workflow live test includes unpaid-order creation denial and Founder-approved credit flow; backend tests separately cover payment re-check at dispatch.

PR #2 remains Draft/Open/Unmerged. Workflow success is evidence for the tested paths only; it is not Phase 2 completion or merge approval.

## Non-negotiable controls

- Do not invent rates, taxes, thresholds, overhead percentages, supplier data, revenue allocation or work-based pay rates.
- Keep financial, stock, rate, approval and workflow history auditable and immutable; use reversals/corrections rather than silent rewrites.
- Do not merge PR #2 or PR #3 without explicit approval.
- Do not mark Phase 2 complete until every applicable acceptance item has implementation, authorization, integrity, UI and exact-head CI evidence.

## Exact-head CI evidence — 2026-12-24 refresh

**PR #2 tested feature head:** `368f5589447c970e6f3f8c73922f864942fef3e4`  
**GitHub Actions workflow #1161:** [run 51539054823](https://github.com/safumk99-byte/sadaco/actions/runs/51539054823) — **all four jobs completed successfully**:
- Django system checks, migrations and SQLite tests — PASS (331 tests, 1 skipped).
- React production build and frontend browser tests — PASS.
- PostgreSQL migrations and full test suite — PASS.
- Non-mocked authenticated PostgreSQL API Playwright — **16 passed (30.2s)**.

The exact-head live API run includes the authenticated inventory workflow in `frontend/e2e-live/authenticated-inventory.spec.js`. It verifies a stock movement can be reversed only with a reason; the reversal is a compensating immutable ledger entry with the original movement reference, matching quantity and OUT direction; duplicate reversal is rejected. The same live suite also verifies Purchasing request → approval → PO → invoice → accepted GRN stock posting → supplier payment, expense approval/rejection and cashbook inclusion/exclusion, division isolation and permission denial. The separate authenticated production-costing workflow continues to cover material issue/consumption, wastage/offcut reconciliation, machine and labour snapshots, job-cost closure and variance.

This run supersedes earlier exact-head CI evidence for the PR #2 branch. It does **not** close the remaining acceptance gaps: saved-template-to-estimate application, authenticated live delivery payment-denial test, remaining edge-case/permission matrix, Founder configuration confirmation for supplied labour rates, and complete line-by-line PDF traceability. Net Profit remains Pending/null until the controlled expense classification, inventory/purchase recognition, overhead allocation, labour non-duplication and tax basis are implemented and verified.

PR #2 head is `368f5589447c970e6f3f8c73922f864942fef3e4`, **Draft / Open / Unmerged**. CI is green; this is not Phase 2 sign-off or merge approval.

## Combined acceptance work — 2026-12-24

The 11-page `SADACO_ERP_Final_Requirements_v2.pdf` was read page-by-page for this review. The scope includes Part A §§1–26, Part B §§27–42 and Appendix A–D. This review confirms that the source requirements do not authorize inventing missing retail rates, Shibili/Sakeer work-based rates, additional machine/material rates, supplier/reorder values, standard wastage percentages, overhead percentages or tax treatment.

### New implementation in progress

- Commit `a90a940ddde0d562a379f1d89dee22b4895e2475`: adds `POST /api/job-cards/{id}/costing/apply-template/`. It is division-scoped, rejects inactive/foreign-division templates and closed jobs, requires one positive user-verified amount per template line, creates immutable estimate rows in a new revision and records an audit event. It does not infer prices or rates from a template.
- Commit `923f3f99fb6534d5245fa0a1e43401cef7c5318c`: adds authenticated live Playwright coverage for applying a saved template, rejecting missing line amounts and checking the resulting estimate rows.
- Commit `72ed90ab9698b661372b2ac5c2561eea5ebe97f3`: adds a backend delivery test proving an unpaid order without Founder-approved credit cannot create a delivery record.
- Commit `1b590492599efd368e8ff47714567ac45abd53cc`: normalizes the expected Decimal serialization in the live estimate test.

### CI for combined work

The latest code head `1b590492599efd368e8ff47714567ac45abd53cc` has workflow #1166 / run `51541003613` queued. Earlier workflow runs #1162–#1165 cover intermediate commits and are not substitutes for final exact-head validation. No new implementation in this section is accepted until the latest exact-head SQLite, PostgreSQL, frontend and authenticated live API jobs all pass.

### Remaining acceptance — not signed off

1. Saved-template application must pass exact-head live API tests, including closed-job, inactive-template, foreign-division and non-Founder permission denials.
2. Delivery payment denial: backend tests cover creation denial without payment/approved credit and service-level dispatch recheck; authenticated API-level dispatch denial is now covered by commit `ad14285b11de555a051e25fc0f1fc28a831e6d85` and Workflow #1177. Authenticated API creation-denial remains separate from the service-level creation test if the final permission matrix requires that boundary.
3. Edge-case/permission matrix still requires exact-head evidence for staff-level inventory correction permissions, concurrent/invalid stock movement API behavior, machine maintenance/overlap denial, overlapping labour timers, QC checklist/evidence combinations and division boundaries. Offcut return/reversal sequencing and stocktake reversal now have backend and/or authenticated API coverage as described above.
4. Accrual P&L is not safely computable from current free-text expense categories and operational purchase/cash ledgers. Controlled expense classification, stock/invoice recognition, overhead pool/allocation basis, salary/job-labour non-duplication and tax/revenue basis remain explicit accounting-policy/configuration work. Until those are implemented and tested, Net Profit must remain null/Pending.
5. This is a source-PDF-wide review baseline, not yet a signed requirement-by-requirement acceptance matrix. Each applicable requirement still needs implementation/UI evidence, permission/integrity tests and exact-head CI linkage.

PR #2 remains Draft/Open/Unmerged. This combined work does not authorize a merge or Phase 2 completion sign-off.


## Exact-head CI evidence — 2026-12-24 (Workflow #1175)

**PR #2 tested head:** `00804f9a23d1fbdea279fe08f138f8e9678fd62d`  
**GitHub Actions workflow #1175:** [run 51556471054](https://github.com/safumk99-byte/sadaco/actions/runs/51556471054) — **all four jobs passed**:
- Django checks, migrations and SQLite tests — PASS.
- React production build and frontend browser tests — PASS.
- PostgreSQL checks, migrations and tests — PASS.
- Non-mocked authenticated PostgreSQL API Playwright tests — PASS.

The authenticated production-costing E2E now explicitly creates a costing template in division `LIVE-E2E-B` and attempts to apply it to a job in division `LIVE-E2E-A`; the expected result is 404. The test discovers the division through the registered `/api/crm-form-options/` endpoint. This replaces an earlier invalid test endpoint (`/api/divisions/`) before acceptance. Workflow #1175 validates the corrected test on the exact PR head.

PR #2 remains Draft/Open/Unmerged. This exact-head CI result closes the saved-template application and foreign-division denial tests covered by this workflow only. It does not close the remaining edge-case/permission matrix, dispatch-time payment-denial acceptance, Founder confirmation of supplied labour-rate configuration, or the final line-by-line PDF traceability matrix. Net Profit remains null/Pending pending controlled accrual accounting configuration. CI success is not Phase 2 sign-off or merge approval.


## Exact-head CI evidence — 2026-12-24 (Workflow #1177)

**PR #2 tested head:** `ad14285b11de555a051e25fc0f1fc28a831e6d85`  
**GitHub Actions workflow #1177:** [run 51561386873](https://github.com/safumk99-byte/sadaco/actions/runs/51561386873) — **all four jobs passed**:
- Django checks, migrations and SQLite tests — PASS.
- React production build and frontend browser tests — PASS.
- PostgreSQL checks, migrations and tests — PASS.
- Non-mocked authenticated PostgreSQL API Playwright tests — PASS.

Commit `ad14285b11de555a051e25fc0f1fc28a831e6d85` adds an authenticated API-level dispatch payment/credit denial test. The test creates and schedules a delivery through the API, removes the approved-credit fixture, then verifies dispatch returns HTTP 400, the delivery remains scheduled and no extra delivery event is written. The exact-head workflow passed, so this dispatch-denial case is now verified.

### Coverage classification to prevent duplicate work

Existing backend tests already cover stock-ledger integrity and reversal rules, stocktake approval/concurrency guards, offcut return/reuse/reversal sequencing, QC evidence/checklist/rework rules, machine scheduling/maintenance/overlap guards, and delivery service-level payment/credit checks. These must not be re-added as new backend tests merely because they remain listed in older audit sections. Final acceptance should distinguish:
- backend/service/model coverage already present;
- authenticated live API/browser coverage proven on an exact PR head;
- genuinely outstanding UI/API permission combinations or source-PDF requirements without evidence.

PR #2 remains Draft/Open/Unmerged. Workflow #1177 is a successful exact-head validation, not a Phase 2 sign-off or merge approval. Net Profit remains null/Pending until the controlled accrual accounting rules are implemented and tested.


## Exact-head CI evidence — 2026-12-24 (Workflow #1178)

**PR #2 tested head:** `60b4fd72ef04a39b90a204d0291a802f4b5adcf3`  
**GitHub Actions workflow #1178:** [run 51590602303](https://github.com/safumk99-byte/sadaco/actions/runs/51590602303) — **all four jobs passed**:
- Django checks, migrations and SQLite tests — PASS.
- React production build and frontend browser tests — PASS.
- PostgreSQL checks, migrations and tests — PASS.
- Non-mocked authenticated PostgreSQL API Playwright tests — PASS.

This exact-head run validates the audit update recording the authenticated delivery dispatch payment/approved-credit denial test. It confirms the test suite and application checks on commit `60b4fd72ef04a39b90a204d0291a802f4b5adcf3`; it does not independently prove every Phase 2 source-PDF requirement or complete the outstanding accounting-policy configuration.

PR #2 remains Draft/Open/Unmerged. Workflow #1178 is CI evidence, not merge approval or Phase 2 sign-off.


## Exact-head CI evidence — 2026-12-24 (Workflow #1183)

**PR #2 tested head:** `ab5e45d900c97c195d8f975c411a345eb63b2a37`  
**GitHub Actions workflow #1183:** [run 51602091669](https://github.com/safumk99-byte/sadaco/actions/runs/51602091669) — **all four jobs passed**:
- Django checks, migrations and SQLite tests — PASS (334 tests, 1 skipped).
- React production build and frontend browser tests — PASS.
- PostgreSQL checks, migrations and tests — PASS.
- Non-mocked authenticated PostgreSQL API Playwright tests — PASS.

This exact-head run validates the authenticated stocktake correction test: a stocktake is approved, its generated adjustment movement is reversed through the API with a required reason, the approved stocktake record remains unchanged, the reversal links to the original adjustment, and the ledger quantity returns to the pre-stocktake balance. The test verifies the API behavior and auditable compensating movement; it does not mutate or delete the approved stocktake history.

PR #2 remains Draft/Open/Unmerged. Workflow #1183 is successful exact-head CI evidence, not a Phase 2 sign-off or merge approval. The remaining final source-PDF traceability/acceptance review and controlled accrual P&L configuration remain open. Net Profit must remain null/Pending until the required accounting classifications and allocation rules are implemented and tested.


## Exact-head CI evidence — 2026-12-24 (Workflow #1184)

**PR #2 tested head:** `f0379fb154a28cd8cf383922243e6b750ab1023c`  
**GitHub Actions workflow #1184:** [run 51605282807](https://github.com/safumk99-byte/sadaco/actions/runs/51605282807) — **all four jobs passed**:
- Django checks, migrations and SQLite tests — PASS.
- React production build and frontend browser tests — PASS.
- PostgreSQL checks, migrations and tests — PASS.
- Non-mocked authenticated PostgreSQL API Playwright tests — PASS.

This run validates the documentation-only update that records Workflow #1183's stocktake adjustment reversal acceptance. It confirms the audit document change does not break the tested application/CI baseline. It is not new functional coverage and does not constitute Phase 2 sign-off.


## Exact-head CI evidence — 2026-12-25 (Workflow #1193)

**PR #2 tested head:** `6c19d030b782d452ecc32e4dd571cabf37dbf46f`  
**GitHub Actions workflow #1193:** [run 51692715247](https://github.com/safumk99-byte/sadaco/actions/runs/51692715247) — **all four jobs passed**:
- Django checks, migrations and SQLite tests — PASS.
- React production build and frontend browser tests — PASS.
- PostgreSQL checks, migrations and tests — PASS.
- Non-mocked authenticated PostgreSQL API Playwright tests — PASS.

The tested change adds API acceptance coverage that one employee cannot start a second active work timer while their first timer remains open. The initial test placement caused a SQLite test error because it was placed under the model-test class; commit `6c19d030` moves it into `ProductionAPITests`. Workflow #1193 validates the corrected test on the exact PR head.

The preceding exact-head Workflow #1191 (commit `6f984ca951fa37c4439d8176b902b16e75ddc87e`) also passed all four jobs and verifies machine schedule API rejection for overlapping active schedules and machines in maintenance.

PR #2 remains Draft/Open/Unmerged. These runs close only the named test paths; they do not establish full Phase 2 completion. Remaining sign-off work includes final PDF requirement-by-requirement traceability, Founder confirmation of configured labour rates, and controlled accrual P&L policy/configuration (expense classification, inventory/purchase recognition, overhead allocation, labour non-duplication and tax/revenue basis). Net Profit remains null/Pending until those rules are approved, implemented and tested.


## Deep gap audit refresh — 2026-12-25 (Workflow #1195)

**Reviewed branch head:** `0e98b3e1e2759b7e09152c9f1a36d3a8884803b1`  
**PR #2:** Draft / Open / Unmerged.  
**GitHub Actions Workflow #1195:** [run 51696679925](https://github.com/safumk99-byte/sadaco/actions/runs/51696679925) — all four jobs completed successfully on this exact head:
- React production build and browser tests — PASS.
- Django checks, migrations and SQLite tests — PASS.
- PostgreSQL checks, migrations and tests — PASS.
- Non-mocked authenticated live API E2E — PASS.

### New exact-head inventory API evidence

Commit `0e98b3e1e2759b7e09152c9f1a36d3a8884803b1` extends `test_stock_api_requires_configured_permission_and_posts_atomically`:
- Blank/whitespace reversal reason returns HTTP 400 and creates no ledger row.
- Valid reversal returns HTTP 201 and creates a compensating reversal movement.
- A second reversal attempt returns HTTP 400 and does not create another movement.
- The test asserts the ledger contains only the original movement and one reversal.

Workflow #1195 passed this test on the exact branch head. This closes the specific API-level missing-reason and duplicate-reversal acceptance gap. It does not establish simultaneous concurrent stock-posting behavior.

### Reclassified gaps after reviewing current tests and services

The following are already covered at backend/service/model level and should not be duplicated as generic tests:
- Inventory negative-stock prevention, invalid/non-finite quantity and rate, foreign-division material rejection, append-only ledger, reversal and stocktake adjustment correction.
- Offcut return/reuse/reversal dependency and stocktake approval guard when book stock changes.
- Machine schedule overlap and maintenance guards.
- One-open-labour-timer-per-employee API validation.
- QC evidence requirement, checklist result/defect consistency, rework and reinspection sequencing.
- Delivery creation/dispatch payment or approved-credit guard.
- Saved costing-template application, invalid/inactive/closed-job and foreign-division checks.
- Export formats and division/permission scoping.

### Confirmed remaining acceptance gaps

1. **Staff permission matrix:** isolated role checks exist, but there is no complete role × action × division × department acceptance matrix across Inventory, Purchasing, Production, QC, Finance and Delivery. Add only missing combinations; preserve intentional 403 versus scoped-object 404 behavior.
3. **Job-costing formula traceability:** live workflow coverage exists, but each Appendix A/C cost formula and category must be mapped to its implementation source, input provenance, snapshot rule, validation and test. Confirm packing, delivery/installation, consumables and overhead treatment without inventing rates or allocation percentages.
4. **QC acceptance matrix:** backend rules exist; complete authenticated UI/API coverage for each checklist category, evidence behavior, role denial and division isolation is not yet demonstrated.
5. **Export data correctness:** format/download and scope tests exist; independently reconcile exported row values/totals to source records and exercise empty datasets and malformed date/filter inputs.
6. **Accrual P&L:** controlled expense classification, stock/invoice accrual recognition, auditable overhead pool/allocation, salary/job-labour non-duplication and tax/revenue basis remain unimplemented. Keep Net Profit null/Pending.
7. **Founder configuration:** confirm supplied salary-derived labour rates are configured only for divisions to which the named staff belong. Unsupported work-based rates remain unset.
8. **Final source-PDF matrix:** complete requirement-by-requirement mapping from PDF sections/appendices to implementation, UI, permission/integrity tests and exact-head CI. The current audit is not a signed acceptance matrix.

### Priority and release decision

- **P0:** Accrual P&L business rules and implementation; final source-PDF traceability; exact-head CI after all fixes.
- **P1:** Staff permission matrix; costing formula mapping; QC and export correctness acceptance.
- **P2:** Non-blocking report/export empty-input and usability edge cases, provided no source requirement makes them mandatory.

No unsupported rates, tax assumptions, stock valuation methods, expense mappings or overhead percentages may be introduced. Existing green CI proves only tested paths; it does not constitute Phase 2 completion. PR #2 remains Draft/Open/Unmerged and must not be merged without explicit approval.

## Export filter validation update — 2026-12-25

- Commit `d86ac79dc7ac38a570cb59a80115ab0e414d4a9e` validates optional `date_from` and `date_to` filters as strict ISO `YYYY-MM-DD` values before ORM filtering and rejects reversed ranges with HTTP 400. This prevents malformed date input from surfacing as an unhandled database/date parsing error.
- Commit `e8c78fc121cc63f6042671e6f60dd404467b92b4` adds tests for invalid calendar dates, non-zero-padded dates and reversed date ranges.
- These changes are **pending exact-head CI**. The earlier material-rate CSV/XLSX source-value and empty-header acceptance test is also pending the relevant exact-head CI. Do not mark export correctness closed until all applicable tests pass.
- Source-PDF cross-check: sections 11–14, 21–24 and 27–42 establish purchase-to-stock traceability, operational stock movement, QC checklist/evidence and delivery prerequisites, role/department security, export requirements, historical-rate costing and Appendix A–D formula/configuration constraints. The open matrix below must map each of these requirements to exact implementation and acceptance evidence; existing green CI is not a substitute for that matrix.

## Exact-head CI evidence — 2026-12-25 (Workflow #1202)

**Tested commit:** `e8c78fc121cc63f6042671e6f60dd404467b92b4`  
**GitHub Actions run:** [#1202 / 51725008824](https://github.com/safumk99-byte/sadaco/actions/runs/51725008824) — all four jobs passed:
- React production build and frontend browser tests — PASS.
- Django system checks, migration consistency and SQLite tests — PASS.
- PostgreSQL migrations and full test suite — PASS.
- Non-mocked authenticated PostgreSQL API Playwright — **16 passed**.

This exact-head run includes the CSV/XLSX material-rate source-value assertions, empty filtered CSV header assertion, and strict malformed/reversed export date-filter validation. Export correctness is only partially closed: equivalent source-value/totals reconciliation for purchases, stock, job costing and profitability still needs explicit acceptance evidence.

## QC permission acceptance extension — 2026-12-25

- Commit `d3ade196409b72c35ba2e3038c871dbd6f7a8952` extends the authenticated QC/delivery live Playwright flow: a division member without `production.qc.inspect` may list the job's QC history as an empty scoped result, but a POST attempting to create an inspection is rejected; the test re-reads history and verifies no inspection was created.
- This is a targeted missing QC write-denial case, not the complete staff role × action × division × department matrix. Exact-head CI is pending for this commit.

## Appendix A/C formula traceability — source-code review, 2026-12-25

| Source formula / rule | Current implementation path | Audit classification |
|---|---|---|
| Sheet area = width × height | `InventoryMaterial.sheet_width_mm/ sheet_height_mm`; `InventoryMaterialSerializer.get_sheet_area_sq_ft` converts mm² to sq ft using 92,903.04 mm²/sq ft. | Implemented; missing dimensions return null rather than an invented area. |
| Purchase rate per sq ft = full-sheet purchase rate ÷ sheet area | `InventoryMaterialSerializer.get_purchase_rate_per_sq_ft`; effective purchase rate is selected by date in `inventory_views.py`. | Implemented; purchase and retail rates remain separate. |
| Estimated material cost = estimated consumed area × rate/sq ft | Planned job material dimensions/rate are stored in `JobCostEstimate`; actual cost uses issue-time `StockMovement.unit_rate` snapshots and actual consumption fields. | Physical estimate inputs and actual source-cost path exist; exact automatic estimate calculation/application still requires test-backed proof. |
| Laser cutting / engraving = recorded minutes × effective rate | `machine_services.record_machine_operation` selects the effective division rate and records immutable rate/unit/cost snapshots. | Implemented; exact supplied-rate tests exist. |
| CNC = processed area × configured material/thickness rate | Same machine service selects exact material/thickness rate and snapshots the operation. | Implemented; exact supplied-rate tests exist. |
| Monthly productive hours = 26 × 8.25 = 214.5; salary hourly allocation = salary ÷ hours | `JobLabourRateView` seeds source-specified salaries, uses configurable productive-hours basis and division membership, and stores effective-dated rates; `WorkTimeEntry` snapshots labour cost. | Implemented; tests cover supplied values, idempotency, custom hours and division-scope skip. Commit `3ae239ef26a927ce520fc344db9b8ed7ab37ec97` additionally asserts Shibili/Sakeer work-based rates remain unset; exact-head CI pending. |
| Total production cost = material + machine + labour + consumables + wastage + packing + delivery/install + overhead | `calculate_job_cost` sums source-ledger material, wastage, machine and labour plus immutable `JobCostAdjustment` categories (consumables, finishing, overhead, packing, delivery, installation, other). Wastage is deducted from the material subtotal and added as its own category, preventing duplicate issue-cost addition. | Calculation path exists. Category-level actual/estimate tests exist; still verify closure edge cases and whether each Appendix C category is sourced/configured correctly. No unsupplied allocation rate is assumed. |
| Profit = selling price − total cost; margin = profit ÷ selling price; markup = profit ÷ total cost | `JobLabourRateView` pricing calculator computes profit, margin and markup separately; `FinanceReportsView` reports gross profit only with complete order/job cost coverage. | Calculator formula implemented and tested. Management gross-profit report has readiness gates. |
| Net profit / P&L | `FinanceReportsView` intentionally returns `net_profit: null` and `profit_recognition_status: partially_configured`. | **Open blocker:** no controlled expense classification, stock/invoice accrual recognition, approved overhead pool/allocation, or fully verified tax/revenue basis. Do not enable Net Profit until these policies are configured and tested. |

The table is implementation traceability, not a completion declaration. It records source paths and distinguishes implemented formulas from policy-dependent calculations. Final PDF acceptance must still verify every Part A Phase 2 screen/workflow and every applicable Part B section against UI/API permissions and exact-head tests.

## Permission and supplied-rate acceptance extensions — 2026-12-25

- Commit `a76caab95196a4e46afe9028036ca18c2920606d` adds a reusable backend permission-scope matrix over six Phase 2 permission domains: inventory stock posting, purchasing requests, machine operations, QC inspections, delivery management and finance reporting.
- The matrix verifies department grants are confined to the exact department and division, division grants cover both departments in that division but not a different division, and expired/inactive assignments fail closed.
- This is a permission-resolution matrix. It does not yet replace endpoint-level checks for every role/action or prove department filtering on every read queryset. Exact-head CI is pending.
- Commit `3ae239ef26a927ce520fc344db9b8ed7ab37ec97` extends the supplied labour-rate seed test to assert that Shibili and Sakeer NTR remain without salary-derived rates even when they are assigned to the tested division; their work-based rates are not supplied by the source PDF. Exact-head CI is pending.

## Newly confirmed department-read scope gap — 2026-12-25

A deeper queryset review found that `permission_scope_division_ids` intentionally converts department-level role assignments into their parent division IDs. Several operational read querysets then filter only by division. In particular, Job Cards, Production Stages, QC Inspections and Delivery Jobs currently need explicit department-level queryset scoping when a staff role is assigned to a department rather than to the whole division. The permission evaluator itself checks exact department IDs when a caller supplies them, but division-only queryset filtering can expose sibling-department records to a department-scoped user.

**Status: confirmed P1 permission-isolation gap; not yet fixed.** The newly added permission-scope unit matrix proves the evaluator's exact-department checks, but does not prove endpoint queryset isolation. The next implementation must preserve:
- division-level grants: access all departments in that division;
- department-level grants: access only the assigned department's records;
- global Founder/Super Admin: documented cross-division access;
- employees assigned to a production stage: access only their assigned work where permitted.

Do not close the staff permission matrix until endpoint-level read and write checks are covered for these scope variants.


## Department-isolation remediation — 2026-12-26 (implementation in progress)

The P1 gap above is now being remediated on `phase-2/factory-finance`:

- Added `permission_scope_dimensions` to preserve division-wide grants separately from department grants.
- Updated Job Card, Production Stage, Work Time, Staff Task, QC Inspection, Delivery Job and Machine Operation read scopes so department grants do not become parent-division access.
- Added exact `department_id` checks to job-card creation, production stage assignment/progress, material management, work timers, job-linked tasks, QC inspection recording, delivery creation/transitions, machine operation recording, job-linked stock posting/reversal and offcut operations.
- Added model validation checks for QC and Delivery using the job card's department.
- Added authenticated API regression tests for Job Card/Stage, QC history and Delivery history isolation; added a service-level machine-operation denial test for a sibling department.
- Workflow #1220 and #1223 failed on early versions of the new list tests because the assertions assumed paginated response objects; the API returns a plain DRF list. Pagination-safe assertions have been committed.

**Validation state:** exact-head CI for the current branch head is pending. The department-isolation fix is not considered accepted until Django, PostgreSQL and authenticated live API E2E jobs pass on the same exact head. Further audit is still required for every permission-bearing endpoint and role combination.


## Authenticated department gross-profit acceptance extension — 2026-12-26

- Commit `4d440853c95d6eb2da0742049fcb066e04bd5c43` extends `frontend/e2e-live/authenticated-production-costing.spec.js` after the live material issue/consumption, wastage/offcut reconciliation, machine operations, labour snapshot and immutable job-cost closure.
- The authenticated Founder workflow now creates a complete department revenue allocation for the same Sales Order, reads `/api/finance/reports/`, and asserts the department allocation is complete, job-cost coverage is complete, gross profit is non-null, and `gross_profit = allocated_revenue - job_cost_total` within decimal tolerance.
- It explicitly retains `net_profit: null`; this test does not authorize or imply accrual P&L readiness.
- This is acceptance coverage only. Exact-head CI and report/export source-value reconciliation remain pending; do not mark Phase 2 complete until all jobs and the remaining source-PDF acceptance matrix pass.


- Commit `77e8eb938660ec164723fc158456416e06e1c5ce` assigns the separate QC/delivery live fixture to the Creatives department. The completed-cost gross-profit E2E fixture remains in CNC, avoiding an unrelated unclosed QC job from making CNC department job-cost coverage incomplete. This is test-fixture isolation only; it does not change production permissions or business rules. Exact-head CI is pending.

- Commit `1ecdd5fe894affb3ac363949d6de992d0ae56eb2` extends the same authenticated acceptance test to export the profitability dataset as CSV and compare the exported department gross-profit and job-cost cells against the exact finance-report values. This closes the identified API-report-versus-CSV value assertion for department profitability, subject to exact-head CI.

- Live E2E isolation correction (commits `63e556c` and `ea8ebb1`): the gross-profit workflow now uses its own seeded Sales Order `LIVE-E2E-COSTING-GP`. The existing `LIVE-E2E-DEPT-ALLOC` remains dedicated to the revenue-allocation revision test, which requires a clean pending-allocation starting state. This prevents order-dependent shared-database state from leaking between acceptance tests.


## Operational export source-value acceptance — 2026-12-26

- Purchase and stock CSV export tests now compare exported fields against persisted PurchaseOrderLine and StockMovement source records, including quantity, unit rate, line total, movement direction/type and reference (commits `b82b2f4`, `1d3de76`, `e277018`).
- Job-costing export acceptance now compares the closed job's adjustment and actual-cost values against the source cost record in both CSV and XLSX (commit `c64504b`).
- Purchase and stock XLSX acceptance now parses workbook headers and asserts the same source values, rather than checking only the XLSX signature (commit `87ce12a`).
- Verified CI: workflow #1254 (`e277018`) and workflow #1255 (`c64504b`) passed all four jobs: Django/SQLite, frontend build/browser tests, PostgreSQL and authenticated live API E2E.
- Important validation boundary: workflow #1255 predates the XLSX purchase/stock assertions in `87ce12a`; the current branch head must receive its own exact-SHA CI run before those newest assertions are considered verified.
- Remaining export gap: compare purchases/stock/job-costing export aggregates and row sets with their corresponding operational report totals/source ledgers, including date-filtered and empty-result cases. This section is evidence tracking, not a Phase 2 completion declaration.


## Purchase-to-production authenticated workflow extension — 2026-12-26

- Workflow #1259 (`084064b1`) passed all four jobs: Django/SQLite, React build/browser tests, PostgreSQL and authenticated live API E2E. This validates the Purchase/Stock export source-ledger reconciliation tests added in `tests_export_reconciliation.py`.
- Commit `5610d792966b653ea51eaf41429fa17ddfacc24a` extends `frontend/e2e-live/authenticated-production-costing.spec.js` so one authenticated acceptance scenario creates a Purchase Request, submits it as Manager, approves/converts it as Founder, creates the supplier invoice and Goods Receipt Note, posts the receipt to stock, and then issues that exact received material to the job for consumption/wastage/offcut reconciliation and job-cost closure.
- This removes the previous test gap where production costing seeded opening stock independently of the authenticated purchasing workflow. The fixture asserts the posted purchase receipt's quantity and unit-rate snapshot before the job issue is created.
- Exact-head validation is pending in Workflow #1260 (run `51938996532`). Do not treat the new chained workflow as accepted until all four jobs, especially PostgreSQL and authenticated live API E2E, pass on this exact commit.
- This is not yet the complete Purchasing → Inventory → Production → QC → Delivery chain in a single order scenario: QC/Delivery lifecycle is currently validated by a separate authenticated fixture. A combined cross-stage lifecycle and final PDF acceptance matrix remain open. Accrual P&L/net profit remains policy-blocked and must stay null/pending.


## Exact-head CI evidence — 2026-12-26 (Workflow #1263)

**Tested commit:** `a9b1f9ae322d09b0cfd68c44b923c8668ccfdb02`  
**GitHub Actions run:** [#1263 / 51941169228](https://github.com/safumk99-byte/sadaco/actions/runs/51941169228) — all four jobs passed:
- Django system checks, migration consistency, SQLite migrations and tests — PASS.
- PostgreSQL migrations and full test suite — PASS.
- React production build and frontend browser tests — PASS.
- Non-mocked authenticated PostgreSQL API Playwright — PASS; fixture seeding completed successfully.

The live job's seed failure on the preceding head was a missing assignment of the costing Supplier returned by `get_or_create`; commit `a9b1f9ae` assigns that object before the seed summary references its primary key. Workflow #1263 confirms this fixture correction and the current chained Purchase Request → approval → PO → Supplier Invoice/GRN → stock receipt → job material issue/costing test suite execute successfully on the exact PR head.

This closes the fixture/CI validation gap for the chained purchasing-to-production test. It does **not** close the complete single-order Purchasing → Inventory → Production → QC → Delivery acceptance chain: QC/Delivery still runs as a separate authenticated fixture. Export aggregate/report-total reconciliation, the full endpoint-level staff permission matrix, and final PDF-wide acceptance remain open. Accrual net profit remains deliberately null/pending until all accounting recognition/configuration rules are implemented and tested.

PR #2 remains Draft/Open/Unmerged. Workflow #1263 is evidence for this exact commit only; any subsequent code change requires a new exact-head CI run before its acceptance can be considered verified.


## Exact-head integrated business workflow — 2026-12-29 (Workflow #1269)

**Verified PR #2 head:** `36cc0de3fd711c56c911e23d7f042ca499f53493`  
**GitHub Actions run:** [#1269 / 52489451650](https://github.com/safumk99-byte/sadaco/actions/runs/52489451650) — all four required jobs completed successfully.

- Django system checks, migration consistency, SQLite migrations and tests — PASS.
- PostgreSQL checks, migrations and full test suite — PASS.
- React production build and frontend Playwright browser tests — PASS.
- Non-mocked authenticated PostgreSQL live API Playwright suite — PASS.
- The integrated authenticated production-costing scenario now chains approved design, purchasing request/approval/PO/invoice/GRN, stock receipt and job issue, consumption/wastage/offcut reconciliation, costing and closure, QC fail/rework/reinspection, packing, delivery and installation completion in one business workflow.
- The integrated delivery transitions submit the uploaded evidence file for both Delivered and Installation Completed. The Founder fixture is assigned to the costing division so the QC rework assignee passes the job-card division guard.

This closes the previously separate-fixture gap for the combined Purchasing → Inventory → Production/Job Costing → QC → Delivery lifecycle on this exact head. It does not close the separate authorization-matrix, export aggregate/report reconciliation, final PDF-wide acceptance, or accounting configuration gaps. Net Profit remains null/Pending by design. PR #2 remains Draft/Open/Unmerged; this CI result is not a merge or Phase 2 sign-off.


## Traceability evidence documentation validation — 2026-12-29 (Workflow #1270)

**Verified PR #2 head:** `cefa3215e7f174d7a8bff55deb1e354041c4bed1`  
**GitHub Actions run:** [#1270 / 52491346843](https://github.com/safumk99-byte/sadaco/actions/runs/52491346843) — all four jobs completed successfully.

- Django checks, migration consistency, SQLite migrations and tests — PASS.
- PostgreSQL checks, migrations and tests — PASS.
- React production build and frontend browser tests — PASS.
- Non-mocked authenticated PostgreSQL live API Playwright suite — PASS.

This run validates the traceability-documentation-only commit and retains the exact-head CI evidence for the combined authenticated Purchasing → Inventory → Production/Job Costing → QC → Delivery workflow from #1269. It does not itself add new business logic or close the remaining authorization matrix, export aggregate/report reconciliation, final PDF-wide acceptance, or accounting configuration gaps. PR #2 remains Draft/Open/Unmerged.


## Job-costing export period alignment — 2026-12-29 (Workflow #1273)

- Corrected the job-costing export date filter to use the related Sales Order `order_date`, matching the period basis used by `FinanceReportsView`. The prior export filtered by JobCard `created_at`, which could omit a job created outside the selected period even when its Sales Order belonged inside the Finance report period.
- Added a regression test that creates a job card for an order dated inside the selected period and verifies that both the Finance report coverage and job-costing CSV export include it.
- Workflow #1272 validated the date-filter code commit `c8918cac8452189231475c6f63cb1cb21b762ccd`; all four jobs passed.
- Workflow #1273 validated the regression-test commit `063b75c3b80f08f7a12fd8fcc90947ab8fc8d6af`; Django/SQLite, PostgreSQL, React build/browser tests and authenticated live API E2E all passed.

This fixes period-selection consistency, but it does **not** establish full numeric reconciliation between job-costing export totals and Finance report aggregates. That remains open, including incomplete-cost and multiple-job-per-order semantics. The endpoint/action × role × division × department permission matrix and final PDF-wide acceptance matrix also remain open. PR #2 remains Draft/Open/Unmerged.


## Finance division-scope regression and exact-head CI — 2026-12-31

**Verified PR #2 head:** `4459c5d87c35321749546a47e151b5000410caea`  
**GitHub Actions run:** [#1292 / 52966562960](https://github.com/safumk99-byte/sadaco/actions/runs/52966562960) — all four required jobs completed successfully.

- Django system checks, migration consistency, SQLite migrations and full SQLite tests — PASS.
- React production build and frontend Playwright browser tests — PASS.
- PostgreSQL checks, migrations and full PostgreSQL tests — PASS.
- Non-mocked authenticated PostgreSQL live API Playwright suite — PASS.
- The finance scope audit introduced `permission_scope_division_wide_ids` so department-scoped finance grants cannot be promoted to division-wide cashbook, expense, statement, report, reconciliation or job-labour-rate visibility. Regression tests cover department-only denial and division-wide grant retention.
- A follow-up live E2E failure exposed two remaining calls to the removed broad-scope helper in `JobLabourRateView`; both were corrected to use the division-wide helper before this exact-head run.

This closes the specific finance department-to-division scope escalation regression on this exact head. It does **not** close the full endpoint/action × role × division × department permission matrix. Remaining Phase 2 acceptance work includes endpoint-level denial/no-mutation tests across operational modules, export-to-source/report aggregate reconciliation, saved costing-template application into job estimates, Appendix formula mapping/edge cases, and final PDF-wide acceptance. Net profit remains pending until accounting classification, overhead allocation and tax/revenue basis are confirmed. PR #2 remains Draft/Open/Unmerged; this CI result is not a Phase 2 sign-off.

## Finance export authorization boundary — 2027-01-01

- Updated OperationalExportView so the job-costing and profitability datasets use permission_scope_division_wide_ids, matching the finance report, statement, reconciliation and job-labour-rate boundary.
- Department-only finance grants are no longer promoted to division-wide export scope. Other operational exports retain their module-specific division scope.
- This is an implementation change only; no test or CI run has been started per the current implementation-first work plan. Exact-head permission regression and export source reconciliation remain part of the single final verification batch.
- PR #2 remains Draft/Open/Unmerged.

## Appendix A/C job-cost formula and provenance map — 2027-01-01

This map records the implemented calculation path in `backend/core/job_costing_services.py` and the source records used. It is an implementation trace, not a claim that every configuration/rate is populated.

| Cost / comparison category | Calculation and source provenance | Snapshot / completeness behavior |
|---|---|---|
| Material issue / return | Each active job-linked stock movement contributes `quantity × unit_rate`; OUT movements add and IN movements subtract. Source: immutable `StockMovement` records (JOB_ISSUE, RETURN, OFFCUT_RETURN, OFFCUT_ISSUE and compensating REVERSAL), excluding reversals of WASTAGE rows. | Missing movement rate blocks complete actual cost. Reversals remain compensating ledger entries; no source row is overwritten. |
| Wastage | Active WASTAGE movement contributes `quantity × unit_rate`. Wastage is separated from the net material subtotal by subtracting wastage from the material subtotal, then added once as its own category in the known total. | Wastage requires a rate and source issue. Reversed wastage rows are excluded. Wastage quantity is separately visible in physical reconciliation. |
| Reusable offcut | OFFCUT_RETURN is an inward stock movement and reduces net material consumption; OFFCUT_ISSUE is an outward movement and adds material consumption. Reusable offcut quantity is reported separately from unusable wastage. | Linked issue quantity must reconcile to actual quantity + wastage + reusable offcut; otherwise closure/current actual remains incomplete. |
| Machine / CNC / laser | Sum of immutable `MachineOperation.total_cost`; category mapping uses operation type (laser_cutting, laser_engraving, cnc, fallback machine). Physical dimensions use recorded duration_minutes and CNC area_sq_ft. | Machine rate and cost are snapshotted on operation records; missing/invalid rate handling is enforced when operations are recorded. |
| Labour | Sum of completed `WorkTimeEntry.labour_cost_snapshot`; hours are duration_seconds ÷ 3600. | Missing snapshot blocks complete actual cost. Open timers block closure. Salary-derived job labour is attribution and must not be posted again as a salary expense. |
| Consumables, finishing, packing, delivery, installation, overhead, other | Sum of immutable `JobCostAdjustment.amount` grouped by cost_type. | Requires an explicit recorded amount; no rate or allocation percentage is inferred. Manual overhead adjustment is not an automatic overhead allocation policy. |
| Estimate | Sum of `JobCostEstimate.amount` for the latest revision only; category totals use the same active revision. | Template application creates a new revision from supplied verified per-line amounts; older revisions remain historical. |
| Actual total | `net material + wastage + machine + labour + additional adjustments`. Since wastage is subtracted from net material then added as its own category, issued-material cost is not double-counted. | Returned as an accepted actual only when closure is current, all material rates and labour snapshots exist, no timer is open, and every material issue is physically reconciled. |
| Variance | `actual total − latest estimate total`; positive means over estimate. Category variance is actual category less estimate category. | Available only when actual cost is complete and an estimate revision exists. |
| Profit / margin / markup | Pricing calculator uses selling price and the configured job cost to calculate profit, margin (profit ÷ selling price) and markup (profit ÷ total cost). | No missing rate or unconfigured cost may be silently treated as zero. |

### Explicit limits retained

- The code has no evidence of an approved automatic overhead pool or allocation basis. Manual job-level overhead entries remain supported; automatic overhead allocation remains unconfigured.
- Free-text operating expense categories do not provide controlled P&L classification.
- Supplier invoice / GRN / inventory recognition is not yet a complete accrual accounting policy.
- Tax-inclusive versus tax-exclusive revenue basis is not defined in the source requirements.
- Therefore Finance Reports must continue to return `net_profit: null` / pending. Do not label gross profit or cashbook balance as net profit.
- No unsupported material, machine, labour, retail, tax or overhead rate is introduced by this mapping.

**Acceptance still required:** verify each row against the source PDF's exact Appendix A/C formula wording, UI display and authenticated exact-head tests in the final consolidated test batch. This mapping alone is not Phase 2 sign-off.

## Finance report / export period contract — 2027-01-01

- FinanceReportsView now validates `date_from` and `date_to` as strict ISO `YYYY-MM-DD` values and rejects reversed ranges with field-level API validation errors.
- OperationalExportView already applies the same date contract before dataset extraction. Profitability export delegates to FinanceReportsView with the same request query parameters, so report and export share the same period validation and report aggregates.
- Job-costing export filters by SalesOrder `order_date`, matching the Finance report's in-period order set. Job-cost rows remain one row per JobCard; Finance report job-cost total is the sum of all complete JobCards for every in-period order, and remains unavailable if any in-period order has no JobCard or any related job cost is incomplete.
- Purchase export is line-level (one row per PurchaseOrderLine); stock export is movement-ledger-level (one row per StockMovement). Their totals must be reconciled at their source-ledger grain, not compared directly to order-level report totals without grouping.
- No test or CI was run for this implementation-only batch. Numeric source-ledger reconciliation and edge-case acceptance remain in the final consolidated verification batch.

## Delivery staff eligibility enforcement — 2027-01-01

- Delivery scheduling now accepts only an active StaffProfile whose linked user account is active and who has division access to the delivery job.
- The same active-staff and division-membership invariant is enforced by DeliveryJob model validation, protecting service/API writes and model-level validation paths.
- This prevents inactive or disabled staff from being newly assigned to scheduled delivery work. Existing historical assignment records are not rewritten.
- No test or CI was run in this implementation-only batch; inactive-staff and cross-division assignment regressions are reserved for the consolidated final verification.

## Inventory ledger audit payload cleanup — 2027-01-01

- Removed duplicate `purchase_order_line_id`, `supplier_invoice_id` and `goods_receipt_note_id` keys from the StockMovement audit snapshot builder. Each purchase provenance reference is now emitted exactly once in the JSON payload.
- Stock ledger balances remain derived from immutable StockMovement rows; stock corrections continue to use compensating reversals and approved stocktake adjustments. Offcut issue/return retains source issue and unit-rate snapshot provenance.
- No stock valuation method, reorder threshold, wastage percentage or missing rate was inferred or introduced. These remain governed by configured source values.
- No tests or CI were run during this implementation-only batch; consolidated final verification remains pending.

## Machine schedule department visibility boundary — 2027-01-01

- Machine asset registry is division-level configuration; list visibility now requires an explicit division-wide `production.machine.record` grant (or Founder/global access). Department-only grants no longer expose all registered machines in their parent division.
- Machine schedules remain job-linked operational records. Their read queryset now includes records from explicitly granted divisions or records whose JobCard belongs to an explicitly granted department, rather than promoting a department grant to all schedules in its division.
- Schedule creation and transitions continue to enforce machine/job division match, approved locked design revision, cutting file membership, active operator, schedule overlap, machine availability and downtime/waste completion rules.
- No test or CI was run in this implementation-only batch. Department-vs-sibling schedule read isolation remains part of final consolidated verification.

## Additional endpoint permission audit — 2027-01-01

- Machine maintenance list/create/transition and machine KPI endpoints now use division-wide scope for division-owned machine assets. A department-only machine grant no longer exposes maintenance history or KPI aggregates for sibling departments through the parent division.
- Supplier Invoice and Supplier Payment read querysets now use the explicit division-wide `purchasing.finance.view` scope. Department-only finance grants cannot expose all invoices/payments in the parent division.
- Supplier Payment queryset previously referenced `permission_scope_division_ids` without importing it, which could raise a runtime NameError on the list endpoint. The endpoint now uses the imported division-wide helper consistently with Supplier Invoice.
- These are targeted queryset authorization/runtime fixes; the complete endpoint/action × role × division × department matrix remains open for final consolidated acceptance. No tests or CI were run in this implementation-only batch.

## Final permission-surface source audit — 2027-01-01

- Re-audited endpoint/action surfaces for Purchasing, Inventory, QC, Delivery, Finance and Machine Maintenance.
- Purchasing service actions (request create/submit/approve/reject/convert, invoice create, GRN create/post, supplier payment) independently enforce their action-specific permission codes at service layer. Read querysets for supplier invoices and supplier payments are restricted to division-wide purchasing finance grants.
- Inventory stock posting/reversal and offcut create/consume paths validate both division and linked job department where applicable; physical stocktake create/approval uses division-level stock-post permission because the stocktake record is division/material owned.
- QC inspection and Delivery create/transition service paths validate the linked JobCard department as well as division. Their list querysets include explicit division grants and linked department grants.
- Machine maintenance and KPI endpoints consistently use `permission_scope_division_wide_ids`; stale helper references were removed and the latest file read-back confirms no `permission_scope_division_ids` reference remains.
- This source audit does not yet constitute the complete endpoint/action × role × division × department acceptance matrix. Tests and CI remain intentionally deferred to the final consolidated verification batch.
## Phase 2 implementation closure matrix — working baseline (2027-01-01)

This matrix consolidates the current implementation state. It is deliberately not a test-pass or Founder sign-off declaration.

| Requirements area | Current implementation surface | Implementation state | Remaining work / constraint |
|---|---|---|---|
| Inventory material master and rates | Inventory material/rate APIs, effective-dated rate snapshots | Implemented | Verify configured rates and historical snapshots in final acceptance; do not invent missing rates. |
| Stock ledger, job issue/return, reversal | Immutable StockMovement ledger and compensating reversals | Implemented | Final source-ledger reconciliation and concurrent posting acceptance. |
| Offcuts and wastage | Offcut create/consume, source issue and rate provenance, physical reconciliation | Implemented | Final lifecycle and quantity reconciliation acceptance. |
| Stocktake / physical verification | Stocktake record and approval, adjustment movements | Implemented | Final role denial and before/after ledger reconciliation. |
| Purchasing request / approval / PO | Request, submit, approve/reject, convert-to-order service actions | Implemented | Final role/limit and negative-path acceptance. |
| Supplier invoice / GRN / stock receipt / payment | Invoice, GRN draft/post, stock provenance, payment balance locking | Implemented | Final cross-ledger totals and concurrency acceptance. |
| CNC / Laser operations and rate snapshots | Machine registry, effective-dated rates, operation snapshots | Implemented | Final acceptance for duration/area, invalid rate, operator and design-file constraints. |
| Machine scheduling / maintenance | Schedule lifecycle, approved design/cutting-file linkage, downtime, waste, maintenance | Implemented | Final department isolation and maintenance transition acceptance. |
| QC checklist / evidence / rework | Immutable inspections, checklist result, evidence, defect/rework, reinspection | Implemented | Final checklist-category UI/API and evidence authorization matrix. |
| Delivery / installation | QC and packing gate, payment/credit gate, status transitions, staff assignment | Implemented | Final inactive-assignee, payment denial, evidence and division/department matrix. |
| Job costing / estimate / actual | Estimate revisions, template application, source ledger aggregation, rate snapshots | Implemented | Final Appendix A/C formula and export-to-source numeric reconciliation. |
| Finance reports / gross profitability | Revenue allocations, complete job-cost coverage, gross profit | Implemented with coverage gates | Net Profit remains unavailable pending approved accounting policy. |
| Net Profit / accrual P&L | Explicit blocker reporting in API and Finance UI | Not configured — intentionally blocked | Requires Founder-approved expense taxonomy, accrual recognition, overhead pool/driver, salary non-duplication and tax basis. No safe implementation can infer these policy decisions. |
| Export CSV/XLSX | Purchase, stock, job costing, profitability export and permission/date scoping | Implemented | Final source row/totals reconciliation, filtered/empty dataset acceptance. |
| Role and department isolation | Permission evaluator, exact department scopes, finance-wide helper, endpoint queryset fixes | Implemented with acceptance gaps | Final endpoint/action × role × division × department matrix; code review alone is not acceptance. |

### Remaining implementation actions before consolidated testing

1. Review the final PDF against each row above and correct any false Implemented classification where a required UI/API workflow is absent.
2. Add missing endpoint/action authorization or business-rule implementation only where a concrete source gap is confirmed.
3. Keep accounting policy-dependent Net Profit functionality blocked and visible; do not fabricate policy or rates.
4. Once implementation-only actions are exhausted, run one consolidated exact-head verification batch and close findings from that batch. No intermediate CI/test runs are part of this plan.
## Final PDF cross-check — Phase 2 scope and Part B constraints (2027-01-01)

Source checked: `SADACO_ERP_Final_Requirements_v2.pdf`, version 1.0, final source-of-truth; Part A §§10–14, 21–24 and Part B §§27–42, Appendices A–D.

### Part A — Phase 2 acceptance mapping

| PDF requirement | Implementation evidence area | Current classification | Outstanding acceptance / boundary |
|---|---|---|---|
| §10 Inventory master, opening/purchase/issue/return/offcut/waste/closing, low stock, valuation and physical verification | Inventory material/rate APIs, StockMovement, offcut and stocktake workflows | Implemented in code; acceptance open | Confirm all movement types, valuation source and physical count adjustment against source ledger; supplier/reorder values remain user-configured. |
| §11 Supplier → request → approval → PO → invoice → GRN → stock → payment | Purchasing request/order/invoice/GRN/payment services and stock provenance | Implemented in code; acceptance open | Reconcile PO line, invoice, accepted GRN quantity, stock receipt and payment balances across multi-line/partial receipts and concurrent payments. |
| §13 QC checklist and evidence; failed inspection returns to production; delivery blocked until pass | QC inspection/checklist/evidence/rework/reinspection and delivery gate | Implemented in code; acceptance open | Demonstrate every checklist item and evidence path, failed/rework/reinspection, latest-pass gate, and division/department denial. |
| §14 Delivery statuses, address/contact/staff/schedule/photos/customer confirmation; installation | Delivery job lifecycle, assignment and evidence APIs | Implemented in code; acceptance open | Confirm each listed status, customer confirmation and evidence lifecycle in authenticated UI/API acceptance. |
| §12 Accounts: income/expenses, customer/supplier accounts, cash/bank/UPI, reports and job cost comparison | Finance records, cashbook, statements, gross profitability and job costing | Partially implemented | Cash movement and gross profitability exist. Full accrual P&L depends on controlled expense classification and inventory/purchase recognition; Net Profit stays pending. |
| §§21–22 security, audit, final payment/approved credit, reversals | Permission evaluator, endpoint scope fixes, audit ledgers, delivery payment/credit gate | Implemented with acceptance gaps | Final endpoint/action × role × division × department matrix, reversal integrity and delivery denial cases. |
| §23 daily/weekly/monthly/annual reports and stock valuation | Finance, inventory and operational reports/exports | Partially implemented | Map each required report metric and period to source records; do not equate cashbook movement with profit. |
| §24 Phase 2 scope | Inventory, purchasing, CNC, QC, accounts, delivery/installation | Scope implemented; phase sign-off pending | Requires final exact-head tests and Founder review; Phase 3 items are not counted as Phase 2 deliverables. |

### Part B — supplied values and formula constraints

| PDF sections | Required rule | Implementation constraint / acceptance |
|---|---|---|
| §§28–32, Appendix B | Supplied material purchase rates and sheet areas; missing retail rates blank; purchase and retail separate | Never replace missing retail or purchase rates with zero/default; verify effective-dated rate snapshots and sq-ft conversions. |
| §§33–34, Appendix B | Laser cutting ₹20/min, engraving ₹25/min; CNC Multy Wood 5/6 mm ₹50/sq ft and 8 mm ₹60/sq ft | Verify multiple operations and exact supplied rate; other CNC materials/thicknesses stay configurable. |
| §§35–36, Appendix B | Monthly salaries ₹25,000/₹15,000/₹11,000/₹10,000; 214.5 productive hours/month; Shibili/Sakeer work rates not supplied | Seed only supplied salaries/rates; no Shibili/Sakeer work-based rate; job labour attribution must not post salary twice. |
| §37 | Actual nesting, reusable offcuts and unusable wastage; no fixed universal wastage percentage | Reconcile issue = consumed + reusable offcut + unusable waste using source quantities and preserve cost provenance. |
| §§38–40, Appendix A | Full job cost, estimate vs actual, profit, margin, markup, multiple pricing modes and templates | Confirm all categories, formula denominator, incomplete cost behavior, historical rates, and saved-template application; no inferred rates. |
| §41 | Purchase, stock, rate history and PDF/Excel exports | Reconcile row sets and amounts to source ledgers for filtered and empty datasets, including multi-line/partial receipt cases. |
| §42, Appendix C/D | Screens, role permissions and open configuration | Founder-only configuration and all role/department boundaries require endpoint-level acceptance; unsupplied items remain configurable, not fabricated. |

### Source-PDF decisions preserved

- Document control explicitly prohibits inventing unspecified rates, taxes, thresholds and overhead allocation.
- The source specifies overhead allocation as Founder-configurable but does not supply a percentage or allocation driver. No automatic overhead amount may be inferred.
- The source supplies salary-based labour allocation and explicitly prohibits double-counting salary in P&L.
- The source requires retail rates for Indian/Mirror and several acrylic variants to remain blank until supplied; work-based rates for Shibili and Sakeer are not supplied.
- This cross-check does not certify all listed UI workflows or acceptance tests. It narrows final work to evidence-backed gaps; Phase 2 is not signed off by this document update.

### Next implementation boundary

Do not add an automatic P&L/overhead calculation or fabricate a missing rate. The next code changes must be driven by a concrete missing endpoint/UI/business rule discovered in the remaining source review. The final consolidated test batch remains deferred as requested.