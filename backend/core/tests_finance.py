from datetime import datetime
from unittest.mock import patch
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import DatabaseError, connection, transaction
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from .finance_models import ExpenseRecord, FinanceAccount
from .finance_services import record_expense
from .inventory_models import InventoryMaterial, StockMovement
from .inventory_services import stock_balance
from .purchasing_models import Supplier, GoodsReceiptNote
from .purchasing_services import create_goods_receipt, post_goods_receipt
from .purchasing_services import (
    create_purchase_request, submit_purchase_request, decide_purchase_request,
    convert_purchase_request_to_order, create_supplier_invoice, record_supplier_payment,
)
from .models import AuditEvent, Customer, Department, DepartmentRevenueAllocation, DesignRecord, DesignRevision, Division, JobCard, Permission, Role, RolePermission, SalesOrder, StaffDivision, StaffProfile, StaffRole
from .services import record_design_approval


class FinanceCashbookTests(TestCase):
    def setUp(self):
        self.division=Division.objects.create(code="finance-a",name="Finance Division",manager_purchase_limit=Decimal("500.00"))
        self.other_division=Division.objects.create(code="finance-b",name="Other Division")
        user=get_user_model().objects.create_user(username="finance-user",password="test-password-123")
        self.staff=StaffProfile.objects.create(user=user,display_name="Finance User")
        StaffDivision.objects.create(staff=self.staff,division=self.division)
        role=Role.objects.create(code="manager",name="Finance User")
        StaffRole.objects.create(staff=self.staff,role=role,division=self.division)
        for code in ("finance.expense.record","finance.cashbook.view", "purchasing.request.create",
            "purchasing.request.submit", "purchasing.request.approve", "purchasing.order.create",
            "purchasing.invoice.create", "purchasing.payment.record",
            "purchasing.receipt.create", "purchasing.receipt.post", "inventory.stock.post", "design.manage"):
            permission,_=Permission.objects.get_or_create(code=code,defaults={"description":code})
            RolePermission.objects.get_or_create(role=role,permission=permission)
        self.client=APIClient()
        self.client.force_authenticate(user=user)

    def make_expense(self,**overrides):
        values={
            "division":self.division,"expense_date":"2026-12-06","category":"Utilities",
            "description":"Workshop electricity bill","amount":Decimal("1250.00"),
            "payment_method":ExpenseRecord.PaymentMethod.BANK,"created_by":self.staff,
        }
        values.update(overrides)
        return ExpenseRecord.objects.create(**values)

    def test_expense_record_is_division_scoped_and_immutable(self):
        expense=self.make_expense()
        self.assertEqual(expense.amount,Decimal("1250.00"))
        with self.assertRaises(ValidationError):
            ExpenseRecord.objects.filter(pk=expense.pk).update(description="changed")
        with self.assertRaises(ValidationError):
            expense.save()
        with self.assertRaises(ValidationError):
            expense.delete()
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute("UPDATE core_expenserecord SET description = %s",["rewritten"])

    def test_expense_service_rejects_non_finite_amounts(self):
        for invalid in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(amount=invalid):
                with self.assertRaises(ValidationError):
                    record_expense(
                        division_id=self.division.pk,
                        category="Utilities",
                        description="Invalid expense",
                        amount=invalid,
                        payment_method=ExpenseRecord.PaymentMethod.CASH,
                        actor=self.staff,
                    )
        self.assertEqual(ExpenseRecord.objects.filter(division=self.division).count(), 0)

    def test_expense_api_records_audit_event_and_rejects_cross_division(self):
        response=self.client.post("/api/finance/expenses/",{
            "division":str(self.division.pk),"expense_date":"2026-12-06","category":"Transport",
            "description":"Delivery fuel","amount":"450.00","payment_method":"cash",
        },format="json")
        self.assertEqual(response.status_code,201,response.data)
        self.assertTrue(AuditEvent.objects.filter(entity_type="ExpenseRecord",entity_id=response.data["id"],action__in=["expense_recorded","expense_recorded_pending_approval"]).exists())
        denied=self.client.post("/api/finance/expenses/",{
            "division":str(self.other_division.pk),"expense_date":"2026-12-06","category":"Transport",
            "description":"Out of scope","amount":"100.00","payment_method":"cash",
        },format="json")
        self.assertEqual(denied.status_code,400,denied.data)

    def test_cashbook_summary_includes_expenses_and_scope(self):
        self.make_expense()
        self.make_expense(category="Transport",description="Local delivery",amount=Decimal("250.00"),
            payment_method=ExpenseRecord.PaymentMethod.CASH)
        response=self.client.get("/api/finance/cashbook/")
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(response.data["accounting_basis"],"cash")
        self.assertEqual(response.data["report_type"],"cashbook")
        self.assertEqual(Decimal(response.data["expenses_total"]),Decimal("1500.00"))
        self.assertEqual(response.data["expense_count"],2)
        self.assertEqual(len(response.data["entries"]),2)
        self.assertEqual(Decimal(response.data["receipts_total"]),Decimal("0.00"))

    def test_cashbook_date_filter(self):
        self.make_expense(expense_date="2026-12-05")
        self.make_expense(expense_date="2026-12-06",amount=Decimal("300.00"))
        response=self.client.get("/api/finance/cashbook/?date_from=2026-12-06&date_to=2026-12-06")
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(Decimal(response.data["expenses_total"]),Decimal("300.00"))
        self.assertEqual(response.data["expense_count"],1)


    def test_finance_report_exposes_receivables_payables_and_profit_readiness(self):
        response=self.client.get("/api/finance/reports/")
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(response.data["accounting_basis"],"accrual")
        self.assertEqual(response.data["report_type"],"management_profitability")
        self.assertEqual(response.data["profit_recognition_status"],"partially_configured")
        self.assertEqual(Decimal(response.data["sales_total"]),Decimal("0"))
        self.assertEqual(Decimal(response.data["customer_receivables"]),Decimal("0"))
        self.assertEqual(Decimal(response.data["supplier_payables"]),Decimal("0"))
        self.assertIsNone(response.data["gross_profit"])
        self.assertIsNone(response.data["net_profit"])
        self.assertEqual(response.data["profit_status"],"pending_job_costing_integration")
        self.assertEqual(len(response.data["division_summary"]),1)
        division = response.data["division_summary"][0]
        self.assertIsNone(division["job_cost_total"])
        self.assertIsNone(division["gross_profit"])
        self.assertIsNone(division["net_profit"])
        self.assertEqual(division["job_cost_coverage"], {
            "orders": 0,
            "orders_with_job_cards": 0,
            "job_cards": 0,
            "jobs_with_complete_costs": 0,
        })


    def test_manager_expense_above_configured_limit_requires_founder_approval(self):
        self.division.manager_expense_limit=Decimal("500.00")
        self.division.save(update_fields=["manager_expense_limit"])
        response=self.client.post("/api/finance/expenses/",{
            "division":str(self.division.pk),"expense_date":"2026-12-06","category":"Equipment",
            "description":"Unapproved equipment purchase","amount":"750.00","payment_method":"bank",
        },format="json")
        self.assertEqual(response.status_code,201,response.data)
        self.assertTrue(response.data["approval_required"])
        self.assertEqual(response.data["approval_status"],"pending")
        book=self.client.get("/api/finance/cashbook/")
        self.assertEqual(book.status_code,200,book.data)
        self.assertEqual(Decimal(book.data["expenses_total"]),Decimal("0.00"))

    def test_manager_expense_within_configured_limit_is_recorded_without_approval(self):
        self.division.manager_expense_limit=Decimal("500.00")
        self.division.save(update_fields=["manager_expense_limit"])
        response=self.client.post("/api/finance/expenses/",{
            "division":str(self.division.pk),"expense_date":"2026-12-06","category":"Travel",
            "description":"Local transport","amount":"250.00","payment_method":"cash",
        },format="json")
        self.assertEqual(response.status_code,201,response.data)
        self.assertFalse(response.data["approval_required"])
        self.assertEqual(response.data["approval_status"],"approved")


    def test_supplier_payment_flows_into_cashbook_and_configured_account_balance(self):
        supplier = Supplier.objects.create(
            division=self.division, supplier_code="SUP-FIN-001", name="Finance Integration Supplier",
        )
        material = InventoryMaterial.objects.create(
            division=self.division, material_code="FIN-ACR-001", name="Acrylic Sheet",
            category="Acrylic", unit="sheet",
        )
        request = create_purchase_request(
            division_id=self.division.pk, supplier_id=supplier.pk,
            request_number="PR-FIN-001", required_by=None, notes="Cashbook integration",
            lines=[{"material_id": material.pk, "quantity": "2", "estimated_unit_rate": "100"}],
            actor=self.staff,
        )
        submit_purchase_request(request_id=request.pk, actor=self.staff)
        decide_purchase_request(request_id=request.pk, actor=self.staff, approve=True)
        request_line = request.lines.get()
        order = convert_purchase_request_to_order(
            request_id=request.pk, purchase_order_number="PO-FIN-001",
            order_date="2026-12-04", expected_date=None,
            rates=[{"request_line_id": str(request_line.pk), "unit_rate": "110"}],
            notes="", actor=self.staff,
        )
        invoice = create_supplier_invoice(
            purchase_order_id=order.pk, invoice_number="INV-FIN-001",
            invoice_date=timezone.localdate(), due_date=None, total_amount="220",
            variance_reason="", reference="SUP-REF-001", notes="", actor=self.staff,
        )
        FinanceAccount.objects.create(
            division=self.division, account_type="cash", account_name="Main Cash",
            opening_balance=Decimal("1000.00"), opening_date=timezone.localdate(),
            created_by=self.staff,
        )

        supplier_payment = record_supplier_payment(
            invoice_id=invoice.pk, payment_date=timezone.localdate(), amount="75",
            method="cash", reference="CASH-PAY-001", notes="Part payment", actor=self.staff,
        )

        response = self.client.get("/api/finance/cashbook/")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(Decimal(response.data["supplier_payments_total"]), Decimal("75.00"))
        self.assertEqual(Decimal(response.data["outflows_total"]), Decimal("75.00"))
        self.assertEqual(Decimal(response.data["net_cash_movement"]), Decimal("-75.00"))
        self.assertEqual(Decimal(response.data["supplier_payments_by_method"]["cash"]), Decimal("75.00"))
        cash = next(row for row in response.data["account_balances"] if row["account_type"] == "cash")
        self.assertEqual(Decimal(cash["supplier_payments_since_opening"]), Decimal("75.00"))
        self.assertEqual(Decimal(cash["balance"]), Decimal("925.00"))
        entry = next(row for row in response.data["entries"] if row["id"] == str(supplier_payment.pk))
        self.assertEqual(entry["entry_type"], "supplier_payment")
        self.assertEqual(entry["reference"], "CASH-PAY-001")
        self.assertIn("Finance Integration Supplier", entry["description"])

    def test_purchase_grn_posts_only_accepted_quantity_once_to_stock_ledger(self):
        # The 5 × ₹110 PO total is ₹550; raise this test division limit
        # so the test exercises GRN posting rather than Founder escalation.
        self.division.manager_purchase_limit = Decimal("600.00")
        self.division.save(update_fields=["manager_purchase_limit"])
        supplier = Supplier.objects.create(
            division=self.division, supplier_code="SUP-GRN-001", name="GRN Supplier",
        )
        material = InventoryMaterial.objects.create(
            division=self.division, material_code="GRN-ACR-001", name="Acrylic Sheet",
            category="Acrylic", unit="sheet",
        )
        request = create_purchase_request(
            division_id=self.division.pk, supplier_id=supplier.pk,
            request_number="PR-GRN-001", required_by=None, notes="GRN stock integration",
            lines=[{"material_id": material.pk, "quantity": "5", "estimated_unit_rate": "100"}],
            actor=self.staff,
        )
        submit_purchase_request(request_id=request.pk, actor=self.staff)
        decide_purchase_request(request_id=request.pk, actor=self.staff, approve=True)
        request_line = request.lines.get()
        order = convert_purchase_request_to_order(
            request_id=request.pk, purchase_order_number="PO-GRN-001",
            order_date=timezone.localdate(), expected_date=None,
            rates=[{"request_line_id": str(request_line.pk), "unit_rate": "110"}],
            notes="", actor=self.staff,
        )
        po_line = order.lines.get()
        invoice = create_supplier_invoice(
            purchase_order_id=order.pk, invoice_number="INV-GRN-001",
            invoice_date=timezone.localdate(), due_date=None, total_amount="550",
            variance_reason="", reference="GRN-INV-001", notes="", actor=self.staff,
        )
        receipt = create_goods_receipt(
            purchase_order_id=order.pk, supplier_invoice_id=invoice.pk,
            grn_number="GRN-001", received_date=timezone.localdate(),
            lines=[{
                "purchase_order_line_id": str(po_line.pk),
                "received_quantity": "5", "accepted_quantity": "4",
                "rejected_quantity": "1", "discrepancy_reason": "One sheet damaged",
            }],
            notes="Partial accepted quantity", actor=self.staff,
        )
        posted = post_goods_receipt(receipt_id=receipt.pk, actor=self.staff)
        self.assertEqual(posted.status, GoodsReceiptNote.Status.POSTED)
        self.assertEqual(stock_balance(material), Decimal("4"))
        movement = StockMovement.objects.get(goods_receipt_note=receipt)
        self.assertEqual(movement.movement_type, StockMovement.MovementType.PURCHASE_RECEIPT)
        self.assertEqual(movement.quantity, Decimal("4"))
        self.assertEqual(movement.unit_rate, Decimal("110"))
        order.refresh_from_db()
        self.assertEqual(order.status, "partially_received")
        with self.assertRaises(ValidationError):
            post_goods_receipt(receipt_id=receipt.pk, actor=self.staff)
        self.assertEqual(StockMovement.objects.filter(goods_receipt_note=receipt).count(), 1)


    def test_all_rejected_grn_posts_no_stock_and_does_not_increase_inventory(self):
        self.division.manager_purchase_limit = Decimal("600.00")
        self.division.save(update_fields=["manager_purchase_limit"])
        supplier = Supplier.objects.create(division=self.division, supplier_code="SUP-REJ-001", name="Rejected Supplier")
        material = InventoryMaterial.objects.create(division=self.division, material_code="REJ-ACR-001", name="Acrylic", category="Acrylic", unit="sheet")
        request = create_purchase_request(division_id=self.division.pk, supplier_id=supplier.pk,
            request_number="PR-REJ-001", required_by=None, notes="Rejected receipt",
            lines=[{"material_id": material.pk, "quantity": "2", "estimated_unit_rate": "100"}], actor=self.staff)
        submit_purchase_request(request_id=request.pk, actor=self.staff)
        decide_purchase_request(request_id=request.pk, actor=self.staff, approve=True)
        line = request.lines.get()
        order = convert_purchase_request_to_order(request_id=request.pk, purchase_order_number="PO-REJ-001",
            order_date=timezone.localdate(), expected_date=None,
            rates=[{"request_line_id": str(line.pk), "unit_rate": "110"}], notes="", actor=self.staff)
        invoice = create_supplier_invoice(purchase_order_id=order.pk, invoice_number="INV-REJ-001",
            invoice_date=timezone.localdate(), due_date=None, total_amount="220",
            variance_reason="", reference="", notes="", actor=self.staff)
        receipt = create_goods_receipt(purchase_order_id=order.pk, supplier_invoice_id=invoice.pk,
            grn_number="GRN-REJ-001", received_date=timezone.localdate(),
            lines=[{"purchase_order_line_id": str(order.lines.get().pk), "received_quantity": "2",
                "accepted_quantity": "0", "rejected_quantity": "2", "discrepancy_reason": "All sheets damaged"}],
            notes="", actor=self.staff)
        post_goods_receipt(receipt_id=receipt.pk, actor=self.staff)
        self.assertEqual(stock_balance(material), Decimal("0"))
        self.assertFalse(StockMovement.objects.filter(goods_receipt_note=receipt).exists())
        order.refresh_from_db()
        self.assertEqual(order.status, "issued")

    def test_two_draft_grns_cannot_over_receive_same_purchase_order(self):
        self.division.manager_purchase_limit = Decimal("600.00")
        self.division.save(update_fields=["manager_purchase_limit"])
        supplier = Supplier.objects.create(division=self.division, supplier_code="SUP-OVR-001", name="Overreceipt Supplier")
        material = InventoryMaterial.objects.create(division=self.division, material_code="OVR-ACR-001", name="Acrylic", category="Acrylic", unit="sheet")
        request = create_purchase_request(division_id=self.division.pk, supplier_id=supplier.pk,
            request_number="PR-OVR-001", required_by=None, notes="Cumulative receipt",
            lines=[{"material_id": material.pk, "quantity": "5", "estimated_unit_rate": "100"}], actor=self.staff)
        submit_purchase_request(request_id=request.pk, actor=self.staff)
        decide_purchase_request(request_id=request.pk, actor=self.staff, approve=True)
        line = request.lines.get()
        order = convert_purchase_request_to_order(request_id=request.pk, purchase_order_number="PO-OVR-001",
            order_date=timezone.localdate(), expected_date=None,
            rates=[{"request_line_id": str(line.pk), "unit_rate": "110"}], notes="", actor=self.staff)
        invoice = create_supplier_invoice(purchase_order_id=order.pk, invoice_number="INV-OVR-001",
            invoice_date=timezone.localdate(), due_date=None, total_amount="550",
            variance_reason="", reference="", notes="", actor=self.staff)
        po_line_id = str(order.lines.get().pk)
        def draft(number, qty):
            return create_goods_receipt(purchase_order_id=order.pk, supplier_invoice_id=invoice.pk,
                grn_number=number, received_date=timezone.localdate(),
                lines=[{"purchase_order_line_id": po_line_id, "received_quantity": qty,
                    "accepted_quantity": qty, "rejected_quantity": "0"}], notes="", actor=self.staff)
        first = draft("GRN-OVR-001", "3")
        second = draft("GRN-OVR-002", "3")
        post_goods_receipt(receipt_id=first.pk, actor=self.staff)
        with self.assertRaises(ValidationError):
            post_goods_receipt(receipt_id=second.pk, actor=self.staff)
        self.assertEqual(stock_balance(material), Decimal("3"))
        self.assertEqual(StockMovement.objects.filter(purchase_order_line_id=po_line_id).count(), 1)
        second.refresh_from_db()
        self.assertEqual(second.status, GoodsReceiptNote.Status.DRAFT)

    def test_cashbook_calculates_cash_balance_from_opening_balance_and_expenses(self):
        FinanceAccount.objects.create(
            division=self.division, account_type="cash", account_name="Main Cash",
            opening_balance=Decimal("1000.00"), opening_date="2026-12-01",
            created_by=self.staff,
        )
        self.make_expense(
            expense_date="2026-12-06", amount=Decimal("125.00"),
            payment_method=ExpenseRecord.PaymentMethod.CASH,
        )
        response = self.client.get("/api/finance/cashbook/?date_to=2026-12-06")
        self.assertEqual(response.status_code, 200, response.data)
        cash = next(row for row in response.data["account_balances"] if row["account_type"] == "cash")
        self.assertEqual(Decimal(cash["balance"]), Decimal("875.00"))
        self.assertEqual(response.data["account_balance_status"], "configured")

    def test_finance_account_rejects_bulk_create_validation_bypass(self):
        with self.assertRaises(ValidationError):
            FinanceAccount.objects.bulk_create([
                FinanceAccount(
                    division=self.division,
                    account_type="cash",
                    account_name="   ",
                    opening_balance=Decimal("100.00"),
                    opening_date="2026-12-01",
                    created_by=self.staff,
                )
            ])
        self.assertFalse(FinanceAccount.objects.filter(division=self.division).exists())

    def test_cashbook_reconciles_cash_bank_and_upi_from_each_opening_date(self):
        accounts = {
            "cash": FinanceAccount.objects.create(
                division=self.division, account_type="cash", account_name="Main Cash",
                opening_balance=Decimal("1000.00"), opening_date="2026-12-01",
                created_by=self.staff,
            ),
            "bank": FinanceAccount.objects.create(
                division=self.division, account_type="bank", account_name="Operating Bank",
                opening_balance=Decimal("2000.00"), opening_date="2026-12-05",
                created_by=self.staff,
            ),
            "upi": FinanceAccount.objects.create(
                division=self.division, account_type="upi", account_name="Business UPI",
                opening_balance=Decimal("3000.00"), opening_date="2026-12-07",
                created_by=self.staff,
            ),
        }
        self.make_expense(
            expense_date="2026-11-30", amount=Decimal("25.00"),
            payment_method=ExpenseRecord.PaymentMethod.CASH,
            description="Before cash opening date",
        )
        self.make_expense(
            expense_date="2026-12-03", amount=Decimal("25.00"),
            payment_method=ExpenseRecord.PaymentMethod.CASH,
            description="After opening date but before report period",
        )
        self.make_expense(
            expense_date="2026-12-06", amount=Decimal("100.00"),
            payment_method=ExpenseRecord.PaymentMethod.CASH,
        )
        self.make_expense(
            expense_date="2026-12-06", amount=Decimal("200.00"),
            payment_method=ExpenseRecord.PaymentMethod.BANK,
        )
        self.make_expense(
            expense_date="2026-12-07", amount=Decimal("50.00"),
            payment_method=ExpenseRecord.PaymentMethod.UPI,
        )

        response = self.client.get(
            "/api/finance/cashbook/?date_from=2026-12-06&date_to=2026-12-08"
        )
        self.assertEqual(response.status_code, 200, response.data)
        balances = {row["account_type"]: row for row in response.data["account_balances"]}
        self.assertEqual(set(balances), set(accounts))
        expected = {
            "cash": (Decimal("1000.00"), Decimal("125.00"), Decimal("875.00")),
            "bank": (Decimal("2000.00"), Decimal("200.00"), Decimal("1800.00")),
            "upi": (Decimal("3000.00"), Decimal("50.00"), Decimal("2950.00")),
        }
        for account_type, (opening, outflow, closing) in expected.items():
            with self.subTest(account_type=account_type):
                row = balances[account_type]
                self.assertEqual(Decimal(row["opening_balance"]), opening)
                self.assertEqual(Decimal(row["expenses_since_opening"]), outflow)
                self.assertEqual(Decimal(row["receipts_since_opening"]), Decimal("0.00"))
                self.assertEqual(Decimal(row["supplier_payments_since_opening"]), Decimal("0.00"))
                self.assertEqual(Decimal(row["balance"]), closing)
                self.assertEqual(
                    Decimal(row["balance"]),
                    opening + Decimal(row["receipts_since_opening"])
                    - Decimal(row["expenses_since_opening"])
                    - Decimal(row["supplier_payments_since_opening"]),
                )
                self.assertEqual(row["as_of_date"], "2026-12-08")

        # The date_from filter controls period totals, not the account's opening-to-date balance.
        self.assertEqual(Decimal(response.data["expenses_total"]), Decimal("350.00"))
        self.assertEqual(response.data["expense_count"], 3)

    def test_cashbook_marks_opening_accounts_unconfigured_instead_of_zero(self):
        response = self.client.get("/api/finance/cashbook/")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["account_balance_status"], "opening_accounts_not_configured")
        self.assertEqual(response.data["account_balances"], [])

    def test_finance_reports_include_daily_and_monthly_income_expense_summaries(self):
        self.make_expense(
            expense_date="2026-12-06", amount=Decimal("300.00"),
            payment_method=ExpenseRecord.PaymentMethod.BANK,
        )
        response = self.client.get("/api/finance/reports/?date_from=2026-12-01&date_to=2026-12-31")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(len(response.data["daily_summary"]), 1)
        self.assertEqual(response.data["daily_summary"][0]["period"], "2026-12-06")
        self.assertEqual(Decimal(response.data["daily_summary"][0]["expenses"]), Decimal("300.00"))
        self.assertEqual(len(response.data["monthly_summary"]), 1)
        self.assertEqual(response.data["monthly_summary"][0]["period"], "2026-12")


    def test_statement_reconciliation_matches_ledger_and_completes_only_at_zero_variance(self):
        account = FinanceAccount.objects.create(
            division=self.division, account_type="bank", account_name="Main Bank",
            opening_balance=Decimal("500.00"), opening_date="2026-12-01",
            created_by=self.staff,
        )
        expense = self.make_expense(
            expense_date="2026-12-06", amount=Decimal("100.00"),
            payment_method=ExpenseRecord.PaymentMethod.BANK,
        )
        created = self.client.post("/api/finance/reconciliations/", {
            "account": str(account.pk), "period_start": "2026-12-06",
            "period_end": "2026-12-06", "statement_opening_balance": "500.00",
            "statement_closing_balance": "400.00",
        }, format="json")
        self.assertEqual(created.status_code, 201, created.data)
        reconciliation_id = created.data["id"]
        line = self.client.post(f"/api/finance/reconciliations/{reconciliation_id}/lines/", {
            "transaction_date": "2026-12-06", "description": "Workshop bill",
            "direction": "debit", "amount": "100.00", "reference": "BANK-100",
        }, format="json")
        self.assertEqual(line.status_code, 201, line.data)
        matched = self.client.post(
            f"/api/finance/reconciliations/{reconciliation_id}/lines/{line.data['id']}/match/",
            {"source_type": "expense", "source_id": str(expense.pk)}, format="json",
        )
        self.assertEqual(matched.status_code, 200, matched.data)
        completed = self.client.post(
            f"/api/finance/reconciliations/{reconciliation_id}/complete/", {}, format="json",
        )
        self.assertEqual(completed.status_code, 200, completed.data)
        self.assertEqual(completed.data["status"], "reconciled")
        self.assertEqual(Decimal(completed.data["book_closing_balance"]), Decimal("400.00"))
        self.assertEqual(Decimal(completed.data["variance"]), Decimal("0.00"))


    def _create_reconciliation(self, account, closing="400.00"):
        response = self.client.post("/api/finance/reconciliations/", {
            "account": str(account.pk), "period_start": "2026-12-06",
            "period_end": "2026-12-06", "statement_opening_balance": "500.00",
            "statement_closing_balance": closing,
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        return response.data["id"]

    def _create_bank_account(self):
        return FinanceAccount.objects.create(
            division=self.division, account_type="bank", account_name="Reconciliation Bank",
            opening_balance=Decimal("500.00"), opening_date="2026-12-01",
            created_by=self.staff,
        )

    def test_reconciliation_rejects_statement_line_arithmetic_mismatch(self):
        account = self._create_bank_account()
        expense = self.make_expense(
            expense_date="2026-12-06", amount=Decimal("100.00"),
            payment_method=ExpenseRecord.PaymentMethod.BANK,
        )
        reconciliation_id = self._create_reconciliation(account, closing="401.00")
        line = self.client.post(f"/api/finance/reconciliations/{reconciliation_id}/lines/", {
            "transaction_date": "2026-12-06", "description": "Bank expense",
            "direction": "debit", "amount": "100.00",
        }, format="json")
        self.assertEqual(line.status_code, 201, line.data)
        matched = self.client.post(
            f"/api/finance/reconciliations/{reconciliation_id}/lines/{line.data['id']}/match/",
            {"source_type": "expense", "source_id": str(expense.pk)}, format="json",
        )
        self.assertEqual(matched.status_code, 200, matched.data)
        completed = self.client.post(
            f"/api/finance/reconciliations/{reconciliation_id}/complete/", {}, format="json",
        )
        self.assertEqual(completed.status_code, 400, completed.data)
        self.assertIn("statement_closing_balance", completed.data)
        reconciliation = self.client.get("/api/finance/reconciliations/")
        self.assertEqual(reconciliation.data[0]["status"], "open")

    def test_reconciliation_rejects_unmatched_book_transaction(self):
        account = self._create_bank_account()
        first = self.make_expense(
            expense_date="2026-12-06", amount=Decimal("100.00"),
            payment_method=ExpenseRecord.PaymentMethod.BANK,
            description="Matched expense",
        )
        self.make_expense(
            expense_date="2026-12-06", amount=Decimal("25.00"),
            payment_method=ExpenseRecord.PaymentMethod.BANK,
            description="Unmatched expense",
        )
        reconciliation_id = self._create_reconciliation(account, closing="400.00")
        line = self.client.post(f"/api/finance/reconciliations/{reconciliation_id}/lines/", {
            "transaction_date": "2026-12-06", "description": "Matched bank expense",
            "direction": "debit", "amount": "100.00",
        }, format="json")
        self.assertEqual(line.status_code, 201, line.data)
        matched = self.client.post(
            f"/api/finance/reconciliations/{reconciliation_id}/lines/{line.data['id']}/match/",
            {"source_type": "expense", "source_id": str(first.pk)}, format="json",
        )
        self.assertEqual(matched.status_code, 200, matched.data)
        completed = self.client.post(
            f"/api/finance/reconciliations/{reconciliation_id}/complete/", {}, format="json",
        )
        self.assertEqual(completed.status_code, 400, completed.data)
        self.assertIn("unmatched_book_transactions", completed.data)

    def test_reconciliation_prevents_matching_one_book_entry_twice(self):
        account = self._create_bank_account()
        expense = self.make_expense(
            expense_date="2026-12-06", amount=Decimal("100.00"),
            payment_method=ExpenseRecord.PaymentMethod.BANK,
        )
        reconciliation_id = self._create_reconciliation(account, closing="300.00")
        line_ids = []
        for description in ("First statement line", "Duplicate statement line"):
            line = self.client.post(f"/api/finance/reconciliations/{reconciliation_id}/lines/", {
                "transaction_date": "2026-12-06", "description": description,
                "direction": "debit", "amount": "100.00",
            }, format="json")
            self.assertEqual(line.status_code, 201, line.data)
            line_ids.append(line.data["id"])
        first = self.client.post(
            f"/api/finance/reconciliations/{reconciliation_id}/lines/{line_ids[0]}/match/",
            {"source_type": "expense", "source_id": str(expense.pk)}, format="json",
        )
        self.assertEqual(first.status_code, 200, first.data)
        duplicate = self.client.post(
            f"/api/finance/reconciliations/{reconciliation_id}/lines/{line_ids[1]}/match/",
            {"source_type": "expense", "source_id": str(expense.pk)}, format="json",
        )
        self.assertEqual(duplicate.status_code, 400, duplicate.data)

    def test_customer_statement_has_datewise_orders_receipts_and_derived_brought_forward(self):
        from .models import Customer, PaymentRecord, SalesOrder
        customer = Customer.objects.create(customer_code="CUST-FIN-001", display_name="Finance Customer")
        order = SalesOrder.objects.create(
            order_number="SO-FIN-001", customer=customer, division=self.division,
            order_date="2026-12-05", grand_total=Decimal("1000.00"),
            advance_received=Decimal("300.00"), balance_due=Decimal("700.00"),
            created_by=self.staff,
        )
        PaymentRecord.objects.create(
            sales_order=order, payment_type=PaymentRecord.PaymentType.ADVANCE,
            amount=Decimal("300.00"), payment_method=PaymentRecord.PaymentMethod.CASH,
            recorded_by=self.staff, recorded_at=timezone.make_aware(
                timezone.datetime(2026, 12, 6, 10, 0, 0)
            ),
        )
        response = self.client.get(
            f"/api/finance/customer-statements/?customer={customer.pk}&date_from=2026-12-06"
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["opening_balance_status"], "not_configured")
        self.assertEqual(Decimal(response.data["brought_forward_balance"]), Decimal("1000.00"))
        self.assertEqual(Decimal(response.data["period_credits"]), Decimal("300.00"))
        self.assertEqual(Decimal(response.data["closing_balance"]), Decimal("700.00"))
        self.assertEqual(response.data["transaction_count"], 1)
        self.assertEqual(response.data["transactions"][0]["transaction_type"], "receipt")

    def test_supplier_statement_has_datewise_invoice_payment_and_derived_brought_forward(self):
        supplier = Supplier.objects.create(
            division=self.division, supplier_code="SUP-STMT-001", name="Statement Supplier",
        )
        material = InventoryMaterial.objects.create(
            division=self.division, material_code="STMT-ACR-001", name="Statement Acrylic",
            category="Acrylic", unit="sheet",
        )
        request = create_purchase_request(
            division_id=self.division.pk, supplier_id=supplier.pk,
            request_number="PR-STMT-001", required_by=None, notes="Supplier statement test",
            lines=[{"material_id": material.pk, "quantity": "2", "estimated_unit_rate": "100"}],
            actor=self.staff,
        )
        submit_purchase_request(request_id=request.pk, actor=self.staff)
        decide_purchase_request(request_id=request.pk, actor=self.staff, approve=True)
        request_line = request.lines.get()
        order = convert_purchase_request_to_order(
            request_id=request.pk, purchase_order_number="PO-STMT-001",
            order_date=timezone.localdate(), expected_date=None,
            rates=[{"request_line_id": str(request_line.pk), "unit_rate": "110"}],
            notes="", actor=self.staff,
        )
        invoice = create_supplier_invoice(
            purchase_order_id=order.pk, invoice_number="INV-STMT-001",
            invoice_date="2026-12-05", due_date=None, total_amount="220",
            variance_reason="", reference="STMT-REF-001", notes="", actor=self.staff,
        )
        record_supplier_payment(
            invoice_id=invoice.pk, payment_date="2026-12-06", amount="75",
            method="cash", reference="STMT-PAY-001", notes="Statement part payment", actor=self.staff,
        )
        response = self.client.get(
            f"/api/finance/supplier-statements/?supplier={supplier.pk}&date_from=2026-12-06"
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["opening_balance_status"], "not_configured")
        self.assertEqual(Decimal(response.data["brought_forward_balance"]), Decimal("220.00"))
        self.assertEqual(Decimal(response.data["period_debits"]), Decimal("75.00"))
        self.assertEqual(Decimal(response.data["period_credits"]), Decimal("0.00"))
        self.assertEqual(Decimal(response.data["closing_balance"]), Decimal("145.00"))
        self.assertEqual(response.data["transaction_count"], 1)
        self.assertEqual(response.data["transactions"][0]["transaction_type"], "payment")

    def test_account_statements_reject_invalid_date_range_and_missing_account(self):
        missing = self.client.get("/api/finance/customer-statements/")
        self.assertEqual(missing.status_code, 400)
        from .models import Customer, SalesOrder
        account = Customer.objects.create(customer_code="CUST-DATE-001", display_name="Date Filter Customer")
        SalesOrder.objects.create(
            order_number="SO-DATE-001", customer=account, division=self.division,
            order_date="2026-12-05", grand_total=Decimal("100.00"),
            balance_due=Decimal("100.00"), created_by=self.staff,
        )
        invalid_date = self.client.get(f"/api/finance/customer-statements/?customer={account.pk}&date_from=bad")
        self.assertEqual(invalid_date.status_code, 400)
        invalid_range = self.client.get(f"/api/finance/customer-statements/?customer={account.pk}&date_from=2026-12-10&date_to=2026-12-01")
        self.assertEqual(invalid_range.status_code, 400)

    def test_account_statement_options_are_limited_to_finance_divisions(self):
        from .models import Customer, SalesOrder
        customer = Customer.objects.create(customer_code="CUST-OPT-001", display_name="Visible Customer")
        SalesOrder.objects.create(
            order_number="SO-OPT-001", customer=customer, division=self.division,
            order_date="2026-12-05", grand_total=Decimal("100.00"),
            balance_due=Decimal("100.00"), created_by=self.staff,
        )
        response = self.client.get("/api/finance/account-statement-options/")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual([row["id"] for row in response.data["customers"]], [str(customer.pk)])
        denied = self.client.get(f"/api/finance/account-statement-options/?division={self.other_division.pk}")
        self.assertEqual(denied.status_code, 403)



    def test_department_profitability_requires_job_card_for_every_allocated_order(self):
        department = Department.objects.create(division=self.division, name="Finance Complete Coverage")
        customer = Customer.objects.create(customer_code="FIN-COVER-CUST", display_name="Coverage Customer")
        first_order = SalesOrder.objects.create(
            order_number="FIN-COVER-SO-001", customer=customer, division=self.division,
            order_date="2026-12-18", grand_total=Decimal("1000.00"),
            balance_due=Decimal("1000.00"), created_by=self.staff,
        )
        second_order = SalesOrder.objects.create(
            order_number="FIN-COVER-SO-002", customer=customer, division=self.division,
            order_date="2026-12-18", grand_total=Decimal("500.00"),
            balance_due=Decimal("500.00"), created_by=self.staff,
        )
        for order, amount in ((first_order, "1000.00"), (second_order, "500.00")):
            DepartmentRevenueAllocation.objects.create(
                sales_order=order, department=department, revision=1,
                amount=Decimal(amount), allocated_by=self.staff,
            )
        design = DesignRecord.objects.create(sales_order=first_order, title="Coverage test design")
        revision = DesignRevision.objects.create(
            design_record=design, revision_number=1, status="submitted", created_by=self.staff,
        )
        record_design_approval(
            revision_id=revision.pk, reviewer_type="customer", decision="approved", actor=self.staff,
        )
        record_design_approval(
            revision_id=revision.pk, reviewer_type="manager", decision="approved", actor=self.staff,
        )
        revision.refresh_from_db()
        self.assertEqual(revision.status, "approved")
        self.assertIsNotNone(revision.locked_at)
        JobCard.objects.create(
            job_number="FIN-COVER-JOB-001", sales_order=first_order,
            approved_design_revision=revision, division=self.division,
            department=department, requirements="Coverage regression test",
        )
        with patch("core.finance_report_views.calculate_job_cost") as calculate:
            calculate.return_value = {"complete": True, "actual_cost": Decimal("400.00")}
            response = self.client.get("/api/finance/reports/")
        self.assertEqual(response.status_code, 200, response.data)
        row = next(item for item in response.data["department_profitability"] if item["department_id"] == str(department.pk))
        self.assertEqual(row["allocated_revenue"], "1500.00")
        self.assertEqual(row["job_cards"], 1)
        self.assertEqual(row["job_cost_status"], "pending_job_costing")
        self.assertIsNone(row["job_cost_total"])
        self.assertIsNone(row["gross_profit"])

    def test_department_profitability_uses_latest_allocation_and_marks_unallocated_orders_pending(self):
        creatives = Department.objects.create(division=self.division, name="Finance Creatives")
        cnc = Department.objects.create(division=self.division, name="Finance CNC")
        packing = Department.objects.create(division=self.division, name="Finance Packing")
        customer = Customer.objects.create(customer_code="FIN-DEPT-CUST", display_name="Finance Department Customer")
        allocated_order = SalesOrder.objects.create(
            order_number="FIN-DEPT-SO-001", customer=customer, division=self.division,
            order_date="2026-12-16", grand_total=Decimal("1000.00"),
            balance_due=Decimal("1000.00"), created_by=self.staff,
        )
        SalesOrder.objects.create(
            order_number="FIN-DEPT-SO-002", customer=customer, division=self.division,
            order_date="2026-12-16", grand_total=Decimal("500.00"),
            balance_due=Decimal("500.00"), created_by=self.staff,
        )
        DepartmentRevenueAllocation.objects.create(
            sales_order=allocated_order, department=creatives, revision=1,
            amount=Decimal("1000.00"), allocated_by=self.staff,
        )
        DepartmentRevenueAllocation.objects.create(
            sales_order=allocated_order, department=creatives, revision=2,
            amount=Decimal("700.00"), allocated_by=self.staff,
        )
        DepartmentRevenueAllocation.objects.create(
            sales_order=allocated_order, department=cnc, revision=2,
            amount=Decimal("300.00"), allocated_by=self.staff,
        )

        response = self.client.get("/api/finance/reports/")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["unallocated_orders"], 1)
        rows = {row["department_name"]: row for row in response.data["department_profitability"]}
        self.assertEqual(rows["Finance Creatives"]["allocated_revenue"], "700.00")
        self.assertEqual(rows["Finance CNC"]["allocated_revenue"], "300.00")
        self.assertEqual(rows["Finance Packing"]["allocated_revenue"], "0.00")
        self.assertEqual(rows["Finance Packing"]["allocation_status"], "pending_allocation")
        self.assertEqual(rows["Finance Creatives"]["allocation_status"], "pending_allocation")
        self.assertEqual(rows["Finance CNC"]["allocation_status"], "pending_allocation")
        self.assertIsNone(rows["Finance Creatives"]["gross_profit"])
        self.assertEqual(rows["Finance Creatives"]["job_cost_status"], "pending_job_costing")
        self.assertIsNone(response.data["net_profit"])
