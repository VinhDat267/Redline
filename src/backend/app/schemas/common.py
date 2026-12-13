from pydantic import BaseModel, ConfigDict


class ReadModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


def normalize_label(value: str, *, label_name: str, max_length: int = 100) -> str:
    """Strip and validate a non-blank label within the configured character limit."""
    normalized = value.strip()
    if not normalized:
        raise ValueError(f"{label_name} is required")
    if len(normalized) > max_length:
        raise ValueError(f"{label_name} must be {max_length} characters or fewer")
    return normalized
