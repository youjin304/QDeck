"""Ephemeral, untrusted code-signing fixture for the keyboard lab. No cert store changes."""
import base64
from datetime import datetime, timedelta, timezone
import subprocess
import tempfile
from pathlib import Path
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa, utils
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID


class TestSigner:
    def __init__(self, tool):
        self.tool = tool
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "QDeck Keyboard Lab - TEST ONLY")])
        now = datetime.now(timezone.utc)
        self.cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
                     .public_key(self.key.public_key()).serial_number(x509.random_serial_number())
                     .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=7))
                     .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                     .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CODE_SIGNING]), critical=True)
                     .sign(self.key, hashes.SHA256()))

    def sign(self, target):
        if target.name.lower() not in ("qdeckkeyboard.sys", "qdeckkeyboard.cat"):
            raise ValueError("Not a QDeck lab binary")
        with tempfile.TemporaryDirectory(dir=target.parent.parent) as scratch:
            work = Path(scratch)
            public = work / "lab.cer"
            self.export(public)
            subprocess.run([self.tool, "sign", "/fd", "SHA256", "/dg", work, "/f", public, target], check=True)
            digest = base64.b64decode((work / (target.name + ".dig")).read_bytes())
            algorithm = utils.Prehashed(hashes.SHA256())
            sig = self.key.sign(digest, padding.PKCS1v15(), algorithm)
            self.cert.public_key().verify(sig, digest, padding.PKCS1v15(), algorithm)
            (work / (target.name + ".dig.signed")).write_bytes(base64.b64encode(sig))
            subprocess.run([self.tool, "sign", "/di", work, target], check=True)

    def export(self, path):
        path.write_bytes(self.cert.public_bytes(serialization.Encoding.DER))
