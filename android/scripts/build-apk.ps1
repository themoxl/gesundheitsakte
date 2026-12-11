<#
.SYNOPSIS
  Builds the signed release APK of the Android app (android/dist/gesundheitsakte-<version>.apk).

.DESCRIPTION
  Needs JDK 17 and the Android SDK (platform 36). Signs with android/keystore.properties and the key
  file it names. Without them the script stops: a new key means Android refuses to update an app that
  is already installed. -NeuerSchluessel creates a new key once (first build only).

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File android\scripts\build-apk.ps1
#>
param(
    [switch]$NeuerSchluessel
)

$ErrorActionPreference = 'Stop'
$android = Split-Path -Parent $PSScriptRoot
Set-Location $android

# JDK 17 (Eclipse Adoptium), unless JAVA_HOME already points to a JDK 17
if (-not ($env:JAVA_HOME -and $env:JAVA_HOME -match 'jdk-?17')) {
    $jdk = Get-ChildItem "$env:LOCALAPPDATA\Programs\Eclipse Adoptium", "$env:ProgramFiles\Eclipse Adoptium" -Directory -Filter 'jdk-17*' -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if (-not $jdk) { throw 'JDK 17 nicht gefunden. Bitte Eclipse Temurin 17 installieren oder JAVA_HOME setzen.' }
    $env:JAVA_HOME = $jdk.FullName
}
Write-Host "JDK: $env:JAVA_HOME"

# Android SDK location for Gradle
if (-not (Test-Path 'local.properties')) {
    $sdk = if ($env:ANDROID_HOME) { $env:ANDROID_HOME } else { "$env:LOCALAPPDATA\Android\Sdk" }
    if (-not (Test-Path $sdk)) { throw "Android SDK nicht gefunden ($sdk). ANDROID_HOME setzen." }
    $escaped = ($sdk -replace '\\', '/') -replace ':', '\:'
    Set-Content -Path 'local.properties' -Value "sdk.dir=$escaped" -Encoding ASCII
}

# Signing key
if (-not (Test-Path 'keystore.properties')) {
    if (-not $NeuerSchluessel) {
        throw @'
keystore.properties fehlt. Schlüssel und keystore.properties aus der Sicherung nach android\ kopieren.
Nur beim allerersten Bau: -NeuerSchluessel erzeugt einen neuen Schlüssel (installierte Apps lassen sich
damit nicht mehr aktualisieren).
'@
    }
    $bytes = New-Object byte[] 24
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $password = [Convert]::ToBase64String($bytes) -replace '[+/=]', ''
    & "$env:JAVA_HOME\bin\keytool.exe" -genkeypair -keystore release.keystore -alias gesundheitsakte `
        -keyalg RSA -keysize 4096 -validity 36500 -dname 'CN=Gesundheitsakte' `
        -storepass $password -keypass $password
    if ($LASTEXITCODE -ne 0) { throw 'keytool ist fehlgeschlagen.' }
    Set-Content -Path 'keystore.properties' -Encoding ASCII -Value @(
        'storeFile=release.keystore',
        "storePassword=$password",
        'keyAlias=gesundheitsakte',
        "keyPassword=$password"
    )
    Write-Host 'Neuer Schlüssel: release.keystore + keystore.properties. JETZT beide sicher außerhalb des Repos sichern.' -ForegroundColor Yellow
}

& .\gradlew.bat assembleRelease --console=plain
if ($LASTEXITCODE -ne 0) { throw 'Gradle-Build fehlgeschlagen.' }

$version = (Select-String -Path 'app\build.gradle.kts' -Pattern 'versionName = "([^"]+)"').Matches[0].Groups[1].Value
New-Item -ItemType Directory -Force -Path 'dist' | Out-Null
$target = "dist\gesundheitsakte-$version.apk"
Copy-Item 'app\build\outputs\apk\release\app-release.apk' $target -Force
Write-Host "Fertig: $android\$target" -ForegroundColor Green
