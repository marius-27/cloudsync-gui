"""rclone's encrypted configuration format, read and written in memory.

rclone (``fs/config/crypt.go``, format "V0", unchanged since 2016) stores
an encrypted configuration as::

    # Encrypted rclone configuration File

    RCLONE_ENCRYPT_V0:
    <base64 of: 24-byte nonce + NaCl secretbox of the plain configuration>

with the key SHA-256("[" + password + "][rclone-config]"). Doing this here,
instead of through ``rclone config`` commands, means the token never passes
through a command line (readable by every user in /proc) and the plain
configuration never touches the disk. Compatibility in both directions was
verified with rclone v1.76.0.
"""

import base64
import binascii
import hashlib

from nacl.exceptions import CryptoError
from nacl.secret import SecretBox
from nacl.utils import random

from cloudsync_gui.domain.models import Secret

ENCRYPTED_MARKER = "RCLONE_ENCRYPT_V0:"
HEADER = "# Encrypted rclone configuration File\n\n"
NONCE_SIZE = SecretBox.NONCE_SIZE


class ConfigDecryptionError(ValueError):
    """The configuration could not be decrypted: wrong password or damaged."""


def is_encrypted(text: str) -> bool:
    """Whether ``text`` is an encrypted rclone configuration."""
    return ENCRYPTED_MARKER in text


def _box(password: Secret) -> SecretBox:
    key = hashlib.sha256(f"[{password.reveal()}][rclone-config]".encode()).digest()
    return SecretBox(key)


def encrypt_config(plain: str, password: Secret) -> str:
    """The file contents rclone expects for ``plain`` under ``password``."""
    nonce = random(NONCE_SIZE)
    sealed = _box(password).encrypt(plain.encode(), nonce).ciphertext
    encoded = base64.b64encode(nonce + sealed).decode()
    return f"{HEADER}{ENCRYPTED_MARKER}\n{encoded}\n"


def decrypt_config(text: str, password: Secret) -> str:
    """The plain configuration inside an encrypted file.

    Raises:
        ConfigDecryptionError: Not encrypted, damaged, or the wrong password.
    """
    if not is_encrypted(text):
        raise ConfigDecryptionError("The configuration is not encrypted")
    body = "".join(text.split(ENCRYPTED_MARKER, 1)[1].split())
    try:
        box = base64.b64decode(body, validate=True)
    except (binascii.Error, ValueError) as error:
        raise ConfigDecryptionError("The encrypted configuration is damaged") from error
    if len(box) <= NONCE_SIZE:
        raise ConfigDecryptionError("The encrypted configuration is damaged")
    try:
        plain = _box(password).decrypt(box[NONCE_SIZE:], box[:NONCE_SIZE])
    except CryptoError as error:
        raise ConfigDecryptionError(
            "The configuration could not be decrypted (wrong password or damaged)"
        ) from error
    return plain.decode()
