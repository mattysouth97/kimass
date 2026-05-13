"""Integration test fixtures for the RFP→HWPX pipeline.

Builds binary fixture files lazily at test collection time so the repo
doesn't store raw binaries in source control.
"""

import io
import zipfile
from pathlib import Path

import pytest

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def _build_valid_minimal_hwpx() -> bytes:
    """Construct a minimal but validator-passing HWPX ZIP.

    Requirements from hwpx_runner._validate_hwpx_output:
    - First 4 bytes: PK\\x03\\x04 (ZIP magic — guaranteed by zipfile)
    - First ZIP entry filename: 'mimetype'
    - mimetype content: b'application/hwp+zip'
    - Total file size > 4096 bytes (padded with dummy content)
    """
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w") as zf:
        # mimetype MUST be the first entry and MUST be stored (uncompressed)
        info = zipfile.ZipInfo("mimetype")
        info.compress_type = zipfile.ZIP_STORED
        zf.writestr(info, "application/hwp+zip")

        # Pad to exceed 4096-byte threshold
        padding = b"X" * 5000
        zf.writestr("Contents/content.hpf", padding.decode("latin-1"))

    data = buf.getvalue()
    assert data[:4] == b"PK\x03\x04", "ZIP magic not present"
    assert len(data) > 4096, f"fixture too small: {len(data)} bytes"
    return data


def _build_corrupt_hwpx() -> bytes:
    """Return 256 zero bytes — intentionally NOT a valid ZIP."""
    return b"\x00" * 256


def pytest_configure(config) -> None:
    """Write binary fixtures to disk once at session start."""
    FIXTURES_DIR.mkdir(parents=True, exist_ok=True)

    valid_path = FIXTURES_DIR / "valid_minimal.hwpx"
    if not valid_path.exists():
        valid_path.write_bytes(_build_valid_minimal_hwpx())

    corrupt_path = FIXTURES_DIR / "corrupt_hwpx.bin"
    if not corrupt_path.exists():
        corrupt_path.write_bytes(_build_corrupt_hwpx())


@pytest.fixture(scope="session")
def valid_hwpx_bytes() -> bytes:
    return _build_valid_minimal_hwpx()


@pytest.fixture(scope="session")
def sample_rfp_text() -> str:
    return (FIXTURES_DIR / "sample_rfp.txt").read_text(encoding="utf-8")
