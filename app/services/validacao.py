import re


def normalize_doc(value) -> str:
    return re.sub(r'\D', '', str(value or ''))


def cnpj_valid(value) -> bool:
    c = normalize_doc(value)
    if len(c) != 14 or len(set(c)) == 1:
        return False
    for size, weights in ((12, (5,4,3,2,9,8,7,6,5,4,3,2)), (13, (6,5,4,3,2,9,8,7,6,5,4,3,2))):
        n = sum(int(a)*b for a, b in zip(c[:size], weights))
        check = (n*10) % 11
        if (0 if check == 10 else check) != int(c[size]):
            return False
    return True


def cpf_valid(value) -> bool:
    c = normalize_doc(value)
    if len(c) != 11 or len(set(c)) == 1:
        return False
    for size in (9, 10):
        r = (sum(int(v) * (size + 1 - j) for j, v in enumerate(c[:size])) * 10) % 11
        if (0 if r == 10 else r) != int(c[size]):
            return False
    return True
