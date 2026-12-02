House Inventory - files, installer and database tools

No drive letters. Everything is relative to where you put this folder.

1. Extract this zip INSIDE your project, e.g. into a Build folder:
     Right-click -> Extract All
   Result:
     <project>\Build\Install House Inventory.ps1
     <project>\Build\backend\...

2. Close MaintainHUB.

3. In PowerShell, in that Build folder:
     powershell -ExecutionPolicy Bypass -File ".\Install House Inventory.ps1"

   It walks up from its own location to find the folder containing
   App\System\backend, copies the 7 files, and prints each with its
   size. All 7 must say "ok".

4. The Python tools locate the database by asking helpers\app_paths.py
   first, so they work wherever the project lives:
     python "check_db.py"                            read-only report
     python "Migration 016 - House Inventory.py"     already applied
     python "Fix Migration 015 Row.py"               already applied
   Pass a path as the first argument to override.

Every script backs up before writing and never overwrites an existing backup.
