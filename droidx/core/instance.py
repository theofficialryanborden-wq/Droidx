"""Instance model and persistent store (instances.json)."""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import asdict, dataclass, field
from typing import Optional

from droidx import paths, util

BASE_PORT = 5554  # adb console ports must be even; serial is emulator-<port>
MAX_PORT = 5682


@dataclass
class Instance:
    id: str
    name: str
    api_level: int
    tag: str  # sdk.IMAGE_TAGS key
    profile_id: str
    ram_mb: int
    cpu_cores: int
    width: int
    height: int
    density: int
    gpu_mode: str = "auto"
    disk_gb: int = 8
    adb_port: int = BASE_PORT
    first_boot_done: bool = False
    fingerprint_applied: bool = False

    @property
    def avd_name(self) -> str:
        safe = re.sub(r"[^A-Za-z0-9_.-]", "_", self.name) or "instance"
        return f"droidx_{safe}_{self.id[:8]}"

    @property
    def serial(self) -> str:
        return f"emulator-{self.adb_port}"

    @property
    def rootable(self) -> bool:
        return self.tag == "google_apis"


def new_id() -> str:
    return uuid.uuid4().hex


@dataclass
class InstanceStore:
    instances: list[Instance] = field(default_factory=list)

    @classmethod
    def load(cls) -> "InstanceStore":
        store = cls()
        if not paths.INSTANCES_FILE.exists():
            return store
        try:
            raw = json.loads(paths.INSTANCES_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            util.get_logger().error("failed to read instances.json: %s", exc)
            return store
        for item in raw.get("instances", []):
            try:
                store.instances.append(Instance(**item))
            except TypeError as exc:
                util.get_logger().error("skipping bad instance entry: %s", exc)
        return store

    def save(self) -> None:
        paths.ensure_dirs()
        data = {"instances": [asdict(inst) for inst in self.instances]}
        paths.INSTANCES_FILE.write_text(
            json.dumps(data, indent=2), encoding="utf-8"
        )

    def get(self, instance_id: str) -> Optional[Instance]:
        for inst in self.instances:
            if inst.id == instance_id:
                return inst
        return None

    def add(self, inst: Instance) -> None:
        self.instances.append(inst)
        self.save()

    def update(self, inst: Instance) -> None:
        for i, existing in enumerate(self.instances):
            if existing.id == inst.id:
                self.instances[i] = inst
                break
        else:
            self.instances.append(inst)
        self.save()

    def remove(self, instance_id: str) -> None:
        self.instances = [i for i in self.instances if i.id != instance_id]
        self.save()

    def name_taken(self, name: str, *, exclude_id: str = "") -> bool:
        return any(
            i.name.lower() == name.lower() and i.id != exclude_id
            for i in self.instances
        )

    def allocate_port(self) -> int:
        used = {inst.adb_port for inst in self.instances}
        port = BASE_PORT
        while port in used:
            port += 2
            if port > MAX_PORT:
                raise RuntimeError("No free emulator ports left (too many instances).")
        return port
