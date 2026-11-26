"""Exercise the PowerShell wrapper without starting Docker or touching a database."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "application.ps1"
POWERSHELL = shutil.which("pwsh") or shutil.which("powershell")
SHELLS = [path for name in ("pwsh", "powershell") if (path := shutil.which(name))]
pytestmark = pytest.mark.skipif(not POWERSHELL, reason="PowerShell is required")


def invoke(tmp_path, *, local=False, explicit=False, action="check", fail=""):
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    shutil.copyfile(SCRIPT, scripts / "application.ps1")
    (tmp_path / ".env.production").write_text("preserve-production", encoding="utf8")
    if local:
        (tmp_path / ".env.local").write_text("preserve-local", encoding="utf8")
    log = tmp_path / "calls.jsonl"
    # A function intercepts only docker. The actual wrapper and its control flow run.
    harness = r"""
$global:LASTEXITCODE = 0
$env:XYMPHONY_ENV_FILE = 'parent-value'
function global:docker {
    $args | ConvertTo-Json -Compress | Add-Content -LiteralPath 'CALLS'
    $global:LASTEXITCODE = if ('FAIL' -and $args -contains 'FAIL') { 1 } else { 0 }
    if ($args -contains '--format' -and $args -contains 'json') {
        Write-Output (
            '{"services":{"api":{"environment":' +
            '{"LOCAL_CUSTOMER_LINK_ISSUANCE_ENABLED":"false"},' +
            '"ports":[{"host_ip":"127.0.0.1"}]}}}'
        )
    }
}
try {
    & 'SCRIPT' ACTION EXPLICIT
    if ($env:XYMPHONY_ENV_FILE -ne 'parent-value') { throw 'Environment leaked' }
} catch { Write-Output $_.Exception.Message; exit 1 }
""".replace("CALLS", str(log)).replace("SCRIPT", str(scripts / "application.ps1"))
    harness = harness.replace("FAIL", fail).replace("ACTION", action)
    harness = harness.replace("EXPLICIT", "-EnvironmentFile .env.production" if explicit else "")
    result = subprocess.run(
        [POWERSHELL, "-NoProfile", "-Command", harness],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    calls = [json.loads(line) for line in log.read_text().splitlines()]
    assert (tmp_path / ".env.production").read_text() == "preserve-production"
    if local:
        assert (tmp_path / ".env.local").read_text() == "preserve-local"
    return result, calls


@pytest.mark.parametrize(
    ("local", "explicit", "selected"),
    [
        (False, False, ".env.production"),
        (True, False, ".env.local"),
        (True, True, ".env.production"),
    ],
)
def test_environment_selection_is_explicit_and_non_destructive(tmp_path, local, explicit, selected):
    result, calls = invoke(tmp_path, local=local, explicit=explicit)
    assert result.returncode == 0, result.stdout + result.stderr
    assert all(Path(call[call.index("--env-file") + 1]).name == selected for call in calls)
    assert any("run" in call and "--no-deps" in call and "--pull" in call for call in calls)
    assert not any("up" in call for call in calls)


def test_invalid_application_settings_block_service_start(tmp_path):
    result, calls = invoke(tmp_path, local=True, action="start", fail="run")
    assert result.returncode == 1
    assert "Application configuration validation failed" in result.stdout
    assert not any("up" in call for call in calls)


def test_start_validates_after_build_and_never_rebuilds_during_up(tmp_path):
    result, calls = invoke(tmp_path, local=True, action="start")
    assert result.returncode == 0, result.stdout + result.stderr
    assert [next(x for x in call if x in {"config", "build", "run", "up"}) for call in calls] == [
        "config",
        "config",
        "build",
        "run",
        "up",
    ]
    assert "--no-build" in calls[-1]


def test_stop_does_not_require_valid_application_settings_or_remove_volumes(tmp_path):
    result, calls = invoke(tmp_path, action="stop", fail="run")
    assert result.returncode == 0, result.stdout + result.stderr
    assert any("stop" in call for call in calls)
    assert not any(any(x in call for x in ("run", "up", "down", "--volumes")) for call in calls)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows native argument regression")
@pytest.mark.parametrize("shell", SHELLS, ids=lambda shell: Path(shell).name)
@pytest.mark.parametrize("valid", [True, False], ids=["valid-production", "invalid-production"])
def test_native_process_receives_intact_validation_and_preserves_checks(tmp_path, shell, valid):
    # Unlike the function mocks above, this goes through Windows' native-command
    # argument marshalling. The legacy -c implementation fails in PowerShell 5.1.
    root = tmp_path / "repository with spaces"
    scripts = root / "scripts"
    scripts.mkdir(parents=True)
    shutil.copyfile(SCRIPT, scripts / "application.ps1")
    secret = "only-for-startup-regression-tests-123456789" if valid else "withheld-secret"
    environment = root / ".env.production"
    contents = (
        "XYMPHONY_ENV=production\n"
        f"AUTH_JWT_SECRET={secret}\n"
        "DATABASE_URL=postgresql+psycopg://synthetic:synthetic@postgres:5432/synthetic\n"
        'CORS_ORIGINS=["https://dashboard.example.test"]\n'
        "VOICE_ENABLED=false\n"
        "ENABLED_LLM_PROVIDERS=[]\n"
        "DEV_ROUTES_ENABLED=false\n"
    )
    environment.write_text(contents, encoding="utf8")
    shim = root / "docker_shim.py"
    shim.write_text(
        """import json, os, subprocess, sys
