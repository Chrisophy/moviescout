def py2_encode(s, encoding='utf-8', errors='strict'):
    return s


def py2_decode(s, encoding='utf-8', errors='strict'):
    return s.decode(encoding, errors) if isinstance(s, bytes) else s


def encode_decode(f):
    return f
