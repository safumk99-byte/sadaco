            raise PermissionDenied("Only the assigned designer or authorized Manager may submit this revision.")
        if revision.locked_at is not None or revision.status not in {"pending", "revision_required", "in_progress"}:
            raise serializers.ValidationError({"status": "This revision cannot be submitted in its current state."})
        before = {"status": revision.status, "submitted_at": revision.submitted_at.isoformat() if revision.submitted_at else None}
        revision.status = "submitted"
        revision.submitted_at = timezone.now()
        revision.save(update_fields=["status", "submitted_at", "updated_at"])
        record.status = "submitted"
        record.save(update_fields=["status", "updated_at"])
        AuditEvent.objects.create(
            actor=profile, entity_type="DesignRevision", entity_id=revision.pk,
            action="submitted", before_data=before,
            after_data={"status": revision.status, "submitted_at": revision.submitted_at.isoformat()},
        )
        return Response(DesignRevisionSerializer(revision).data)

    @action(detail=True, methods=["post"], url_path="approval")
    def approval(self, request, pk=None):
        revision = self.get_object()
        if revision.status != "submitted":
            raise serializers.ValidationError({
                "status": "A design revision must be submitted before approval can be recorded."
            })
        input_serializer = DesignApprovalSubmissionSerializer(data=request.data)
        input_serializer.is_valid(raise_exception=True)
        try:
            approval = record_design_approval(
                revision_id=revision.pk,
                actor=request.user.staff_profile,
                **input_serializer.validated_data,
            )
        except ValidationError as exc:
            detail = getattr(exc, "message_dict", None) or exc.messages
            raise serializers.ValidationError(detail)
        revision.refresh_from_db()
        record = revision.design_record
        next_record_status = (
            "approved" if revision.locked_at is not None
            else "revision_required" if revision.status == "revision_required"
            else "customer_approval_pending"
        )
        if record.status != next_record_status:
            before = {"status": record.status}
            record.status = next_record_status
            record.save(update_fields=["status", "updated_at"])
            AuditEvent.objects.create(
                actor=request.user.staff_profile, entity_type="DesignRecord",
                entity_id=record.pk, action="status_changed",
                before_data=before, after_data={"status": record.status},
            )
        return Response(
            DesignApprovalReadSerializer(approval).data,
            status=status.HTTP_201_CREATED,
        )