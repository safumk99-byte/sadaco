from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import crm_form_options, CustomerViewSet, CustomerCommunicationViewSet, DesignRecordViewSet, DesignRevisionViewSet, EnquiryViewSet, FollowUpViewSet, health
from .production_views import JobCardViewSet, ProductionStageViewSet, StaffTaskViewSet, WorkTimeEntryViewSet, PrivateFileUploadView, PrivateFileDownloadView
from .quotation_views import QuotationItemViewSet, QuotationViewSet
from .sales_order_views import SalesOrderViewSet
from .dashboard_views import FounderDashboardView
from .founder_config_views import FounderConfigurationView
from .views import FounderAuditEventViewSet
from .auth_views import csrf_token, session_login, session_logout, session_me
from .inventory_views import InventoryMaterialViewSet, MaterialRateViewSet, OffcutRecordViewSet, StockMovementViewSet, StocktakeRecordViewSet
from .purchasing_views import SupplierViewSet, PurchaseRequestViewSet, PurchaseOrderViewSet, SupplierInvoiceViewSet, GoodsReceiptViewSet, SupplierPaymentViewSet
from .machine_views import MachineRateViewSet, MachineOperationViewSet
from .machine_schedule_views import MachineAssetViewSet, MachineScheduleViewSet
from .machine_maintenance_views import MachineMaintenanceView, MachineMaintenanceTransitionView, MachineKPIView
from .qc_views import QCInspectionViewSet
from .delivery_views import DeliveryJobViewSet
from .site_visit_views import SiteVisitViewSet
from .finance_views import ExpenseRecordViewSet, CashbookView
from .finance_report_views import FinanceReportsView
from .finance_statement_views import FinanceStatementOptionsView, CustomerAccountStatementView, SupplierAccountStatementView
from .finance_account_views import FinanceAccountView
from .job_costing_views import JobLabourRateView, JobPricingCalculatorView
from .job_costing_template_views import ApplyJobCostingTemplateView, JobCostingTemplateView
from .finance_reconciliation_views import FinanceReconciliationView, FinanceReconciliationLinesView, FinanceReconciliationMatchView, FinanceReconciliationCompleteView
from .report_export_views import OperationalExportView

router = DefaultRouter()
router.register("audit-events", FounderAuditEventViewSet, basename="audit-event")
router.register("customers", CustomerViewSet, basename="customer")
router.register("customer-communications", CustomerCommunicationViewSet, basename="customer-communication")
router.register("enquiries", EnquiryViewSet, basename="enquiry")
router.register("follow-ups", FollowUpViewSet, basename="follow-up")
router.register("design-records", DesignRecordViewSet, basename="design-record")
router.register("design-revisions", DesignRevisionViewSet, basename="design-revision")
router.register("job-cards", JobCardViewSet, basename="job-card")
router.register("production-stages", ProductionStageViewSet, basename="production-stage")
router.register("work-time", WorkTimeEntryViewSet, basename="work-time")
router.register("staff-tasks", StaffTaskViewSet, basename="staff-task")
router.register("quotations", QuotationViewSet, basename="quotation")
router.register("quotation-items", QuotationItemViewSet, basename="quotation-item")
router.register("sales-orders", SalesOrderViewSet, basename="sales-order")
router.register("inventory/materials", InventoryMaterialViewSet, basename="inventory-material")
router.register("inventory/rates", MaterialRateViewSet, basename="inventory-rate")
router.register("inventory/stock-movements", StockMovementViewSet, basename="stock-movement")
router.register("inventory/offcuts", OffcutRecordViewSet, basename="inventory-offcut")
router.register("inventory/stocktakes", StocktakeRecordViewSet, basename="inventory-stocktake")
router.register("purchasing/suppliers", SupplierViewSet, basename="purchasing-supplier")
router.register("purchasing/requests", PurchaseRequestViewSet, basename="purchase-request")
router.register("purchasing/orders", PurchaseOrderViewSet, basename="purchase-order")
router.register("purchasing/invoices", SupplierInvoiceViewSet, basename="supplier-invoice")
router.register("purchasing/goods-receipts", GoodsReceiptViewSet, basename="goods-receipt")
router.register("purchasing/payments", SupplierPaymentViewSet, basename="supplier-payment")
router.register("production/machine-rates", MachineRateViewSet, basename="machine-rate")
router.register("production/machine-operations", MachineOperationViewSet, basename="machine-operation")
router.register("production/machines", MachineAssetViewSet, basename="machine-asset")
router.register("production/machine-schedules", MachineScheduleViewSet, basename="machine-schedule")
router.register("production/qc-inspections", QCInspectionViewSet, basename="qc-inspection")
router.register("production/deliveries", DeliveryJobViewSet, basename="delivery-job")
router.register("interior/site-visits", SiteVisitViewSet, basename="site-visit")
router.register("finance/expenses", ExpenseRecordViewSet, basename="finance-expense")

