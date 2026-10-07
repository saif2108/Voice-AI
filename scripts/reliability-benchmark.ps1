param([string]$Output = "$env:TEMP/xymphony-m4-benchmark.json")
$ErrorActionPreference = "Stop"
$env:POSTGRES_PORT = "5433"
$env:XYMPHONY_BENCHMARK_OUTPUT = $Output
uv run --no-sync pytest tests/integration/test_reliability_benchmark.py -q -s
if ($LASTEXITCODE -ne 0) { throw "Benchmark failed" }
Write-Output "Measurements: $Output"
