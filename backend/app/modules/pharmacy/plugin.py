"""Registration of the pharmacy module (Hausapotheke)."""

from __future__ import annotations

from app.modules.medcommon import models as medcommon_models
from app.modules.pharmacy import models
from app.modules.pharmacy.api import router
from app.modules.pharmacy.capture import PackagePhotoSchema
from app.modules.pharmacy.providers import (
    PharmacyReminders,
    PharmacySearch,
    PharmacyThea,
    PharmacyTimeline,
    pharmacy_entity,
    pharmacy_export,
)
from app.plugins import Plugin

plugin = Plugin(
    name="pharmacy",
    router=router,
    models=[models, medcommon_models],
    entity_types=[pharmacy_entity],
    timeline_providers=[PharmacyTimeline()],
    thea_providers=[PharmacyThea()],
    capture_schemas=[PackagePhotoSchema()],
    reminder_providers=[PharmacyReminders()],
    export_providers=[pharmacy_export],
    search_providers=[PharmacySearch()],
    description="Hausapotheke: packages, package scan, expiry states, Reichweite reminders",
)
