# Installs Miga on Windows, or updates it. In PowerShell:
#
#   irm https://github.com/MardsCE/miga/releases/latest/download/install.ps1 | iex
#   $env:MIGA_AGENTS = "claude hermes"; irm https://github.com/MardsCE/miga/releases/latest/download/install.ps1 | iex     # and connects those agents (or: all)
#
# Everything goes into the folder .miga of the user (or the one in MIGA_HOME), with a Python of its own. It needs no administrator, compiles
# nothing, and touches neither the PATH nor the Python of the system. To delete it all: ~\.miga\bin\miga uninstall
& {
  $ErrorActionPreference = "Stop"
  $ProgressPreference = "SilentlyContinue"      # drawing the bar makes downloads several times slower
  $uv = "0.12.5"
  $release = if ($env:MIGA_RELEASE) { $env:MIGA_RELEASE } else { "https://github.com/MardsCE/miga/releases/latest/download" }
  $here = if ($env:MIGA_HOME) { $env:MIGA_HOME } else { Join-Path $env:USERPROFILE ".miga" }
  $tmp = Join-Path $here ("tmp." + [guid]::NewGuid().ToString("N").Substring(0, 8))
  $new = $null
  $before = @{}
  # What a program says on its error output is not a failure: only how it ends is.
  function Run($what) { $ErrorActionPreference = "Continue"; & $args[0] $args[1..99]; if ($LASTEXITCODE) { throw $what } }
  try {
    New-Item -ItemType Directory -Force $tmp | Out-Null
    # Nothing from this computer's own settings of uv or Python.
    $set = @{ MIGA_HOME = $here; UV_NO_CONFIG = "1"; UV_CACHE_DIR = "$tmp\cache"; UV_PYTHON_INSTALL_DIR = "$here\python"; UV_PYTHON_BIN_DIR = "$tmp\bin"
      UV_PYTHON_INSTALL_REGISTRY = "0"; VIRTUAL_ENV = $null; PYTHONPATH = $null; PYTHONHOME = $null }
    foreach ($k in $set.Keys) { $before[$k] = [Environment]::GetEnvironmentVariable($k); [Environment]::SetEnvironmentVariable($k, $set[$k]) }

    Write-Host "Downloading Miga..."
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest -UseBasicParsing "$release/requirements.txt" -OutFile "$tmp\requirements.txt"
    $version = (Get-Content "$tmp\requirements.txt" -TotalCount 1) -replace "^# miga ", ""
    if ($version -notmatch "^\d+(\.\d+)+") { throw "$release/requirements.txt is not what was expected" }
    # uv installs Python and the packages, and is deleted at the end.
    $cpu = if ($env:PROCESSOR_ARCHITECTURE -eq "ARM64" -or $env:PROCESSOR_ARCHITEW6432 -eq "ARM64") { "aarch64" } else { "x86_64" }
    $zip = "uv-$cpu-pc-windows-msvc.zip"
    $from = "https://github.com/astral-sh/uv/releases/download/$uv/$zip"
    Invoke-WebRequest -UseBasicParsing $from -OutFile "$tmp\$zip"
    Invoke-WebRequest -UseBasicParsing "$from.sha256" -OutFile "$tmp\$zip.sha256"
    if ((Get-FileHash "$tmp\$zip" -Algorithm SHA256).Hash -ne ((Get-Content "$tmp\$zip.sha256" -TotalCount 1) -split "\s+")[0]) { throw "uv did not arrive whole" }
    Expand-Archive "$tmp\$zip" "$tmp\uv"
    $new = "$here\app\$version-" + [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
    Run "could not install Python" "$tmp\uv\uv.exe" venv --quiet --managed-python --python 3.14 $new
    Run "could not install the packages" "$tmp\uv\uv.exe" pip install --quiet --python $new --require-hashes --only-binary ":all:" -r "$tmp\requirements.txt"

    $agents = @("$env:MIGA_AGENTS" -split "[\s,]+" | Where-Object { $_ })
    Run "Miga could not start. What was there before is still there" "$new\Scripts\python.exe" -I -m miga setup
    $new = $null        # from here on it is the one in use
    if ($agents) { Run "Miga is running, but not every agent could be connected" "$here\bin\miga.exe" connect @agents }
  } catch {
    Write-Host "x $_" -ForegroundColor Red
    $global:LASTEXITCODE = 1
  } finally {
    foreach ($k in $before.Keys) { [Environment]::SetEnvironmentVariable($k, $before[$k]) }
    Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
    if ($new -and (Test-Path $new)) { Remove-Item -Recurse -Force $new -ErrorAction SilentlyContinue }
  }
}
