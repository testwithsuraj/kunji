"""The release workflow must attest and sign what it publishes (issue #219)."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
RELEASE = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")


def _job(name: str) -> str:
    match = re.search(rf"^  {re.escape(name)}:\n(.*?)(?=^  \S|\Z)", RELEASE, re.S | re.M)
    assert match, f"job {name} not found"
    return match.group(1)


def _permissions(name: str) -> dict[str, str]:
    """The job's own `permissions:` mapping (not text elsewhere in the job)."""
    match = re.search(r"^    permissions:\n((?:      \S.*\n)+)", _job(name), re.M)
    if not match:
        return {}
    pairs = (line.split(":", 1) for line in match.group(1).splitlines())
    return {key.strip(): value.strip() for key, value in pairs}


def test_attest_action_pinned_to_commit_sha():
    uses = re.findall(
        r"uses: (actions/attest-build-provenance|sigstore/cosign-installer)@(\S+)", RELEASE
    )
    assert {name for name, _ in uses} == {
        "actions/attest-build-provenance",
        "sigstore/cosign-installer",
    }
    for _, ref in uses:
        assert re.fullmatch(r"[0-9a-f]{40}", ref), ref


def test_release_files_are_attested_and_checksums_signed():
    job = _job("github-release")
    assert "actions/attest-build-provenance@" in job
    assert "subject-path: release/*" in job
    assert "cosign sign-blob" in job
    assert "SHA256SUMS.txt.sigstore.json" in job
    # Attestation must cover SHA256SUMS.txt, so it runs after the checksums are written.
    assert job.index("sha256sum") < job.index("attest-build-provenance")


def test_oidc_permissions_only_on_jobs_that_need_them():
    top = RELEASE.split("\njobs:")[0]
    assert "id-token:" not in top
    assert "attestations:" not in top
    assert _permissions("github-release") == {
        "contents": "write",
        "id-token": "write",
        "attestations": "write",
    }
    assert _permissions("publish-pypi") == {"id-token": "write"}
    for name in ("verify", "dist", "binaries", "binaries-macos"):
        perms = _permissions(name)
        assert "id-token" not in perms
        assert "attestations" not in perms


def test_pypi_publish_keeps_attestations_on():
    assert "attestations: true" in _job("publish-pypi")


def test_no_duplicate_keys_in_github_release_job():
    job = _job("github-release")
    assert len(re.findall(r"^    needs:", job, re.M)) == 1


def test_docs_explain_verification():
    # --repo only pins the repository; --signer-workflow pins release.yml, as the text promises.
    signer = "--signer-workflow testwithsuraj/kunji/.github/workflows/release.yml"
    cmd = "gh attestation verify kunji-linux-x64 --repo testwithsuraj/kunji"
    assert f"{cmd} \\\n  {signer}" in (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    page = ROOT / "docs-site/src/content/docs/getting-started/installation.mdx"
    assert signer in page.read_text(encoding="utf-8")


@pytest.mark.skipif(shutil.which("sh") is None, reason="needs sh")
def test_install_sh_parses_and_mentions_attestations():
    path = ROOT / "install.sh"
    subprocess.run(["sh", "-n", str(path)], check=True)
    text = path.read_text(encoding="utf-8")
    assert "gh attestation verify" in text
    assert "never needs gh" in text
    ps1 = (ROOT / "install.ps1").read_text(encoding="utf-8")
    assert "gh attestation verify" in ps1
