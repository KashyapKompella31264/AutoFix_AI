"""Test profile definitions."""

from dataclasses import dataclass


@dataclass
class TestProfile:
    """Test execution profile."""

    id: str
    name: str
    command_template: str
    description: str
    supported_frameworks: list[str]


PROFILES = {
    "pytest": TestProfile(
        id="pytest",
        name="pytest",
        command_template="python -m pytest {target} -v --tb=short",
        description="Standard pytest runner",
        supported_frameworks=["pytest"],
    ),
    "unittest": TestProfile(
        id="unittest",
        name="unittest",
        command_template="python -m unittest discover -v",
        description="Standard library unittest",
        supported_frameworks=["unittest"],
    ),
    "custom": TestProfile(
        id="custom",
        name="Custom",
        command_template="{target}",
        description="Custom test command",
        supported_frameworks=["custom"],
    ),
}


def get_profile(profile_id: str) -> TestProfile | None:
    """Get a test profile by ID."""
    return PROFILES.get(profile_id)


def list_profiles() -> list[TestProfile]:
    """List all available profiles."""
    return list(PROFILES.values())
