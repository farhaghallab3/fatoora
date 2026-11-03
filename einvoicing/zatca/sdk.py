"""Helpers around ZATCA's Java SDK (the `fatoora` CLI): locate it, run it, find its sample XMLs.

SDK layouts differ between versions:
- newer SDKs ship signed sample documents in ``Data/Samples``;
- SDK 3.0.x (zatca-einvoice-sdk-203) has no samples; ``Data/Input`` only holds CSR property files.
Samples are therefore discovered recursively in every candidate folder instead of by fixed paths.

The CLI reads two environment variables that ZATCA's ``install.bat`` / ``install.sh`` set permanently
(SDK_CONFIG -> Configuration/config.json, FATOORA_HOME -> Apps/). We set them per process instead and
write a throw-away config.json with the absolute paths of this installation, so nothing outside the
project has to be modified.
"""
import glob
import json
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings

SAMPLE_FOLDERS = ("Samples", "Input")  # under <sdk>/Data
JAVA_CANDIDATES = (
    r"C:\Program Files\Eclipse Adoptium\jdk-11*\bin",
    r"C:\Program Files\Java\jdk-1[1-4]*\bin",
    "/usr/lib/jvm/*11*/bin",
    "/usr/lib/jvm/*1[1-4]*/bin",
)


class SDKError(RuntimeError):
    pass


@dataclass
class SDKResult:
    returncode: int
    stdout: str
    stderr: str

    @property
    def output(self) -> str:
        return (self.stdout + ("\n" + self.stderr if self.stderr.strip() else "")).strip()


def sdk_path() -> Path:
    return Path(settings.ZATCA_SDK_PATH)


def find_fatoora(sdk: Path | None = None) -> str | None:
    sdk = sdk or sdk_path()
    names = ("fatoora.bat", "fatoora") if os.name == "nt" else ("fatoora", "fatoora.bat")
    for name in names:
        candidate = sdk / "Apps" / name
        if candidate.is_file():
            return str(candidate)
    return shutil.which("fatoora")


def find_java_dir() -> str | None:
    """Folder containing java, or None when java is already on the PATH (or missing)."""
    if shutil.which("java"):
        return None
    java_home = os.environ.get("JAVA_HOME")
    if java_home and (Path(java_home) / "bin").is_dir():
        return str(Path(java_home) / "bin")
    for pattern in JAVA_CANDIDATES:
        matches = sorted(glob.glob(pattern))
        if matches:
            return matches[-1]
    return None


def sample_xmls(sdk: Path | None = None) -> list[Path]:
    """Every XML below Data/Samples and Data/Input, recursively (either layout)."""
    sdk = sdk or sdk_path()
    found = []
    for folder in SAMPLE_FOLDERS:
        root = sdk / "Data" / folder
        if root.is_dir():
            found.extend(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() == ".xml")
    return sorted(set(found))


def _config(sdk: Path, pih_path: str | None = None) -> dict:
    def at(*parts):
        return str(sdk.joinpath(*parts))

    return {
        "xsdPath": at("Data", "Schemas", "xsds", "UBL2.1", "xsd", "maindoc", "UBL-Invoice-2.1.xsd"),
        "enSchematron": at("Data", "Rules", "schematrons", "CEN-EN16931-UBL.xsl"),
        "zatcaSchematron": at("Data", "Rules", "schematrons", "20210819_ZATCA_E-invoice_Validation_Rules.xsl"),
        "certPath": at("Data", "Certificates", "cert.pem"),
        "privateKeyPath": at("Data", "Certificates", "ec-secp256k1-priv-key.pem"),
        "pihPath": pih_path or at("Data", "PIH", "pih.txt"),
        "certPassword": "123456789",
        "inputPath": at("Data", "Input"),
        "usagePathFile": at("Configuration", "usage.txt"),
    }


def run_fatoora(
    *args: str, timeout: int = 180, cwd: str | None = None, sdk: Path | None = None, pih: str | None = None
) -> SDKResult:
    """Run `fatoora <args>`. Raises SDKError if the SDK or Java cannot be found.

    The SDK's PIH check compares a document's PIH with the single value in Data/PIH/pih.txt (the previous
    hash of ITS chain). Pass `pih` (the document's previous-invoice hash) to check against that value
    instead, via a throw-away file; the SDK folder is never modified."""
    sdk = sdk or sdk_path()
    fatoora = find_fatoora(sdk)
    if fatoora is None:
        raise SDKError(
            "The ZATCA SDK was not found. Unzip it into ZATCA_SDK_PATH (see README, Local validation); "
            "on Windows rename Apps/fatoora.ba_ to fatoora.bat and Apps/jq.ex_ to jq.exe."
        )
    env = os.environ.copy()
    java_dir = find_java_dir()
    if java_dir:
        env["PATH"] = java_dir + os.pathsep + env["PATH"]
    if shutil.which("java", path=env["PATH"]) is None:
        raise SDKError("Java is not installed or not on the PATH (the ZATCA SDK needs Java 11 to 14).")
    apps = str(sdk / "Apps")
    env["PATH"] = apps + os.pathsep + env["PATH"]  # jq lives next to the script
    env["FATOORA_HOME"] = apps + os.sep

    with tempfile.TemporaryDirectory() as folder:
        config = Path(folder) / "config.json"
        pih_file = None
        if pih is not None:
            pih_file = Path(folder) / "pih.txt"
            pih_file.write_text(pih, encoding="utf-8")
        config.write_text(json.dumps(_config(sdk, str(pih_file) if pih_file else None)), encoding="utf-8")
        env["SDK_CONFIG"] = str(config)
        try:
            completed = subprocess.run(
                [fatoora, *args],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                cwd=cwd or folder,
                env=env,
            )
        except subprocess.TimeoutExpired:
            raise SDKError(f"fatoora did not finish within {timeout}s.") from None
    return SDKResult(completed.returncode, completed.stdout, completed.stderr)


def generate_hash(xml_path: str | Path) -> str:
    """`fatoora -generateHash -invoice <file>`: the SDK's own invoice hash (base64)."""
    result = run_fatoora("-generateHash", "-invoice", str(xml_path))
    for line in reversed(result.stdout.splitlines()):
        candidate = line.split("=", 1)[-1].strip() if "=" in line else line.strip()
        if candidate and " " not in candidate and candidate.endswith("="):
            return candidate
    raise SDKError(f"Could not read a hash from the SDK output:\n{result.output}")
