"""
licensing/services/licensing_service.py

Core service layer for license management.

Features:
    - License validation (key, expiry, seat limits)
    - Activation management (activate, deactivate, heartbeat)
    - Feature entitlement checking
    - Offline activation (signed payloads)
    - Usage telemetry collection and enforcement
    - Audit logging for all actions
    - Trial license creation
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import secrets
from datetime import timedelta
from typing import Optional, Dict, Any, List, Tuple
from uuid import UUID

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError, PermissionDenied, NotFound

from licensing.models import (
    Product,
    License,
    LicenseActivation,
    LicenseUsage,
    LicenseAuditLog,
    LicenseStatus,
    LicenseType,
    ActivationStatus,
    FeatureKey,
    generate_license_key,
    generate_license_secret,
    create_trial_license,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
HEARTBEAT_TIMEOUT_HOURS = getattr(settings, "LICENSE_HEARTBEAT_TIMEOUT_HOURS", 24)
OFFLINE_SIGNING_KEY = getattr(settings, "LICENSE_OFFLINE_SIGNING_KEY", None)  # Base64 encoded private key


# ---------------------------------------------------------------------------
# Helper: Audit logging
# ---------------------------------------------------------------------------
def _log_audit(
    license: License,
    action: str,
    message: str,
    old_value: Optional[Dict] = None,
    new_value: Optional[Dict] = None,
    activation: Optional[LicenseActivation] = None,
    actor = None,
    actor_type: str = "system",
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> None:
    """Create an audit log entry."""
    LicenseAuditLog.objects.create(
        license=license,
        activation=activation,
        action=action,
        message=message,
        old_value=old_value,
        new_value=new_value,
        actor=actor,
        actor_type=actor_type,
        ip_address=ip_address,
        user_agent=user_agent,
    )


# ---------------------------------------------------------------------------
# License CRUD
# ---------------------------------------------------------------------------
@transaction.atomic
def create_license(
    product_id: UUID,
    customer_name: str,
    customer_email: str,
    license_type: str,
    valid_from: Optional[timezone.datetime] = None,
    valid_until: Optional[timezone.datetime] = None,
    max_users: Optional[int] = None,
    max_peers: Optional[int] = None,
    max_clients: Optional[int] = None,
    max_storage_gb: Optional[int] = None,
    max_activations: Optional[int] = None,
    enabled_features: Optional[List[str]] = None,
    metadata: Optional[Dict] = None,
    actor = None,
) -> License:
    """Create a new license."""
    try:
        product = Product.objects.get(id=product_id, is_active=True)
    except Product.DoesNotExist:
        raise ValidationError({"product_id": "Product not found."})

    # Use product defaults if not provided
    max_users = max_users or product.default_max_users
    max_peers = max_peers or product.default_max_peers
    max_clients = max_clients or product.default_max_clients
    max_storage_gb = max_storage_gb or product.default_max_storage_gb
    max_activations = max_activations or product.default_max_activations

    # Validate date
    if not valid_from:
        valid_from = timezone.now()
    if license_type != LicenseType.PERPETUAL and not valid_until:
        raise ValidationError({"valid_until": "Required for subscription/trial licenses."})
    if valid_until and valid_until <= valid_from:
        raise ValidationError({"valid_until": "Must be after valid_from."})

    license = License.objects.create(
        license_key=generate_license_key(),
        license_secret=generate_license_secret(),
        customer_name=customer_name,
        customer_email=customer_email,
        product=product,
        license_type=license_type,
        valid_from=valid_from,
        valid_until=valid_until,
        max_users=max_users,
        max_peers=max_peers,
        max_clients=max_clients,
        max_storage_gb=max_storage_gb,
        max_activations=max_activations,
        enabled_features=enabled_features or [],
        metadata=metadata or {},
    )

    _log_audit(
        license=license,
        action=LicenseAuditLog.ActionType.CREATED,
        message=f"License created for {customer_name} ({customer_email})",
        new_value={
            "product": product.name,
            "license_type": license_type,
            "max_users": max_users,
            "max_activations": max_activations,
        },
        actor=actor,
        actor_type="admin" if actor else "system",
    )
    logger.info(f"License {license.license_key} created for {customer_email}")
    return license


@transaction.atomic
def update_license(
    license: License,
    actor,
    **kwargs,
) -> License:
    """Update an existing license (admin only)."""
    old_values = {k: getattr(license, k, None) for k in kwargs.keys() if hasattr(license, k)}
    for field, value in kwargs.items():
        if hasattr(license, field):
            setattr(license, field, value)
    license.save()

    _log_audit(
        license=license,
        action=LicenseAuditLog.ActionType.UPDATED,
        message="License updated.",
        old_value=old_values,
        new_value=kwargs,
        actor=actor,
        actor_type="admin",
    )
    return license


@transaction.atomic
def renew_license(
    license: License,
    valid_until: timezone.datetime,
    actor,
    notes: str = "",
) -> License:
    """Extend the license's valid_until date."""
    old_until = license.valid_until
    license.valid_until = valid_until
    license.status = LicenseStatus.ACTIVE
    license.save()

    _log_audit(
        license=license,
        action=LicenseAuditLog.ActionType.RENEWED,
        message=f"License renewed from {old_until} to {valid_until}. Notes: {notes}",
        old_value={"valid_until": old_until.isoformat() if old_until else None},
        new_value={"valid_until": valid_until.isoformat()},
        actor=actor,
        actor_type="admin",
    )
    return license


