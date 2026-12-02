from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import CustomerViewSet, CustomerCommunicationViewSet, DesignRecordViewSet, DesignRevisionViewSet, EnquiryViewSet, FollowUpViewSet, health
from .production_views import JobCardViewSet, ProductionStageViewSet, StaffTaskViewSet, WorkTimeEntryViewSet
from .quotation_views import QuotationItemViewSet, QuotationViewSet
from .sales_order_views import SalesOrderViewSet
from .dashboard_views import FounderDashboardView

router = DefaultRouter()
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

urlpatterns = [
    path("founder-dashboard/", FounderDashboardView.as_view(), name="founder-dashboard"),
    path("health/", health, name="api-health"),
    path("", include(router.urls)),
]
