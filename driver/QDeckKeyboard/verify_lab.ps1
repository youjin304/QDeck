# Offline signature integrity only. Never import or trust this certificate.
param([Parameter(Mandatory=$true)][string]$Lab)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Security
$dir = (Resolve-Path -LiteralPath $Lab).Path
$package = Join-Path $dir 'package'
$audit = Get-Content -LiteralPath (Join-Path $dir 'audit.json') -Raw | ConvertFrom-Json
if ($audit.stage -ne 'test-signed-untrusted-lab') { throw 'Expected an untrusted test package' }
$cert = [Security.Cryptography.X509Certificates.X509Certificate2]::new((Join-Path $dir 'test-only.cer'))
if ($cert.Subject -ne 'CN=QDeck Keyboard Lab - TEST ONLY' -or $cert.HasPrivateKey) { throw 'Unexpected certificate' }
if (@(Get-ChildItem -LiteralPath $package -Force).Count -ne 3) { throw 'Unexpected package size' }
foreach ($ext in 'inf','sys','cat') {
    $name = "QDeckKeyboard.$ext"
    $path = Join-Path $package $name
    if ((Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ne $audit.sha256.$name) {
        throw "Manifest mismatch: $name"
    }
    if ($ext -eq 'inf') { continue }
    $data = [IO.File]::ReadAllBytes($path)
    if ($ext -eq 'sys') {
        # PE32+ certificate table, first WIN_CERTIFICATE.
        $pe = [BitConverter]::ToInt32($data,60)
        if ([BitConverter]::ToUInt32($data,$pe) -ne 0x4550 -or
            [BitConverter]::ToUInt16($data,($pe+24)) -ne 0x20b) { throw 'Expected PE32+' }
        $security = $pe + 24 + 112 + 4*8
        $start = [BitConverter]::ToUInt32($data,$security)
        $size = [BitConverter]::ToUInt32($data,$start)
        if ($size -le 8 -or $start+$size -gt $data.Length -or
            [BitConverter]::ToUInt16($data,($start+6)) -ne 2) { throw 'Bad certificate table' }
        $data = [byte[]]$data[($start+8)..($start+$size-1)]
    }
    $cms = [Security.Cryptography.Pkcs.SignedCms]::new()
    $cms.Decode($data)
    $cms.CheckSignature($true)
    if ($cms.SignerInfos.Count -ne 1 -or $cms.SignerInfos[0].Certificate.Thumbprint -ne $cert.Thumbprint -or
        $cms.SignerInfos[0].DigestAlgorithm.Value -ne '2.16.840.1.101.3.4.2.1') { throw "Unexpected signer: $name" }
    Write-Output "PASS: $name CMS signature with ephemeral SHA-256 lab signer"
}
Write-Output 'PASS: local hashes only. No trust, installation, or Windows kernel compatibility implied.'