@transaction.atomic
def suspend_license(license: License, actor, reason: str = "") -> License:
    """Suspend a license (temporary)."""
    license.status = LicenseStatus.SUSPENDED
    license.save()

    _log_audit(
        license=license,
        action=LicenseAuditLog.ActionType.SUSPENDED,
        message=f"License suspended. Reason: {reason}",
        actor=actor,
        actor_type="admin",
    )
    return license


@transaction.atomic
def revoke_license(license: License, actor, reason: str = "") -> License:
    """Permanently revoke a license."""
    license.status = LicenseStatus.REVOKED
    license.save()

    # Deactivate all active activations
    license.activations.filter(status=ActivationStatus.ACTIVE).update(
        status=ActivationStatus.DEACTIVATED,
        deactivated_at=timezone.now(),
    )

    _log_audit(
        license=license,
        action=LicenseAuditLog.ActionType.REVOKED,
        message=f"License revoked. Reason: {reason}",
        actor=actor,
        actor_type="admin",
    )
    return license


# ---------------------------------------------------------------------------
# Activation management
# ---------------------------------------------------------------------------
@transaction.atomic
def activate_license(
    license_key: str,
    instance_id: str,
    hostname: str = "",
    software_version: str = "",
    ip_address: Optional[str] = None,
) -> LicenseActivation:
    """
    Activate a license for a specific server instance.
    Called by client during installation.
    """
    try:
        license = License.objects.get(license_key=license_key, deleted_at__isnull=True)
    except License.DoesNotExist:
        raise ValidationError("Invalid license key.")

    if not license.is_valid:
        raise ValidationError("License is not active or has expired.")

    # Check activation limit
    active_count = license.activations.filter(status=ActivationStatus.ACTIVE).count()
    if active_count >= license.max_activations:
        raise ValidationError(f"Maximum activations reached ({license.max_activations}).")

    # Check if already activated for this instance
    existing = license.activations.filter(instance_id=instance_id).first()
    if existing:
        if existing.status == ActivationStatus.ACTIVE:
            # Already active – return existing
            existing.last_seen_at = timezone.now()
            existing.save(update_fields=["last_seen_at"])
            return existing
        else:
            # Reactivate
            existing.status = ActivationStatus.ACTIVE
            existing.deactivated_at = None
            existing.last_seen_at = timezone.now()
            existing.save()
            _log_audit(
                license=license,
                action=LicenseAuditLog.ActionType.ACTIVATED,
                message=f"Reactivated instance {instance_id}",
                activation=existing,
                actor_type="api",
            )
            return existing

    activation = LicenseActivation.objects.create(
        license=license,
        activation_code=secrets.token_urlsafe(32),
        instance_id=instance_id,
        hostname=hostname,
        software_version=software_version,
        ip_address=ip_address,
        status=ActivationStatus.ACTIVE,
        activated_at=timezone.now(),
        last_seen_at=timezone.now(),
    )

    _log_audit(
        license=license,
        action=LicenseAuditLog.ActionType.ACTIVATED,
        message=f"New activation for instance {instance_id}",
        activation=activation,
        actor_type="api",
    )
    return activation