urlpatterns = [
    path("auth/csrf/", csrf_token, name="auth-csrf"),
    path("crm-form-options/", crm_form_options, name="crm-form-options"),
    path("auth/login/", session_login, name="auth-login"),
    path("auth/logout/", session_logout, name="auth-logout"),
    path("auth/me/", session_me, name="auth-me"),
    path("founder-dashboard/", FounderDashboardView.as_view(), name="founder-dashboard"),
    path("production/machine-maintenance/", MachineMaintenanceView.as_view(), name="machine-maintenance"),
    path("production/machine-maintenance/<uuid:record_id>/transition/", MachineMaintenanceTransitionView.as_view(), name="machine-maintenance-transition"),
    path("production/machine-kpis/", MachineKPIView.as_view(), name="machine-kpis"),
    path("finance/cashbook/", CashbookView.as_view(), name="finance-cashbook"),
    path("finance/accounts/", FinanceAccountView.as_view(), name="finance-accounts"),
    path("finance/reconciliations/", FinanceReconciliationView.as_view(), name="finance-reconciliations"),
    path("finance/reconciliations/<uuid:reconciliation_id>/lines/", FinanceReconciliationLinesView.as_view(), name="finance-reconciliation-lines"),
    path("finance/reconciliations/<uuid:reconciliation_id>/lines/<uuid:line_id>/match/", FinanceReconciliationMatchView.as_view(), name="finance-reconciliation-match"),
    path("finance/reconciliations/<uuid:reconciliation_id>/complete/", FinanceReconciliationCompleteView.as_view(), name="finance-reconciliation-complete"),
    path("finance/reports/", FinanceReportsView.as_view(), name="finance-reports"),
    path("reports/exports/<str:dataset>/", OperationalExportView.as_view(), name="operational-report-export"),
    path("finance/account-statement-options/", FinanceStatementOptionsView.as_view(), name="finance-account-statement-options"),
    path("finance/customer-statements/", CustomerAccountStatementView.as_view(), name="finance-customer-statements"),
    path("finance/supplier-statements/", SupplierAccountStatementView.as_view(), name="finance-supplier-statements"),
    path("finance/job-labour-rates/", JobLabourRateView.as_view(), name="finance-job-labour-rates"),
    path("finance/pricing-calculator/", JobPricingCalculatorView.as_view(), name="finance-pricing-calculator"),
    path("finance/job-costing-templates/", JobCostingTemplateView.as_view(), name="finance-job-costing-templates"),
    path("job-cards/<uuid:job_card_id>/costing/apply-template/", ApplyJobCostingTemplateView.as_view(), name="job-card-costing-apply-template"),
    path("founder-configuration/", FounderConfigurationView.as_view(), name="founder-configuration"),
    path("health/", health, name="api-health"),
    path("files/upload/", PrivateFileUploadView.as_view(), name="private-file-upload"),
    path("files/<uuid:file_id>/", PrivateFileDownloadView.as_view(), name="private-file-download"),
    path("", include(router.urls)),
]
