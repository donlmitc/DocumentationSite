# Converting a Help & Manual help to SharePoint

These tools turn a Help & Manual web export into HTML pages, with a left-side menu, that can be uploaded to a SharePoint document library. `../MyMITCHelp/` was made this way.

| File | Purpose |
|---|---|
| `convert_hm_to_sharepoint.py` | Converts the export. Also writes the local preview and the SharePoint-page (.aspx) data. |
| `apply_menu.py` | Copies `nav.html` into every page. The converter runs it for you; run it yourself after editing the menu by hand. |
| `Upload-MyMITCHelpHtml.ps1` | Uploads the HTML pages to a SharePoint library. The converter copies it into each output folder. |
| `Import-MyMITCHelp.ps1` | Alternative: creates native SharePoint pages (.aspx) instead. Also copied into each output folder. |

## One-time setup

```bash
python3 -m venv ~/.venvs/hm2sp
~/.venvs/hm2sp/bin/pip install -r requirements.txt
```

For uploading you also need PowerShell 7 with PnP.PowerShell (`Install-Module PnP.PowerShell -Scope CurrentUser`), plus the Entra app ID you already use with `-ClientId`.

## Converting a new help

1. **Get the content as a web export.** Publish the Help & Manual project to HTML using the same output template as the myMITC help. Check that the result has an `hmcontent.htm` file next to the topic `.htm` files. Put the folder anywhere, for example `../../SchedulerHelpExport`.

2. **Convert it.** From the `SharePointExport` folder:

   ```bash
   ~/.venvs/hm2sp/bin/python tools/convert_hm_to_sharepoint.py ../SchedulerHelpExport SchedulerHelp "Scheduler Help"
   ```

   The arguments are the export folder, the output folder to create, and the title shown at the top of the menu and in browser tabs. The output folder is overwritten if it already exists.

3. **Check it.** Open `SchedulerHelp/preview/index.html` in a browser, and read `SchedulerHelp/report.txt` for missing images and links.

4. **Upload it.** Give each help its own library and menu title, so the help sets don't overwrite each other:

   ```powershell
   cd SchedulerHelp
   ./Upload-MyMITCHelpHtml.ps1 -SiteUrl https://mitcsoft365.sharepoint.com/sites/MITCTechDocs -ClientId <app-id> `
       -LibraryTitle "Scheduler Help" -LibraryUrl SchedulerHelp -NavTitle "Scheduler Help"
   ```

   The script creates the library, uploads the pages and images, and adds a link to the site menu. A link with the same `-NavTitle` is replaced, so use a different title for each help.

## Updating it later

Publish the new export from Help & Manual, then repeat steps 2 to 4, adding `-Force` to the upload so changed pages replace the old ones.

To change only the menu, edit `SchedulerHelp/site/nav.html`, then run `python3 tools/apply_menu.py SchedulerHelp/site` and upload with `-Force`. The next conversion overwrites hand edits, so make lasting menu changes in the Help & Manual table of contents.

## If the converter fails

The converter expects the export layout of the myMITC help: a table of contents in `hmcontent.htm` and topic text inside `<div id="innerdiv">`. Exports from a different Help & Manual template, such as the newer responsive "WebHelp" skins, are laid out differently, and the converter stops with an error about `hmcontent.htm`. Those need a small change to the converter first.
