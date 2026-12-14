from django.contrib import admin
from . import models

for model in [
    models.Division, models.Department, models.StaffProfile, models.Role,
    models.Permission, models.RolePermission, models.StaffRole,
    models.StaffDepartment, models.StaffDivision, models.Customer,
    models.Enquiry, models.FollowUp, models.CustomerCommunication,
    models.ApprovalRequest, models.Quotation, models.QuotationItem,
    models.SalesOrder, models.OrderItem, models.OrderAssignment,
    models.OrderStatusEvent, models.DesignRecord, models.DesignRevision,
    models.StoredFile, models.DesignRevisionFile,
    models.JobCard, models.ProductionStage, models.ProductionUpdate,
    models.JobCardMaterialLine, models.WorkTimeEntry,
    models.StaffTask, models.TaskUpdate, models.AuditEvent,
]:
    admin.site.register(model)


@admin.register(models.DesignApproval)
class DesignApprovalAdmin(admin.ModelAdmin):
    list_display = ("design_revision", "reviewer_type", "decision", "reviewed_by", "reviewed_at")
    list_filter = ("reviewer_type", "decision")
    search_fields = ("design_revision__design_record__title", "comments")
    readonly_fields = (
        "design_revision", "reviewer_type", "decision",
        "reviewed_by", "reviewed_at", "comments",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class InventoryReadOnlyAdmin(admin.ModelAdmin):
    def get_readonly_fields(self, request, obj=None):
        return [field.name for field in self.model._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


for inventory_model in (
    models.InventoryMaterial,
    models.MaterialRate,
    models.OffcutRecord,
    models.StockMovement,
):
    admin.site.register(inventory_model, InventoryReadOnlyAdmin)


for purchasing_model in (
    models.Supplier,
    models.PurchaseRequest,
    models.PurchaseRequestLine,
    models.PurchaseOrder,
    models.PurchaseOrderLine,
    models.SupplierInvoice,
    models.GoodsReceiptNote,
    models.GoodsReceiptLine,
    models.SupplierPayment,
):
    admin.site.register(purchasing_model, InventoryReadOnlyAdmin)


for machine_model in (models.MachineRate, models.MachineOperation, models.MachineAsset, models.MachineSchedule):
    admin.site.register(machine_model, InventoryReadOnlyAdmin)


admin.site.register(models.QCInspection, InventoryReadOnlyAdmin)


for delivery_model in (models.DeliveryJob, models.DeliveryEvent):
    admin.site.register(delivery_model, InventoryReadOnlyAdmin)


admin.site.register(models.ExpenseRecord, InventoryReadOnlyAdmin)
