"""Official farmer-registry lookup (AgriStack Farmer Registry, Karnataka FRUITS). Owner: Darshan.

BUILT BUT SWITCHED OFF. FARMER_REGISTRY_ENABLED=0 means no outside call is ever made and no screen says "verified online".
It may be turned on only after the Department of Agriculture grants access in writing (task N3.4, docs/registry_access.md), and the
farmer's own consent step (the OTP the access terms require) must be built before verify()/fetch() are connected to a real endpoint.
"""
import logging

from ..config import settings

log = logging.getLogger("registry")


class RegistryDisabled(Exception):
    """FARMER_REGISTRY_ENABLED is 0: nothing was sent anywhere."""


def enabled() -> bool:
    return settings.farmer_registry_enabled


def _require() -> None:
    if not enabled():
        raise RegistryDisabled("the farmer registry is switched off")


async def verify(id_no: str) -> bool:
    """True when the registry knows this farmer ID. Never called while the switch is off."""
    _require()
    raise NotImplementedError("registry access has not been granted yet (N3.4): connect the approved endpoint and consent step here")


async def fetch(id_no: str) -> dict:
    """{name, village, plots: [...]} for the farmer ID, with the farmer's consent. Never called while the switch is off."""
    _require()
    raise NotImplementedError("registry access has not been granted yet (N3.4): connect the approved endpoint and consent step here")
