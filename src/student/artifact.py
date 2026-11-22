"""Initial artifact data; collection is handled by the runtime."""
from src.api import ArtifactDefinition, Position

class Artifact:
    __slots__ = ("_artifact_id", "_position", "_value")
    def __init__(self, artifact_id: str, position: Position, value: int) -> None:
        data = ArtifactDefinition(artifact_id, position, value)
        self._artifact_id, self._position, self._value = data.artifact_id, data.position, data.value
    @property
    def artifact_id(self) -> str: return self._artifact_id
    @property
    def position(self) -> Position: return self._position
    @property
    def value(self) -> int: return self._value
