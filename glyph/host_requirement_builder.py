from __future__ import annotations

import hashlib
import json
import re

from .capabilities import CapabilityModel
from .host_requirements import (
    HostInvariant,
    HostOperationRequirement,
    HostPort,
    HostRequirementModel,
    HostTypeRef,
    RepresentationSlot,
)
from .resource_flow import ResourceFlowModel


def _pascal(text: str) -> str:
    parts = re.findall(r"[A-Za-z0-9]+", text)
    rendered = "".join(part[:1].upper() + part[1:] for part in parts)
    return rendered or "Value"


class _Builder:
    def __init__(
        self,
        capabilities: CapabilityModel,
        resource_flow: ResourceFlowModel,
    ):
        self.capabilities = capabilities
        self.resource_flow = resource_flow
        self._slots: dict[str, RepresentationSlot] = {}
        self.operations: list[HostOperationRequirement] = []
    def _slot(
        self,
        ty: HostTypeRef,
        world: str | None,
        origin: str,
        line: int | None,
        *,
        include_plain: bool = False,
    ) -> str | None:
        if ty.capability not in {"own", "share", "link"} and not include_plain:
            return None

        key = f"{ty.canonical_key()}@{world or '_'}"
        slot_id = "repr:" + key
        current = self._slots.get(slot_id)
        if current is not None:
            if origin not in current.origins:
                self._slots[slot_id] = RepresentationSlot(
                    current.id,
                    current.associated_type,
                    current.type,
                    current.world,
                    tuple(sorted((*current.origins, origin))),
                    current.line if current.line is not None else line,
                )
            return slot_id

        digest = hashlib.sha1(slot_id.encode("utf-8")).hexdigest()[:8]
        associated_type = (
            "Repr"
            + _pascal(ty.capability)
            + _pascal(ty.name)
            + ("" if ty.state is None else _pascal(ty.state))
            + ("" if world is None else _pascal(world))
            + digest.upper()
        )
        self._slots[slot_id] = RepresentationSlot(
            slot_id,
            associated_type,
            ty,
            world,
            (origin,),
            line,
        )
        return slot_id

    def _port(
        self,
        name: str,
        ty: HostTypeRef,
        world: str | None,
        origin: str,
        line: int | None,
        *,
        include_plain: bool = False,
    ) -> HostPort:
        representation = self._slot(
            ty,
            world,
            origin,
            line,
            include_plain=include_plain,
        )
        if representation is None:
            raise ValueError(
                f"Host port '{name}' has no representation slot for {ty.canonical_key()}"
            )
        return HostPort(name, ty, representation)

    def collect_boundary_representations(self) -> None:
        """Register only values that actually cross a Host-facing boundary."""

        for function in self.capabilities.functions:
            world = None
            for parameter in function.params:
                self._slot(
                    HostTypeRef.from_capability(parameter.type),
                    world,
                    f"function:{function.name}:param:{parameter.name}",
                    parameter.line,
                )
            self._slot(
                HostTypeRef.from_capability(function.result),
                world,
                f"function:{function.name}:result",
                function.line,
            )

    def resource_operations(self) -> None:
        counts: dict[tuple[str, str], int] = {}
        for transition in self.resource_flow.transitions:
            world = None
            count_key = (transition.function, transition.kind)
            index = counts.get(count_key, 0)
            counts[count_key] = index + 1

            inputs: tuple[HostPort, ...] = ()
            if transition.source is not None:
                inputs = (
                    self._port(
                        "source",
                        HostTypeRef.from_endpoint(transition.source),
                        world,
                        f"resource:{transition.function}:{transition.identity}:source",
                        transition.line,
                    ),
                )
            outputs = (
                self._port(
                    "target",
                    HostTypeRef.from_endpoint(transition.target),
                    world,
                    f"resource:{transition.function}:{transition.identity}:target",
                    transition.line,
                ),
            )
            preconditions = (
                f"the input represents symbolic resource identity {transition.identity}",
            )
            if transition.source is not None:
                preconditions += (
                    f"the input state is {transition.source.state}",
                    f"the input capability is {transition.source.capability}",
                )
            postconditions = (
                f"the output represents the same symbolic identity {transition.identity}",
                f"the output state is {transition.target.state}",
                f"the output capability is {transition.target.capability}",
            )
            self.operations.append(
                HostOperationRequirement(
                    f"resource:{transition.function}:{transition.kind}:{index}",
                    f"resource_{transition.kind}",
                    transition.function,
                    None,
                    inputs,
                    outputs,
                    (("identity", transition.identity),),
                    preconditions,
                    postconditions,
                    False,
                    ("static", "trusted"),
                    transition.line,
                )
            )

    def finish(self) -> HostRequirementModel:
        slots = tuple(sorted(self._slots.values(), key=lambda item: item.id))
        associated_types = [slot.associated_type for slot in slots]
        if len(associated_types) != len(set(associated_types)):
            raise ValueError("Host representation associated type collision")
        return HostRequirementModel(slots, tuple(self.operations), _INVARIANTS)


_INVARIANTS = (
    HostInvariant(
        "HOST-REP-001",
        "Representation slots are opaque; the compiler does not choose Rc, Arc, Weak, Mutex, actor IDs, manager handles, transports, executors, or device APIs.",
    ),
    HostInvariant(
        "HOST-SHARE-001",
        "share maintains liveness, but does not grant mutation permission or direct memory access.",
    ),
    HostInvariant(
        "HOST-LINK-001",
        "link never maintains target liveness.",
    ),
    HostInvariant(
        "HOST-IDENTITY-001",
        "Resource transitions preserve the symbolic identity declared by Glyph.",
    ),
)


def build_host_requirements(
    capabilities: CapabilityModel,
    resource_flow: ResourceFlowModel,
) -> HostRequirementModel:
    if not (
        capabilities.resources
        or capabilities.functions
        or capabilities.aggregates
        or capabilities.operations
        or resource_flow.transitions
    ):
        return HostRequirementModel.empty()

    builder = _Builder(capabilities, resource_flow)
    builder.collect_boundary_representations()
    builder.resource_operations()
    return builder.finish()
