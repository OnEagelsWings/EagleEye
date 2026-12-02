<#
  EagleEye – Setup aus GitHub holen und mit dem Büro-Zertifikat signieren (ein Aufruf für alles).

  Beim ersten Mal:
    1. Erzeugt das Büro-Zertifikat auf DIESEM Rechner (Buero-Zertifikat-erstellen.ps1). Der private Schlüssel
       bleibt im Zertifikatsspeicher dieses Windows-Benutzers, ist nicht exportierbar und geht nie zu GitHub.
    2. Trägt das öffentliche Zertifikat auf diesem Rechner als vertrauenswürdig ein (Windows fragt einmal nach).
  Bei jedem Release:
    3. Lädt EagleEye-Setup-<Version>.exe und die Prüfsumme vom GitHub-Release (ohne Version: das neueste).
    4. Prüft die SHA-256-Prüfsumme, signiert mit Zeitstempel und prüft die Signatur (Setup-signieren.ps1).
  Ergebnis liegt in Dokumente\EagleEye\Setup-signiert. Für die anderen Büro-Rechner liegt dort auch
  EagleEye-Buero-Signatur.cer mit dem Fingerabdruck (Buero-Zertifikat-vertrauen.ps1 einmal je Rechner).

  Aufruf (PowerShell, normaler Benutzer; oder Doppelklick auf Buero-Signierung.bat):
    powershell -ExecutionPolicy Bypass -File Buero-Release-signieren.ps1 -Name "Detektei Mustermann"
    powershell -ExecutionPolicy Bypass -File Buero-Release-signieren.ps1 -Version 500.0.18
    powershell -ExecutionPolicy Bypass -File Buero-Release-signieren.ps1 -Setup C:\Pfad\EagleEye-Setup-500.0.18.exe
#>
param(
    [string]$Name = '',
    [string]$Version = '',
    [string]$Setup = '',
    [string]$Repo = 'OnEagelsWings/EagleEye',
    [string]$Ziel = (Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'EagleEye\Setup-signiert'),
    [string]$Zeitstempeldienst = 'http://timestamp.digicert.com'
)
$ErrorActionPreference = 'Stop'
$hier = Split-Path -Parent $MyInvocation.MyCommand.Path
New-Item -ItemType Directory -Force $Ziel | Out-Null
$cer = Join-Path $Ziel 'EagleEye-Buero-Signatur.cer'

# ---------------------------------------------------------------- 1. Zertifikat (einmalig)
function Get-BueroZertifikat {
    Get-ChildItem Cert:\CurrentUser\My -CodeSigningCert |
        Where-Object { $_.Subject -like '*EagleEye intern*' -and $_.NotAfter -gt (Get-Date) -and $_.HasPrivateKey } |
        Sort-Object NotAfter -Descending | Select-Object -First 1
}
$cert = Get-BueroZertifikat
if (-not $cert) {
    if (-not $Name) {
        $Name = Read-Host 'Noch kein Büro-Zertifikat auf diesem Rechner. Name des Büros (erscheint als Herausgeber)'
    }
    if (-not $Name.Trim()) { throw 'Ohne Büronamen wird kein Zertifikat erzeugt.' }
    & (Join-Path $hier 'Buero-Zertifikat-erstellen.ps1') -Name $Name.Trim() -Ausgabe $cer
    $cert = Get-BueroZertifikat
    if (-not $cert) { throw 'Das Büro-Zertifikat wurde nicht erzeugt.' }
} elseif (-not (Test-Path $cer)) {
    Export-Certificate -Cert $cert -FilePath $cer -Type CERT | Out-Null
}
Set-Content -Encoding utf8 (Join-Path $Ziel 'EagleEye-Buero-Signatur.Fingerabdruck.txt') @(
    "Büro-Zertifikat: $($cert.Subject)",
    "Fingerabdruck (SHA-1): $($cert.Thumbprint)",
    "Gültig bis: $($cert.NotAfter.ToString('dd.MM.yyyy'))",
    '',
    'Auf jedem anderen Büro-Rechner einmal (PowerShell als Administrator):',
    "  powershell -ExecutionPolicy Bypass -File Buero-Zertifikat-vertrauen.ps1 -Zertifikat EagleEye-Buero-Signatur.cer -Fingerabdruck $($cert.Thumbprint)"
)

