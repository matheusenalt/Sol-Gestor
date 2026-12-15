from importlib import metadata
from pathlib import Path
from packaging.requirements import Requirement
from packaging.markers import default_environment
from packaging.utils import canonicalize_name

PROJECT_ROOT = Path(__file__).resolve().parents[1]
OVERRIDES = {'bcrypt': '4.3.0', 'pyotp': '2.10.0'}


def compile_lock(input_name='requirements.txt', output_name='requirements.lock'):
    root = PROJECT_ROOT / input_name
    requirements = [Requirement(line.strip()) for line in root.read_text().splitlines()
                    if line.strip() and not line.startswith('#')]
    packages = {}
    queue = list(requirements)
    while queue:
        req = queue.pop()
        name = canonicalize_name(req.name)
        if name in packages:
            continue
        try:
            dist = metadata.distribution(req.name)
            version = dist.version
        except metadata.PackageNotFoundError:
            if name not in OVERRIDES:
                raise RuntimeError(f'Dependência não instalada: {req.name}')
            version = OVERRIDES[name]
            packages[name] = version
            continue
        packages[name] = version
        extras = set(req.extras) | {''}
        for dependency in dist.requires or []:
            child = Requirement(dependency)
            if not child.marker or any(child.marker.evaluate({**default_environment(), 'extra':extra}) for extra in extras):
                queue.append(child)
    output = '# Dependências fixadas a partir do ambiente de testes.\n# Atualize com: python scripts/lock_requirements.py\n'
    output += '\n'.join(f'{name}=={version}' for name,version in sorted(packages.items()))+'\n'
    (PROJECT_ROOT/output_name).write_text(output)
    return len(packages)


if __name__ == '__main__':
    print(compile_lock(), 'pacotes fixados')
