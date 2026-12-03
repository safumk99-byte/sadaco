import json

from django.contrib.auth import authenticate, login, logout
from django.http import JsonResponse
from django.utils import timezone\nfrom django.db.models import Q
from django.middleware.csrf import get_token
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST

from .models import Permission, StaffRole
from .permissions import active_staff_profile, is_founder


@ensure_csrf_cookie
@require_GET
def csrf_token(request):
    return JsonResponse({"csrfToken": get_token(request)})


@require_POST
def session_login(request):
    try:
        payload = json.loads(request.body or b"{}")
    except (TypeError, ValueError):
        return JsonResponse({"detail": "Invalid JSON request body."}, status=400)
    username = str(payload.get("username", "")).strip()
    password = payload.get("password", "")
    if not username or not isinstance(password, str) or not password:
        return JsonResponse({"detail": "Username and password are required."}, status=400)
    user = authenticate(request, username=username, password=password)
    if user is None or not user.is_active:
        return JsonResponse({"detail": "Invalid username or password."}, status=400)
    profile = active_staff_profile(user)
    if profile is None:
        return JsonResponse({"detail": "An active SADACO staff profile is required."}, status=403)
    login(request, user)
    roles = list(
        StaffRole.objects.filter(staff=profile)
        .select_related("role")
        .values_list("role__code", flat=True)
        .distinct()
    )
    return JsonResponse({
        "id": str(profile.pk),
        "username": user.get_username(),
        "display_name": profile.display_name,
        "roles": roles,
    })


@require_POST
def session_logout(request):
    logout(request)
    return JsonResponse({"detail": "Signed out."})


@require_GET
def session_me(request):
    profile = active_staff_profile(request.user)
    if profile is None:
        return JsonResponse({"detail": "Authentication required."}, status=401)
    now = timezone.now()
    assignments = StaffRole.objects.filter(
        staff=profile, valid_from__lte=now,
    ).filter(Q(valid_until__isnull=True) | Q(valid_until__gt=now)).select_related("role")
    roles = sorted(set(assignments.values_list("role__code", flat=True)))
    permissions = sorted(set(
        assignments.values_list("role__permissions__code", flat=True).exclude(
            role__permissions__code__isnull=True
        )
    ))
    if is_founder(profile):
        permissions = sorted(set(permissions) | set(
            Permission.objects.values_list("code", flat=True)
        ))
    return JsonResponse({
        "id": str(profile.pk),
        "username": request.user.get_username(),
        "display_name": profile.display_name,
        "roles": roles,
        "permissions": permissions,
        "is_founder": is_founder(profile),
    })