# ---------------------------------------------------------------- 2. Diesem Rechner vertrauen (einmalig)
$fehlt = @('Root', 'TrustedPublisher') | Where-Object {
    $speicher = $_
    -not (@('CurrentUser', 'LocalMachine') | Where-Object { Test-Path "Cert:\$_\$speicher\$($cert.Thumbprint)" })
}
if ($fehlt) {
    Write-Host 'Trage das Büro-Zertifikat auf diesem Rechner als vertrauenswürdig ein (Windows fragt ggf. nach) …'
    & (Join-Path $hier 'Buero-Zertifikat-vertrauen.ps1') -Zertifikat $cer -Fingerabdruck $cert.Thumbprint
}

# ---------------------------------------------------------------- 3. Setup holen
if ($Setup) {
    $datei = (Resolve-Path $Setup).Path
    if (-not (Test-Path "$datei.sha256")) { throw "Prüfsummendatei fehlt: $datei.sha256" }
    $kopie = Join-Path $Ziel (Split-Path $datei -Leaf)
    if ($kopie -ne $datei) {
        Copy-Item $datei $kopie -Force
        Copy-Item "$datei.sha256" "$kopie.sha256" -Force
    }
    $datei = $kopie
} else {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    $kopf = @{ 'User-Agent' = 'EagleEye-Buero-Signierung'; 'Accept' = 'application/vnd.github+json' }
    $releases = Invoke-RestMethod -Headers $kopf -Uri "https://api.github.com/repos/$Repo/releases?per_page=20"
    $release = if ($Version) { $releases | Where-Object { $_.tag_name -eq "v$($Version.TrimStart('v'))" } | Select-Object -First 1 }
               else { $releases | Where-Object { -not $_.draft } | Select-Object -First 1 }
    if (-not $release) { throw "Kein Release $(if ($Version) { "v$Version " })auf github.com/$Repo gefunden." }
    $exe = $release.assets | Where-Object { $_.name -like 'EagleEye-Setup-*.exe' } | Select-Object -First 1
    $sum = $release.assets | Where-Object { $_.name -eq "$($exe.name).sha256" } | Select-Object -First 1
    if (-not $exe -or -not $sum) { throw "Im Release $($release.tag_name) fehlen Setup oder Prüfsumme." }
    $datei = Join-Path $Ziel $exe.name
    Write-Host "Lade $($exe.name) aus $($release.tag_name) ($([math]::Round($exe.size / 1MB)) MB) …"
    $alt = $ProgressPreference; $ProgressPreference = 'SilentlyContinue'  # sonst sehr langsam
    try {
        Invoke-WebRequest -Headers $kopf -Uri $exe.browser_download_url -OutFile $datei -UseBasicParsing
        Invoke-WebRequest -Headers $kopf -Uri $sum.browser_download_url -OutFile "$datei.sha256" -UseBasicParsing
    } finally { $ProgressPreference = $alt }
}

# ---------------------------------------------------------------- 4. Prüfen, signieren, prüfen
$vorhanden = Get-AuthenticodeSignature $datei
if ($vorhanden.SignerCertificate -and $vorhanden.SignerCertificate.Thumbprint -eq $cert.Thumbprint -and $vorhanden.Status -eq 'Valid') {
    Write-Host "Bereits mit diesem Büro-Zertifikat signiert: $datei"
} else {
    & (Join-Path $hier 'Setup-signieren.ps1') -Setup $datei -Zeitstempeldienst $Zeitstempeldienst
}
$sig = Get-AuthenticodeSignature $datei
if ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Thumbprint -ne $cert.Thumbprint) {
    throw "Signatur nicht gültig: $($sig.Status) $($sig.StatusMessage)"
}
Write-Host ''
Write-Host "Fertig. Signiertes Setup:  $datei"
Write-Host "Herausgeber:               $($cert.Subject)"
Write-Host "Für die anderen Rechner:   $cer (Fingerabdruck in EagleEye-Buero-Signatur.Fingerabdruck.txt)"