from pathlib import Path
from dotenv import dotenv_values
args = sys.argv[1:]
with Path(__file__).with_name("calls.jsonl").open("a", encoding="utf8") as log:
    log.write(json.dumps(args) + "\\n")
if "config" in args and "--format" in args and "json" in args:
    print(json.dumps({"services": {"api": {
        "environment": {"LOCAL_CUSTOMER_LINK_ISSUANCE_ENABLED": "false"},
        "ports": [{"host_ip": "127.0.0.1"}],
    }}}))
    sys.exit(0)
if "run" in args:
    from xymphony_api.config import Settings
    env = os.environ.copy()
    for field in Settings.model_fields:
        env.pop(field.upper(), None)
    env.update(dotenv_values(args[args.index("--env-file") + 1]))
    code = sys.stdin.read()
    Path(__file__).with_name("validation.py").write_text(code, encoding="utf8")
    result = subprocess.run([sys.executable, *args[args.index("migrate") + 1:]],
                            input=code, text=True, env=env, check=False)
    sys.exit(result.returncode)
""",
        encoding="utf8",
    )
    (root / "docker.cmd").write_text(f'@"{sys.executable}" "{shim}" %*\r\n', encoding="utf8")
    # Only this subprocess sees the shim. No Docker, database or provider is used.
    import os

    env = os.environ.copy()
    env["PATH"] = str(root) + os.pathsep + env["PATH"]
    result = subprocess.run(
        [shell, "-NoProfile", "-File", str(scripts / "application.ps1"), "check"],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        timeout=45,
        check=False,
    )
    output = result.stdout + result.stderr
    assert "SyntaxError" not in output, output
    assert secret not in output
    assert environment.read_text() == contents
    calls = [json.loads(line) for line in (root / "calls.jsonl").read_text().splitlines()]
    run = next(call for call in calls if "run" in call)
    assert run[-2:] == ["migrate", "-"]
    code = (root / "validation.py").read_text()
    compile(code, "<configuration stdin>", "exec")
    assert 'print("Configuration invalid: "' in code
    if valid:
        assert result.returncode == 0, output
        assert "Application configuration valid (production)" in output
    else:
        assert result.returncode != 0
        assert "production requires an AUTH_JWT_SECRET of at least 32 characters" in output
        assert "Application configuration validation failed" in output
    assert not any("up" in call for call in calls)
