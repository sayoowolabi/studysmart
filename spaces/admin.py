from django import forms
from django.contrib import admin, messages
from django.contrib.gis.admin import GISModelAdmin
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect
from django.urls import path, reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .models import AdministrativeArea, FACILITY_FIELDS, SOURCE_OWNED_FIELDS, StudySpace, SyncRun
from .sync import start_background_sync


class StudySpaceAdminForm(forms.ModelForm):
    class Meta:
        model = StudySpace
        fields = "__all__"

    def clean(self):
        cleaned = super().clean()
        if any(field in self.changed_data for field in FACILITY_FIELDS):
            cleaned["facility_import_locked"] = True
        # Hours typed in by an administrator are protected from the next import, like facilities.
        if "opening_hours" in self.changed_data:
            cleaned["opening_hours_locked"] = True
            self.instance.opening_hours_locked = True
        if cleaned.get("facility_import_locked") and not cleaned.get("facility_verification_notes", "").strip():
            self.add_error("facility_verification_notes", "Describe the evidence for the facility values.")
        return cleaned


SOURCE_READONLY = (
    "source_dataset", "source_id", "source_kind", "source_url", "source_licence",
    "source_retrieved_at", "source_srid", "source_attributes", "imported_at",
)


@admin.register(StudySpace)
class StudySpaceAdmin(GISModelAdmin):
    form = StudySpaceAdminForm
    list_display = ("name", "space_type", "indoor_seating", "has_wifi", "hours_known", "source_kind")
    list_filter = ("space_type", *FACILITY_FIELDS, "facility_import_locked", "hours_known", "opening_hours_locked", "source_kind")
    search_fields = ("name", "address", "source_id")
    readonly_fields = (*SOURCE_READONLY, "location_method", "facility_verified_at", "hours_known", "weekly_hours")

    @admin.display(description="Weekly hours as read")
    def weekly_hours(self, space):
        # The periods the open-now filter uses, so an administrator can check the hours were read correctly.
        periods = ", ".join(str(period) for period in space.opening_periods.all())
        return periods or ("Closed every day" if space.hours_known else "Unknown")

    def get_readonly_fields(self, request, obj=None):
        # Same rule as the API. The next import would silently overwrite these edits.
        if obj is not None and obj.is_imported:
            return (*self.readonly_fields, *SOURCE_OWNED_FIELDS)
        return self.readonly_fields

    def save_model(self, request, obj, form, change):
        facility_edits = any(field in form.changed_data for field in FACILITY_FIELDS)
        if facility_edits or (obj.facility_import_locked and "facility_import_locked" in form.changed_data):
            obj.facility_import_locked = True
            obj.facility_verified_at = timezone.now()
        elif not obj.facility_import_locked:
            obj.facility_verified_at = None
        super().save_model(request, obj, form, change)


@admin.register(AdministrativeArea)
class AdministrativeAreaAdmin(GISModelAdmin):
    list_display = ("name", "source_dataset", "source_id")
    search_fields = ("name", "source_id")
    readonly_fields = SOURCE_READONLY


@admin.register(SyncRun)
class SyncRunAdmin(admin.ModelAdmin):
    """
    A read-only history of syncs. Runs are created only by the import commands, so
    nothing here can be added, edited or deleted. Superusers also see a "Refresh now"
    button, which starts a live sync in the background.
    """
    change_list_template = "admin/spaces/syncrun/change_list.html"
    list_display = ("dataset", "mode", "status", "started_at", "finished_at", "result")
    list_filter = ("dataset", "mode", "status")
    readonly_fields = ("dataset", "mode", "status", "started_at", "finished_at", "source_url",
                       "content_sha256", "counts", "error")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(description="Result")
    def result(self, run):
        if run.status == SyncRun.Status.FAILED:
            return run.error[:120]
        counts = run.counts
        return ", ".join(f"{counts.get(key, 0)} {key}" for key in ("created", "updated", "unchanged", "rejected"))

    def get_urls(self):
        # admin_view checks the user is logged in as staff and applies CSRF protection.
        refresh = path("refresh/", self.admin_site.admin_view(self.refresh_view), name="spaces_syncrun_refresh")
        return [refresh, *super().get_urls()]

    def changelist_view(self, request, extra_context=None):
        extra_context = {**(extra_context or {}), "can_refresh": request.user.is_superuser}
        return super().changelist_view(request, extra_context)

    @staticmethod
    @require_POST
    def refresh_view(request):
        # Only superusers, because a sync changes every imported record.
        if not request.user.is_superuser:
            raise PermissionDenied
        if start_background_sync():
            messages.success(request, "A live sync has started. Reload this page in a minute or two to see the result.")
        else:
            messages.warning(request, "A sync is already running. Its result will appear here when it finishes.")
        return redirect(reverse("admin:spaces_syncrun_changelist"))

