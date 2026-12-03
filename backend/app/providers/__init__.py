"""Debater factory. The runtime depends only on the Debater protocol, so the model vendor is swappable."""

from ..config import Settings
from .base import Debater
from .fixture import FixtureDebater


def build_debater(settings: Settings) -> Debater:
    if settings.provider == "azure":
        from .azure_openai import AzureOpenAIDebater

        return AzureOpenAIDebater(
            endpoint=settings.azure_endpoint,
            deployment=settings.azure_chat_deployment,
            api_version=settings.azure_api_version,
            api_key=settings.azure_api_key,
        )
    return FixtureDebater(fault_injection=settings.fault_injection)
