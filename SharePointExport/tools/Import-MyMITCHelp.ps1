<#
.SYNOPSIS
  Imports the converted myMITC help into a SharePoint Online site as modern pages.

.DESCRIPTION
  Uses the files next to this script (pages/*.json, images/, toc.json), produced by
  tools/convert_hm_to_sharepoint.py. It:
    1. uploads every image to   Site Assets/<Folder>/
    2. creates one modern page per topic in   Site Pages/<Folder>/<topic>.aspx
       (text web parts and image web parts, in the original order) and publishes it
    3. creates a Contents page (Site Pages/<Folder>/contents.aspx) with the full table of contents
    4. adds a "<NavTitle>" heading to the site's Quick Launch with the first two TOC levels

  The script can be re-run: existing images and pages are skipped unless -Force is given.

.PARAMETER SiteUrl
  Full URL of the target site, e.g. https://contoso.sharepoint.com/sites/Help

.PARAMETER ClientId
  Client ID of an Entra ID app registration for PnP PowerShell interactive sign-in.
  Create one once with:  Register-PnPEntraIDAppForInteractiveLogin -ApplicationName "PnP PowerShell" -Tenant contoso.onmicrosoft.com

.PARAMETER Pages
  Optional list of topic names (file names in pages/ without .json) to import only those,
  e.g. -Pages introduction,timecards . Use this for a first test run.

.EXAMPLE
  ./Import-MyMITCHelp.ps1 -SiteUrl https://contoso.sharepoint.com/sites/Help -ClientId <guid> -Pages introduction,availability_criteria
.EXAMPLE
  ./Import-MyMITCHelp.ps1 -SiteUrl https://contoso.sharepoint.com/sites/Help -ClientId <guid>
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string] $SiteUrl,
    [Parameter(Mandatory)] [string] $ClientId,
    [string]   $Folder = "MyMITCHelp",
    [string]   $NavTitle = "myMITC Help",
    [string[]] $Pages,
    [switch]   $Force,
    [switch]   $SkipImages,
    [switch]   $SkipNavigation,
    # Only (re)build the Contents page and the site navigation; no images or topic pages.
    [switch]   $NavigationOnly,
    # Auto: top navigation on communication sites (they have no left menu), Quick Launch otherwise.
    [ValidateSet("Auto", "QuickLaunch", "TopNavigationBar")]
    [string]   $NavigationLocation = "Auto"
)

$ErrorActionPreference = "Stop"
$here = $PSScriptRoot

if (-not (Get-Command Add-PnPPageImageWebPart -ErrorAction SilentlyContinue)) {
    throw "PnP.PowerShell 2.x or later is required. Install with: Install-Module PnP.PowerShell -Scope CurrentUser   (needs PowerShell 7.2+)"
}

Connect-PnPOnline -Url $SiteUrl -Interactive -ClientId $ClientId
$web       = Get-PnPWeb -Includes WebTemplate, QuickLaunchEnabled
$webRel   = $web.ServerRelativeUrl.TrimEnd('/')
$pageBase  = "$webRel/SitePages/$Folder"
$assetBase = "$webRel/SiteAssets/$Folder"
$log       = Join-Path $here "import-log.txt"
"Import started $(Get-Date -Format s) -> $SiteUrl" | Out-File $log

function Expand-Tokens([string] $s) {
    $s.Replace('{{PAGEBASE}}', $pageBase).Replace('{{ASSETBASE}}', $assetBase)
}

# ---------------------------------------------------------------- 1. images
if (-not $SkipImages -and -not $NavigationOnly) {
    if (-not (Get-PnPList -Identity "SiteAssets" -ErrorAction SilentlyContinue)) {
        New-PnPList -Title "Site Assets" -Url "SiteAssets" -Template DocumentLibrary | Out-Null
    }
    Resolve-PnPFolder -SiteRelativePath "SiteAssets/$Folder" | Out-Null
    $existing = @{}
    if (-not $Force) {
        Get-PnPFolderItem -FolderSiteRelativeUrl "SiteAssets/$Folder" -ItemType File |
            ForEach-Object { $existing[$_.Name.ToLower()] = $true }
    }
    $files = Get-ChildItem (Join-Path $here "images") -File
    $i = 0
    foreach ($f in $files) {
        $i++
        Write-Progress -Activity "Uploading images" -Status $f.Name -PercentComplete (100 * $i / $files.Count)
        if ($existing.ContainsKey($f.Name.ToLower())) { continue }
        try {
            Add-PnPFile -Path $f.FullName -Folder "SiteAssets/$Folder" | Out-Null
        } catch {
            "IMAGE FAILED $($f.Name): $($_.Exception.Message)" | Tee-Object -FilePath $log -Append | Write-Warning
        }
    }
    Write-Progress -Activity "Uploading images" -Completed
}

# ---------------------------------------------------------------- 2. pages
function Publish-HelpPage([string] $name, [string] $title, $blocks) {
    $id = "$Folder/$name"
    $found = Get-PnPPage -Identity "$id.aspx" -ErrorAction SilentlyContinue
    if ($found) {
        if (-not $Force) { return "skipped" }
        Remove-PnPPage -Identity "$id.aspx" -Force
    }
    $page = Add-PnPPage -Name $id -Title $title -LayoutType Article -HeaderLayoutType NoImage
    Add-PnPPageSection -Page $page -SectionTemplate OneColumn -Order 1 | Out-Null
    $order = 1
    foreach ($b in $blocks) {
        if ($b.type -eq "text") {
            Add-PnPPageTextPart -Page $page -Section 1 -Column 1 -Order $order -Text (Expand-Tokens $b.html) | Out-Null
        } else {
            $imgParams = @{
                Page = $page; Section = 1; Column = 1; Order = $order
                ImageUrl = "$assetBase/$($b.file)"; PageImageAlignment = "Left"
            }
            if ($b.width -gt 0)  { $imgParams.ImageWidth  = [int]$b.width }
            if ($b.height -gt 0) { $imgParams.ImageHeight = [int]$b.height }
            if ($b.alt)          { $imgParams.AlternativeText = $b.alt }
            if ($b.caption)      { $imgParams.Caption = $b.caption }
            Add-PnPPageImageWebPart @imgParams | Out-Null
        }
        $order++
    }
    Set-PnPPage -Identity $page -Publish | Out-Null
    return "created"
}

$pageFiles = Get-ChildItem (Join-Path $here "pages") -Filter *.json
if ($Pages) { $pageFiles = $pageFiles | Where-Object { $Pages -contains $_.BaseName } }
if ($NavigationOnly) { $pageFiles = @() }
$i = 0
foreach ($pf in $pageFiles) {
    $i++
    $p = Get-Content $pf.FullName -Raw -Encoding utf8 | ConvertFrom-Json
    Write-Progress -Activity "Creating pages" -Status $p.title -PercentComplete (100 * $i / $pageFiles.Count)
    try {
        $result = Publish-HelpPage $p.slug $p.title $p.blocks
        "$result $($p.slug)" | Out-File $log -Append
    } catch {
        "PAGE FAILED $($p.slug): $($_.Exception.Message)" | Tee-Object -FilePath $log -Append | Write-Warning
    }
}
Write-Progress -Activity "Creating pages" -Completed

# ---------------------------------------------------------------- 3. contents page + 4. navigation
$toc = Get-Content (Join-Path $here "toc.json") -Raw -Encoding utf8 | ConvertFrom-Json

function TocHtml($nodes) {
    $sb = "<ul>"
    foreach ($n in $nodes) {
        $label = [System.Net.WebUtility]::HtmlEncode($n.title)
        $item  = if ($n.slug) { "<a href=`"$pageBase/$($n.slug).aspx`">$label</a>" } else { "<strong>$label</strong>" }
        if ($n.children.Count -gt 0) { $item += (TocHtml $n.children) }
        $sb += "<li>$item</li>"
    }
    $sb + "</ul>"
}

if (-not $Pages -or $NavigationOnly) {
    try {
        $r = Publish-HelpPage "contents" "$NavTitle - Contents" @([pscustomobject]@{ type = "text"; html = (TocHtml $toc) })
        "$r contents" | Out-File $log -Append
    } catch {
        "PAGE FAILED contents: $($_.Exception.Message)" | Tee-Object -FilePath $log -Append | Write-Warning
    }
}

if (-not $SkipNavigation -and (-not $Pages -or $NavigationOnly)) {
    $loc = $NavigationLocation
    if ($loc -eq "Auto") {
        # Communication sites (SITEPAGEPUBLISHING) have no left-side menu; their navigation is the top bar.
        $loc = if ($web.WebTemplate -eq "SITEPAGEPUBLISHING") { "TopNavigationBar" } else { "QuickLaunch" }
    }
    Write-Host "Site template: $($web.WebTemplate) -> adding navigation to $loc"
    if ($loc -eq "QuickLaunch" -and -not $web.QuickLaunchEnabled) {
        # The left-side menu can be switched off in Settings > Change the look > Navigation
        $web.QuickLaunchEnabled = $true
        $web.Update()
        Invoke-PnPQuery
        Write-Host "Turned the site's left-side navigation back on."
    }
    # Links are added as -External with absolute URLs: otherwise SharePoint rejects a link
    # to a page that hasn't been imported yet ("no such file or folder").
    $origin = ([Uri]$SiteUrl).GetLeftPart([UriPartial]::Authority)
    function Add-NavLink($title, $slug, $parentId) {
        $target = if ($slug) { "$origin$pageBase/$slug.aspx" } else { "$origin$pageBase/contents.aspx" }
        $nodeParams = @{ Location = $loc; Title = $title; Url = $target; External = $true }
        if ($parentId) { $nodeParams.Parent = $parentId }
        try {
            Add-PnPNavigationNode @nodeParams
        } catch {
            "NAV FAILED $title ($target): $($_.Exception.Message)" | Tee-Object -FilePath $log -Append | Write-Warning
        }
    }
    Get-PnPNavigationNode -Location $loc | Where-Object Title -eq $NavTitle |
        ForEach-Object { Remove-PnPNavigationNode -Identity $_.Id -Force }
    $root = Add-NavLink $NavTitle "contents" $null
    if (-not $root) { throw "Could not create the '$NavTitle' navigation heading; see $log" }
    foreach ($n in $toc) {
        $lvl1 = Add-NavLink $n.title $n.slug $root.Id
        if (-not $lvl1) { continue }
        foreach ($c in $n.children) {
            # Navigation shows three levels; deeper topics are reached from the Contents page
            Add-NavLink $c.title $c.slug $lvl1.Id | Out-Null
        }
    }
    "navigation added to $loc" | Out-File $log -Append
}
elseif ($Pages -and -not $SkipNavigation) {
    Write-Host "Test run with -Pages: navigation not built. Run again with -NavigationOnly to add it."
}

"Import finished $(Get-Date -Format s)" | Out-File $log -Append
$failed = (Select-String -Path $log -Pattern "FAILED").Count
Write-Host "Done. $failed failure(s). Log: $log"
Write-Host "Contents page: $SiteUrl/SitePages/$Folder/contents.aspx"
