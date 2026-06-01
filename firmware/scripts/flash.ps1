param(
  [string]$SerialNumber = "001057711109",
  [string]$FirmwarePath = "D:\premo\tee-firm-20260311\build\tee-firm-20260311\zephyr\zephyr.hex"
)

$ErrorActionPreference = "Stop"

$dllCandidates = @(
  "C:\Program Files\SEGGER\JLink_V928\JLink_x64.dll",
  "C:\Program Files\SEGGER\JLink_V928\JLinkARM.dll",
  "C:\Program Files\SEGGER\JLink_V794e\JLink_x64.dll",
  "C:\Program Files\SEGGER\JLink_V794e\JLinkARM.dll"
)

$jlinkDll = $dllCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $jlinkDll) {
  throw "J-Link DLL not found. Install a recent SEGGER J-Link package first."
}

if (-not (Test-Path $FirmwarePath)) {
  throw "Firmware not found: $FirmwarePath"
}

Write-Host "Using J-Link DLL: $jlinkDll"
Write-Host "Programming firmware: $FirmwarePath"
Write-Host "Serial number: $SerialNumber"
Write-Host "If this fails with 'Cannot connect to the probe/programmer', close RTT Viewer/Logger terminals first."

nrfutil device program `
  --firmware $FirmwarePath `
  --serial-number $SerialNumber `
  --jlink-dll $jlinkDll `
  --x-force-device nRF54L15 `
  --x-sdfw-variant no-sdfw `
  --options chip_erase_mode=ERASE_RANGES_TOUCHED_BY_FIRMWARE,verify=VERIFY_NONE,reset=RESET_SYSTEM `
  --json-pretty