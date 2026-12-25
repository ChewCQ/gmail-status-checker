param(
    [switch]$ConfirmDownload,
    [string]$PythonVersion = "3.13.5",
    [string]$PythonEmbedZipPath = ""
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$DistDir = Join-Path $ProjectRoot "dist"
$ZipPath = Join-Path $DistDir "Gmail-Status-Checker.zip"
$BuildRoot = Join-Path $ProjectRoot "build_share_tmp"
$PackageRoot = Join-Path $BuildRoot "Gmail-Status-Checker"
$PythonDir = Join-Path $PackageRoot "python"
$LibDir = Join-Path $PackageRoot "lib"
$AppDir = Join-Path $PackageRoot "app"
$EmbedZipUrl = "https://www.python.org/ftp/python/$PythonVersion/python-$PythonVersion-embed-amd64.zip"

function Resolve-Python313 {
    $venvPy = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
    $candidates = @()
    if (Test-Path $venvPy) { $candidates += $venvPy }
    $candidates += "py"
    $candidates += "python"

    foreach ($cand in $candidates) {
        try {
            if ($cand -eq "py") {
                $ver = & py -3.13 -c "import sys, struct; print(str(sys.version_info[0])+'.'+str(sys.version_info[1])+'-'+str(struct.calcsize('P')*8))" 2>$null
                if ($LASTEXITCODE -eq 0 -and $ver -match "^3\.13-64$") {
                    $exe = & py -3.13 -c "import sys; print(sys.executable)"
                    return $exe.Trim()
                }
            } else {
                $ver = & $cand -c "import sys, struct; print(str(sys.version_info[0])+'.'+str(sys.version_info[1])+'-'+str(struct.calcsize('P')*8))" 2>$null
                if ($LASTEXITCODE -eq 0 -and $ver -match "^3\.13-64$") {
                    $exe = & $cand -c "import sys; print(sys.executable)"
                    return $exe.Trim()
                }
            }
        } catch {
            continue
        }
    }
    throw "Python 3.13 (64-bit) is required to build lib/ matching the embeddable package."
}

$Py313 = Resolve-Python313
Write-Host "Using Python 3.13 64-bit: $Py313"

if (-not $PythonEmbedZipPath) {
    if (-not $ConfirmDownload) {
        $reply = Read-Host "Download official Python $PythonVersion embeddable package (64-bit) from $EmbedZipUrl? [y/N]"
        if ($reply -notin @("y", "Y", "yes", "YES")) {
            throw "Download cancelled by user."
        }
    }
}

if (Test-Path $BuildRoot) {
    Remove-Item -Recurse -Force $BuildRoot
}
New-Item -ItemType Directory -Force -Path $PackageRoot, $PythonDir, $LibDir, $AppDir | Out-Null
New-Item -ItemType Directory -Force -Path $DistDir | Out-Null

$LocalEmbedZip = Join-Path $BuildRoot "python-embed.zip"
if ($PythonEmbedZipPath) {
    if (-not (Test-Path $PythonEmbedZipPath)) {
        throw "PythonEmbedZipPath not found: $PythonEmbedZipPath"
    }
    Copy-Item -Force $PythonEmbedZipPath $LocalEmbedZip
} else {
    Write-Host "Downloading $EmbedZipUrl ..."
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest -Uri $EmbedZipUrl -OutFile $LocalEmbedZip -UseBasicParsing
}

Write-Host "Extracting embeddable Python..."
Expand-Archive -Path $LocalEmbedZip -DestinationPath $PythonDir -Force
Remove-Item -Force $LocalEmbedZip

$BundledPython = Join-Path $PythonDir "python.exe"
if (-not (Test-Path $BundledPython)) {
    throw "python.exe missing from extracted embeddable package."
}

$Sig = Get-AuthenticodeSignature -FilePath $BundledPython
if ($Sig.Status -ne "Valid" -or $Sig.SignerCertificate.Subject -notmatch "Python Software Foundation") {
    throw "Signature verification failed for $BundledPython (Status=$($Sig.Status), Subject=$($Sig.SignerCertificate.Subject))."
}
Write-Host "Verified Python Software Foundation signature on python.exe."

$PthFile = Join-Path $PythonDir "python313._pth"
if (-not (Test-Path $PthFile)) {
    throw "Expected python313._pth not found at $PthFile"
}
Set-Content -Path $PthFile -Value @(
    "python313.zip"
    "."
    "..\lib"
    "..\app"
) -Encoding ASCII

Write-Host "Installing dependencies into lib/..."
& $Py313 -m pip install --no-cache-dir --upgrade --target $LibDir -r (Join-Path $ProjectRoot "requirements.txt")
if ($LASTEXITCODE -ne 0) {
    throw "pip install --target failed."
}

# Copy app files strictly
Copy-Item -Force (Join-Path $ProjectRoot "share\Start.bat") (Join-Path $PackageRoot "Start.bat")
Copy-Item -Force (Join-Path $ProjectRoot "share\READ ME FIRST.txt") (Join-Path $PackageRoot "READ ME FIRST.txt")
Copy-Item -Force (Join-Path $ProjectRoot "app.py") (Join-Path $AppDir "app.py")
Copy-Item -Force (Join-Path $ProjectRoot "checker.py") (Join-Path $AppDir "checker.py")
Copy-Item -Recurse -Force (Join-Path $ProjectRoot "templates") (Join-Path $AppDir "templates")
Copy-Item -Recurse -Force (Join-Path $ProjectRoot "static") (Join-Path $AppDir "static")

# Remove unused CLI wrapper scripts in lib\bin and any bytecode caches
$LibBin = Join-Path $LibDir "bin"
if (Test-Path $LibBin) {
    Remove-Item -Recurse -Force $LibBin
}
Get-ChildItem -Path $PackageRoot -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force
Get-ChildItem -Path $PackageRoot -Recurse -File -Filter "*.pyc" | Remove-Item -Force

# Verify bundled Python imports dependencies and app cleanly without writing bytecode
$SmokeOut = & $BundledPython -B -c "import sys, flask, waitress, app; print(sys.executable)"
if ($LASTEXITCODE -ne 0 -or -not $SmokeOut) {
    throw "Bundled Python smoke check failed."
}
if (-not $SmokeOut.Trim().StartsWith($PythonDir, [System.StringComparison]::OrdinalIgnoreCase)) {
    throw "Bundled Python executable mismatch: $SmokeOut"
}
Write-Host "Bundled Python smoke check OK: $($SmokeOut.Trim())"

# Guard against forbidden artifacts or leaked local paths/names/emails
$ForbiddenNames = @(".venv", ".env", "private_words.txt", "__pycache__", "dist")
$AllEntries = Get-ChildItem -Path $PackageRoot -Recurse -Force
foreach ($entry in $AllEntries) {
    if ($ForbiddenNames -contains $entry.Name -or $entry.Name -like "ANTIGRAVITY_BRIEF*") {
        throw "Forbidden file/folder found in package: $($entry.FullName)"
    }
}

# Enforce CRLF line endings and pure ASCII on all .bat files in the package
foreach ($batFile in ($AllEntries | Where-Object { -not $_.PSIsContainer -and $_.Extension.ToLowerInvariant() -eq ".bat" })) {
    $bytes = [System.IO.File]::ReadAllBytes($batFile.FullName)
    for ($i = 0; $i -lt $bytes.Length; $i++) {
        if ($bytes[$i] -gt 127) {
            throw "Non-ASCII byte (0x$($bytes[$i].ToString('X2'))) found in .bat file: $($batFile.FullName)"
        }
        if ($bytes[$i] -eq 10 -and ($i -eq 0 -or $bytes[$i - 1] -ne 13)) {
            throw "LF-only line ending found in .bat file: $($batFile.FullName)"
        }
    }
}

$TextExtensions = @(".py", ".txt", ".bat", ".html", ".css", ".js", ".pth", ".cfg", ".ini", ".json", ".md")
$ForbiddenRegexes = @(
    "C:\\Users\\(?!<user>)",
    [Regex]::Escape($ProjectRoot),
    "ANTIGRAVITY_BRIEF",
    "ChewCQ"
)
$PrivateWordsPath = Join-Path $ProjectRoot "private_words.txt"
if (Test-Path $PrivateWordsPath) {
    foreach ($line in (Get-Content -Path $PrivateWordsPath -Encoding UTF8)) {
        $trimmed = $line.Trim()
        if ($trimmed -and -not $trimmed.StartsWith("#")) {
            $ForbiddenRegexes += [Regex]::Escape($trimmed)
        }
    }
}
if ($env:USERNAME -and $env:USERNAME -notin @("User", "user", "Admin", "Administrator")) {
    $ForbiddenRegexes += [Regex]::Escape($env:USERNAME)
}
foreach ($entry in ($AllEntries | Where-Object { -not $_.PSIsContainer })) {
    if ($TextExtensions -contains $entry.Extension.ToLowerInvariant() -or $entry.Name -eq "RECORD") {
        $content = Get-Content -Raw -Path $entry.FullName -ErrorAction SilentlyContinue
        if ($null -eq $content) { continue }
        foreach ($rx in $ForbiddenRegexes) {
            if ($rx -and $content -match $rx) {
                throw "Forbidden pattern '$rx' found in $($entry.FullName)"
            }
        }
    }
}

if (Test-Path $ZipPath) {
    Remove-Item -Force $ZipPath
}

Add-Type -AssemblyName System.IO.Compression.FileSystem
[System.IO.Compression.ZipFile]::CreateFromDirectory($BuildRoot, $ZipPath, [System.IO.Compression.CompressionLevel]::Optimal, $false)

# Inspect final zip entries
$ZipArchive = [System.IO.Compression.ZipFile]::OpenRead($ZipPath)
try {
    foreach ($zEntry in $ZipArchive.Entries) {
        $norm = $zEntry.FullName.Replace("\", "/")
        if ($norm -match "(^|/)(\.venv|\.env|private_words\.txt|__pycache__|dist)(/|$)" -or $norm -match "ANTIGRAVITY_BRIEF") {
            throw "Forbidden entry inside zip: $norm"
        }
    }
    $EntryCount = $ZipArchive.Entries.Count
} finally {
    $ZipArchive.Dispose()
}

Remove-Item -Recurse -Force $BuildRoot
$ZipSizeMB = [Math]::Round((Get-Item $ZipPath).Length / 1MB, 2)
Write-Host "Created $ZipPath ($ZipSizeMB MB, $EntryCount entries)."
