from __future__ import annotations

from dataclasses import dataclass

from .capabilities import CapabilityModel
from .host_requirement_builder import build_host_requirements
from .host_requirements import HostRequirementModel
from .resource_flow import ResourceFlowModel, build_resource_flow
from .verification import VerificationReport, build_verification_report


@dataclass(frozen=True)
class Glyph04FeatureSet:
    capabilities: bool

    @property
    def enabled(self) -> bool:
        return self.capabilities


@dataclass(frozen=True)
class Glyph04DerivedModels:
    features: Glyph04FeatureSet
    resource_flow: ResourceFlowModel
    verification: VerificationReport
    host_requirements: HostRequirementModel


def detect_glyph04_features(
    capabilities: CapabilityModel,
) -> Glyph04FeatureSet:
    """Classify opt-in Glyph 0.4 axes without coupling them to output formats."""

    return Glyph04FeatureSet(
        capabilities=bool(
            capabilities.resources
            or capabilities.functions
            or capabilities.aggregates
            or capabilities.operations
        ),
    )


def derive_glyph04_models(
    capabilities: CapabilityModel,
) -> Glyph04DerivedModels:
    """Build each derived Glyph 0.4 model exactly once per compilation."""

    features = detect_glyph04_features(capabilities)
    if not features.enabled:
        return Glyph04DerivedModels(
            features,
            ResourceFlowModel.empty(),
            VerificationReport.empty(),
            HostRequirementModel.empty(),
        )

    resource_flow = build_resource_flow(capabilities)
    return Glyph04DerivedModels(
        features,
        resource_flow,
        build_verification_report(capabilities),
        build_host_requirements(capabilities, resource_flow),
    )