@transaction.atomic
def deactivate_license(instance_id: str) -> LicenseActivation:
    """
    Deactivate a license instance (called by client on shutdown/uninstall).
    """
    try:
        activation = LicenseActivation.objects.get(
            instance_id=instance_id,
            status=ActivationStatus.ACTIVE,
        )
    except LicenseActivation.DoesNotExist:
        raise ValidationError("No active activation found for this instance.")

    activation.deactivate()
    _log_audit(
        license=activation.license,
        action=LicenseAuditLog.ActionType.DEACTIVATED,
        message=f"Deactivated instance {instance_id}",
        activation=activation,
        actor_type="api",
    )
    return activation


def license_heartbeat(
    instance_id: str,
    current_users: Optional[int] = None,
    current_peers: Optional[int] = None,
    current_clients: Optional[int] = None,
    storage_used_gb: Optional[float] = None,
) -> LicenseActivation:
    """
    Update last_seen_at and optionally report usage.
    Called periodically by client to maintain activation validity.
    """
    try:
        activation = LicenseActivation.objects.get(
            instance_id=instance_id,
            status=ActivationStatus.ACTIVE,
        )
    except LicenseActivation.DoesNotExist:
        raise ValidationError("No active activation found for this instance.")

    activation.last_seen_at = timezone.now()
    activation.save(update_fields=["last_seen_at"])

    # Optionally record usage
    if any([current_users is not None, current_peers is not None, current_clients is not None, storage_used_gb is not None]):
        LicenseUsage.objects.create(
            activation=activation,
            current_users=current_users or 0,
            current_peers=current_peers or 0,
            current_clients=current_clients or 0,
            storage_used_gb=storage_used_gb or 0,
            reported_at=timezone.now(),
        )
        # Enforce seat limits
        _enforce_usage_limits(activation.license, current_users, current_peers, current_clients, storage_used_gb)

    return activation


def _enforce_usage_limits(license: License, users: int, peers: int, clients: int, storage_gb: float):
    """
    Check if current usage exceeds license limits. Log overage but don't block (admin notified).
    """
    overage = []
    if users > license.max_users:
        overage.append(f"users ({users}/{license.max_users})")
    if peers > license.max_peers:
        overage.append(f"peers ({peers}/{license.max_peers})")
    if clients > license.max_clients:
        overage.append(f"clients ({clients}/{license.max_clients})")
    if storage_gb > license.max_storage_gb:
        overage.append(f"storage ({storage_gb}GB/{license.max_storage_gb}GB)")

    if overage:
        _log_audit(
            license=license,
            action=LicenseAuditLog.ActionType.USAGE_OVERAGE,
            message=f"License limit exceeded: {', '.join(overage)}",
            actor_type="system",
        )
        logger.warning(f"License {license.license_key} overage: {', '.join(overage)}")


# ---------------------------------------------------------------------------
# License validation (for middleware/auth)
# ---------------------------------------------------------------------------
def validate_license(license_key: str) -> Tuple[bool, Optional[License], Optional[str]]:
    """
    Validate a license key and return (is_valid, license, error_message).
    Used by API middleware or decorator.
    """
    try:
        license = License.objects.get(license_key=license_key, deleted_at__isnull=True)
    except License.DoesNotExist:
        return False, None, "Invalid license key."

    if not license.is_valid:
        if license.status == LicenseStatus.EXPIRED:
            return False, license, "License has expired."
        if license.status == LicenseStatus.SUSPENDED:
            return False, license, "License is suspended."
        if license.status == LicenseStatus.REVOKED:
            return False, license, "License has been revoked."
        return False, license, "License is not active."

    return True, license, None


def check_feature_enabled(license: License, feature_key: str) -> bool:
    """
    Check if a specific feature is enabled for this license.
    """
    return feature_key in license.enabled_features


def get_license_limits(license: License) -> Dict[str, int]:
    """
    Return all limits for a license.
    """
    return {
        "max_users": license.max_users,
        "max_peers": license.max_peers,
        "max_clients": license.max_clients,
        "max_storage_gb": license.max_storage_gb,
        "max_activations": license.max_activations,
    }


# ---------------------------------------------------------------------------
# Offline activation (air‑gapped environments)
# ---------------------------------------------------------------------------
def generate_offline_activation_request(license_key: str, machine_fingerprint: str) -> Dict[str, Any]:
    """
    Generate an offline activation request payload (client side).
    Returns a request ID and the data to send to the licensing server.
    """
    # In production, we'd create a pending activation record and return a signed challenge.
    # Simplified version:
    request_id = secrets.token_hex(16)
    payload = {
        "request_id": request_id,
        "license_key": license_key,
        "machine_fingerprint": machine_fingerprint,
        "timestamp": timezone.now().isoformat(),
    }
    return payload


