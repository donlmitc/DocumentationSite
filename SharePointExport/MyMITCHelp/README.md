# myMITC Help for SharePoint

This folder is the main myMITC help (from `../../MyMITCMobile`), converted into native SharePoint Online pages.

| Item | Contents |
|---|---|
| `pages/` | 229 topics, one JSON file each: the page title, then text blocks and image blocks in reading order |
| `images/` | 1,602 images used by the pages (BMPs converted to PNG) |
| `toc.json` | The original table of contents |
| `preview/index.html` | Local preview of the converted pages. Open it in a browser to check the content before importing. |
| `report.txt` | Conversion warnings, such as links to files that weren't in the source |
| `Import-MyMITCHelp.ps1` | Creates the pages in SharePoint |

## HTML version (looks like the preview)

`site/` contains the same 229 topics as plain HTML pages, with the table of contents in a sidebar on every page and the images in `site/images/`. `index.html` is the Contents page. To upload it:

```powershell
./Upload-MyMITCHelpHtml.ps1 -SiteUrl https://<tenant>.sharepoint.com/sites/<site> -ClientId <app-id>
```

This uploads `site/` to a document library called **myMITC Help** (URL `MyMITCHelp`) and creates the library if it doesn't exist. It also adds a **myMITC Help** link to the site navigation, which replaces the menu built by the .aspx import. You can re-run it: files already uploaded are skipped. Add `-Force` to overwrite everything after you regenerate the help.

You can also drag the contents of `site/` (the .html files and the `images` folder) into a library by hand. The pages use relative links, so they work in any library or folder as long as `images/` stays next to the pages.

This only works on sites that display .html files in the browser instead of downloading them.

The left-side menu is kept in one file, `site/nav.html`, and copied into every page. SharePoint's security policy for uploaded HTML blocks loading the menu in the browser, so the pages contain no scripts. To change the menu:

1. Edit `site/nav.html`.
2. Run `python3 ../tools/apply_menu.py site` to copy it into every page. The tool marks each page's own entry as the current one.
3. Upload again with `-Force`.

Regenerating the help with the converter does steps 1 and 2 automatically.

## Importing as SharePoint pages (.aspx)

Requirements: PowerShell 7.2 or later, the PnP.PowerShell module (`Install-Module PnP.PowerShell -Scope CurrentUser`), and an Entra ID app registration for PnP. Create the registration once with `Register-PnPEntraIDAppForInteractiveLogin`, which needs admin consent. You also need Owner or Edit rights on the target site.

```powershell
# Test with a couple of pages first
./Import-MyMITCHelp.ps1 -SiteUrl https://<tenant>.sharepoint.com/sites/<site> -ClientId <app-id> -Pages introduction,availability_criteria

# Then run the full import (expect it to take a while: about 2,500 image web parts)
./Import-MyMITCHelp.ps1 -SiteUrl https://<tenant>.sharepoint.com/sites/<site> -ClientId <app-id>
```

The import creates:
- the images, in **Site Assets/MyMITCHelp/**;
- one published page per topic, in **Site Pages/MyMITCHelp/**;
- a **Contents** page, at `SitePages/MyMITCHelp/contents.aspx`;
- a **myMITC Help** section in the Quick Launch, with the first two TOC levels.

A test run with `-Pages` doesn't build navigation. To add the Contents page and the menu without re-importing anything, run:

```powershell
./Import-MyMITCHelp.ps1 -SiteUrl https://<tenant>.sharepoint.com/sites/<site> -ClientId <app-id> -NavigationOnly
```

Communication sites have no left-side menu, so the script puts the menu in the top navigation there. Team sites get it in the left-side menu. To choose yourself, use `-NavigationLocation QuickLaunch` or `-NavigationLocation TopNavigationBar`.

You can re-run the script. Existing pages and images are skipped. Add `-Force` to rebuild them.

## Regenerating after the help changes

Publish the Help & Manual project to HTML again, then run:

```
python3 ../tools/convert_hm_to_sharepoint.py ../../MyMITCMobile .
```

The converter needs `beautifulsoup4` and `lxml`.

## Known differences from the original site

- The expandable "Show/Hide" sections are always expanded.
- SharePoint pages (.aspx) only: small icons inside sentences (48 px or less) appear as bold `[name]` text, and larger pictures inside sentences split the sentence. This is because SharePoint text web parts can't hold images. The HTML version keeps every picture inside its sentence, as in the original help.
- Eight icons that the help refers to are missing from the source folder. They show as bold `[name]` text in every version. `report.txt` lists them.
- Quick Launch only shows three levels. Deeper topics are linked from the Contents page.
- Links to three PDFs that weren't in the source folder were removed. They are listed in `report.txt`.
