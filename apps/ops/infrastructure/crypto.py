"""Chiffrement des sauvegardes (CdC §6) : AES via Fernet, par blocs de 1 Mo (aucun fichier entier en mémoire).
Clé : variable BACKUP_ENCRYPTION_KEY (générée par `python -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())"`), à conserver HORS du serveur."""
import struct

from cryptography.fernet import Fernet, InvalidToken

MAGIC = b'RGENC1\n'
CHUNK = 1024 * 1024


class DecryptionError(Exception):
    pass


def encrypt_file(src: str, dst: str, key: str) -> None:
    f = Fernet(key.encode() if isinstance(key, str) else key)
    with open(src, 'rb') as i, open(dst, 'wb') as o:
        o.write(MAGIC)
        while chunk := i.read(CHUNK):
            token = f.encrypt(chunk)
            o.write(struct.pack('>I', len(token)) + token)


def decrypt_file(src: str, dst: str, key: str) -> None:
    f = Fernet(key.encode() if isinstance(key, str) else key)
    with open(src, 'rb') as i, open(dst, 'wb') as o:
        if i.read(len(MAGIC)) != MAGIC:
            raise DecryptionError("Ce fichier n'est pas une sauvegarde chiffrée RISE'ING.")
        while head := i.read(4):
            (n,) = struct.unpack('>I', head)
            try:
                o.write(f.decrypt(i.read(n)))
            except InvalidToken:
                raise DecryptionError('Clé de chiffrement incorrecte ou fichier corrompu.')
