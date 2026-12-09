<#
.SYNOPSIS
  Uploads the HTML version of the myMITC help (the site/ folder) to a SharePoint document library
  and adds a link to it in the site navigation.

.DESCRIPTION
  The pages in site/ look like the local preview: the table of contents in a sidebar on every page.
  Pages and images use relative links, so they work wherever the folder is uploaded, as long as
  site/images/ stays next to the pages.

  This relies on the site displaying .html files in the browser rather than downloading them.

  Re-running uploads only files that are not there yet; use -Force to overwrite everything
  (after regenerating the help).

.EXAMPLE
  ./Upload-MyMITCHelpHtml.ps1 -SiteUrl https://contoso.sharepoint.com/sites/MITCTechDocs -ClientId <guid>
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string] $SiteUrl,
    [Parameter(Mandatory)] [string] $ClientId,
    # Document library to hold the help (created if missing), and its URL name
    [string] $LibraryTitle = "myMITC Help",
    [string] $LibraryUrl   = "MyMITCHelp",
    [string] $NavTitle     = "myMITC Help",
    [ValidateSet("Auto", "QuickLaunch", "TopNavigationBar")]
    [string] $NavigationLocation = "Auto",
    [switch] $SkipNavigation,
    [switch] $Force
)

$ErrorActionPreference = "Stop"
$siteDir = Join-Path $PSScriptRoot "site"
if (-not (Test-Path (Join-Path $siteDir "index.html"))) { throw "site/ not found next to this script. Run the converter first." }

Connect-PnPOnline -Url $SiteUrl -Interactive -ClientId $ClientId
$web    = Get-PnPWeb -Includes WebTemplate, QuickLaunchEnabled
$webRel = $web.ServerRelativeUrl.TrimEnd('/')
$origin = ([Uri]$SiteUrl).GetLeftPart([UriPartial]::Authority)
$log    = Join-Path $PSScriptRoot "upload-html-log.txt"
"Upload started $(Get-Date -Format s) -> $SiteUrl" | Out-File $log

# ---------------------------------------------------------------- library
if (-not (Get-PnPList -Identity $LibraryUrl -ErrorAction SilentlyContinue)) {
    New-PnPList -Title $LibraryTitle -Url $LibraryUrl -Template DocumentLibrary | Out-Null
    Write-Host "Created document library '$LibraryTitle' ($LibraryUrl)."
}
Resolve-PnPFolder -SiteRelativePath "$LibraryUrl/images" | Out-Null

function Get-ExistingNames($folder) {
    $names = @{}
    if (-not $Force) {
        Get-PnPFolderItem -FolderSiteRelativeUrl $folder -ItemType File | ForEach-Object { $names[$_.Name.ToLower()] = $true }
    }
    $names
}

# ---------------------------------------------------------------- files
$jobs = @()
$jobs += Get-ChildItem $siteDir -File | Where-Object { $_.Extension -in ".html", ".js" } | ForEach-Object { [pscustomobject]@{ File = $_; Folder = $LibraryUrl } }
$jobs += Get-ChildItem (Join-Path $siteDir "images") -File | ForEach-Object { [pscustomobject]@{ File = $_; Folder = "$LibraryUrl/images" } }
$existing = @{ $LibraryUrl = (Get-ExistingNames $LibraryUrl); "$LibraryUrl/images" = (Get-ExistingNames "$LibraryUrl/images") }

$i = 0; $uploaded = 0; $failed = 0
foreach ($j in $jobs) {
    $i++
    Write-Progress -Activity "Uploading help" -Status $j.File.Name -PercentComplete (100 * $i / $jobs.Count)
    if ($existing[$j.Folder].ContainsKey($j.File.Name.ToLower())) { continue }
    try {
        Add-PnPFile -Path $j.File.FullName -Folder $j.Folder | Out-Null
        $uploaded++
    } catch {
        $failed++
        "FAILED $($j.Folder)/$($j.File.Name): $($_.Exception.Message)" | Tee-Object -FilePath $log -Append | Write-Warning
    }
}
Write-Progress -Activity "Uploading help" -Completed

$helpUrl = "$origin$webRel/$LibraryUrl/index.html"

# ---------------------------------------------------------------- navigation
if (-not $SkipNavigation) {
    $loc = $NavigationLocation
    if ($loc -eq "Auto") {
        # Communication sites (SITEPAGEPUBLISHING) have no left-side menu; their navigation is the top bar.
        $loc = if ($web.WebTemplate -eq "SITEPAGEPUBLISHING") { "TopNavigationBar" } else { "QuickLaunch" }
    }
    if ($loc -eq "QuickLaunch" -and -not $web.QuickLaunchEnabled) {
        $web.QuickLaunchEnabled = $true; $web.Update(); Invoke-PnPQuery
    }
    # Replaces an earlier "myMITC Help" link, including the menu built by Import-MyMITCHelp.ps1
    Get-PnPNavigationNode -Location $loc | Where-Object Title -eq $NavTitle |
        ForEach-Object { Remove-PnPNavigationNode -Identity $_.Id -Force }
    Add-PnPNavigationNode -Location $loc -Title $NavTitle -Url $helpUrl -External | Out-Null
    Write-Host "Added '$NavTitle' link to $loc."
}

"Upload finished $(Get-Date -Format s): $uploaded uploaded, $failed failed" | Out-File $log -Append
Write-Host "Done: $uploaded file(s) uploaded, $failed failed. Log: $log"
Write-Host "Help: $helpUrl"
