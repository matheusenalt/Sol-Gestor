from dataclasses import dataclass
from app.core.config import get_settings


@dataclass(frozen=True)
class Plano:
    nome: str
    limite_meis: int
    preco_centavos: int | None


def planos() -> dict[str, Plano]:
    pro = get_settings().pro_100_preco_centavos
    return {
        'Starter 20': Plano('Starter 20', 20, 1100),
        'Pro 100': Plano('Pro 100', 100, pro),
        'Scale 500': Plano('Scale 500', 500, 2200),
    }


PLANOS = planos()