def process_offline_activation(request_payload: Dict[str, Any], actor=None) -> Dict[str, Any]:
    """
    Process an offline activation request (server side).
    Returns a signed license file.
    """
    license_key = request_payload.get("license_key")
    machine_fingerprint = request_payload.get("machine_fingerprint")

    is_valid, license, error = validate_license(license_key)
    if not is_valid:
        raise ValidationError(error)

    # Create activation (pending until the signed payload is installed)
    activation = LicenseActivation.objects.create(
        license=license,
        activation_code=secrets.token_urlsafe(32),
        instance_id=machine_fingerprint,
        status=ActivationStatus.ACTIVE,  # or PENDING if you want 2-step
        activated_at=timezone.now(),
        last_seen_at=timezone.now(),
    )

    # Generate signed payload (signature over license info + machine fingerprint)
    payload_data = {
        "activation_code": str(activation.id),
        "license_key": license.license_key,
        "customer_name": license.customer_name,
        "valid_until": license.valid_until.isoformat() if license.valid_until else None,
        "license_type": license.license_type,
        "max_users": license.max_users,
        "max_peers": license.max_peers,
        "max_clients": license.max_clients,
        "enabled_features": license.enabled_features,
        "machine_fingerprint": machine_fingerprint,
        "issued_at": timezone.now().isoformat(),
    }
    payload_json = json.dumps(payload_data)

    if OFFLINE_SIGNING_KEY:
        # In production, sign with private key
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import padding
        private_key = serialization.load_pem_private_key(OFFLINE_SIGNING_KEY.encode(), password=None)
        signature = private_key.sign(
            payload_json.encode(),
            padding.PKCS1v15(),
            hashes.SHA256(),
        )
        signed_payload = base64.b64encode(payload_json.encode() + b"||" + signature).decode()
    else:
        # Unsigned for dev (not for production)
        signed_payload = base64.b64encode(payload_json.encode()).decode()

    _log_audit(
        license=license,
        action=LicenseAuditLog.ActionType.ACTIVATED,
        message=f"Offline activation for fingerprint {machine_fingerprint[:12]}...",
        activation=activation,
        actor=actor,
        actor_type="admin" if actor else "api",
    )

    return {
        "activation_code": activation.id,
        "signed_payload": signed_payload,
        "expires_at": (timezone.now() + timedelta(days=30)).isoformat(),
    }


# ---------------------------------------------------------------------------
# Dashboard summary (admin)
# ---------------------------------------------------------------------------
def get_license_dashboard_summary() -> Dict[str, Any]:
    """Aggregated stats for license management admin dashboard."""
    now = timezone.now()
    total_licenses = License.objects.filter(deleted_at__isnull=True).count()
    active_licenses = License.objects.filter(
        deleted_at__isnull=True,
        status=LicenseStatus.ACTIVE,
    ).exclude(
        Q(license_type=LicenseType.SUBSCRIPTION, valid_until__lt=now)
        | Q(license_type=LicenseType.TRIAL, valid_until__lt=now)
    ).count()
    expired_licenses = License.objects.filter(
        deleted_at__isnull=True,
        status=LicenseStatus.ACTIVE,
        valid_until__lt=now,
    ).exclude(license_type=LicenseType.PERPETUAL).count()
    expiring_soon = License.objects.filter(
        deleted_at__isnull=True,
        status=LicenseStatus.ACTIVE,
        valid_until__gt=now,
        valid_until__lte=now + timedelta(days=30),
    ).exclude(license_type=LicenseType.PERPETUAL).count()
    total_activations = LicenseActivation.objects.filter(status=ActivationStatus.ACTIVE).count()
    total_usage_reports = LicenseUsage.objects.count()
    recent_licenses = License.objects.filter(deleted_at__isnull=True).order_by("-created_at")[:5]

    return {
        "total_licenses": total_licenses,
        "active_licenses": active_licenses,
        "expired_licenses": expired_licenses,
        "expiring_soon": expiring_soon,
        "total_activations": total_activations,
        "total_usage_reports": total_usage_reports,
        "recent_licenses": [{"license_key": l.license_key, "customer_name": l.customer_name, "created_at": l.created_at} for l in recent_licenses],
    }