"""Reconnaissance du type réel d'un fichier par ses premiers octets (jamais par l'extension ni le Content-Type client)."""

ALLOWED = {
    'image/jpeg': ('.jpg', '.jpeg'), 'image/png': ('.png',), 'image/webp': ('.webp',), 'image/heic': ('.heic', '.heif'), 'application/pdf': ('.pdf',),
}


def sniff(head: bytes) -> str | None:
    if head.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg'
    if head.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png'
    if head[:4] == b'RIFF' and head[8:12] == b'WEBP':
        return 'image/webp'
    if head[4:8] == b'ftyp' and head[8:12] in (b'heic', b'heix', b'mif1', b'msf1', b'heim', b'heis'):
        return 'image/heic'
    if head.startswith(b'%PDF-'):
        return 'application/pdf'
    return None


def extension_for(mime: str) -> str:
    return ALLOWED[mime][0]
