"""Static dependency inspection executed exclusively inside the sandbox."""

DEPENDENCY_INSPECTION = """import importlib.metadata
import json
import pathlib
import tomllib
from pip._vendor.packaging.requirements import Requirement

dependencies = []
pyproject = pathlib.Path('pyproject.toml')
if pyproject.exists():
    project = tomllib.loads(pyproject.read_text()).get('project', {})
    if 'dependencies' in project.get('dynamic', []):
        raise RuntimeError('Dynamic dependencies require a prepared sandbox image')
    dependencies.extend(project.get('dependencies', []))
requirements = pathlib.Path('requirements.txt')
if requirements.exists():
    for line in requirements.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith('#'):
            dependencies.append(line)
missing = []
for text in dependencies:
    requirement = Requirement(text)
    if requirement.url:
        raise RuntimeError('URL dependencies require a prepared sandbox image')
    if requirement.marker and not requirement.marker.evaluate():
        continue
    try:
        version = importlib.metadata.version(requirement.name)
    except importlib.metadata.PackageNotFoundError:
        version = None
    if version is None or version not in requirement.specifier:
        missing.append(str(requirement))
print(json.dumps(missing))
"""
