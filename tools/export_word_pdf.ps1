param(
    [Parameter(Mandatory=$true)][string]$Source,
    [Parameter(Mandatory=$true)][string]$Destination
)
$ErrorActionPreference = 'Stop'
$wordApp = $null
$reportDoc = $null
$exported = $false
try {
    $wordApp = New-Object -ComObject Word.Application
    $wordApp.Visible = $false
    $wordApp.DisplayAlerts = 0
    $wordApp.AutomationSecurity = 3
    $reportDoc = $wordApp.Documents.Open([IO.Path]::GetFullPath($Source), $false, $true)
    $reportDoc.ExportAsFixedFormat([IO.Path]::GetFullPath($Destination), 17)
    $exported = (Test-Path -LiteralPath $Destination) -and
                ((Get-Item -LiteralPath $Destination).Length -gt 0)
} finally {
    # Some Office installations disconnect COM after export. Retain a successful PDF.
    if ($null -ne $reportDoc) {
        try { $reportDoc.Close(0) } catch { Write-Warning "Word document cleanup: $_" }
    }
    if ($null -ne $wordApp) {
        try { $wordApp.Quit() } catch { Write-Warning "Word application cleanup: $_" }
    }
}
if (-not $exported) { throw 'Word did not produce a PDF.' }
Write-Output $Destination
