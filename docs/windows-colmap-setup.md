# Windows COLMAP setup for REVIVO

This guide configures an official COLMAP Windows distribution for REVIVO's optional multi-view photogrammetry workflow. It does not install software, change Windows security settings, or approve executables.

## 1. Download from the official project

1. Open the [official COLMAP GitHub releases](https://github.com/colmap/colmap/releases).
2. Select a Windows x64 release asset published by the COLMAP project.
3. For a first CPU-only setup, prefer the package whose name indicates `windows-nocuda`, if that asset is available for the release you select.
4. Review the release notes and archive contents before use.

Do not download repackaged binaries from third-party download sites. The COLMAP project notes that its prebuilt Windows binaries may not be code-signed. Windows Application Control may therefore block them.

## 2. Extract the archive

If downloading and storing the package is permitted on this device:

1. Create `C:\Tools\COLMAP`.
2. Extract the archive into that folder.
3. Locate the supplied `COLMAP.bat` launcher (or the executable supplied by that release).

Extraction alone does not establish that Windows permits the program to execute.

## 3. Ask for approval if Windows blocks execution

Keep Windows Application Control, Smart App Control, and organizational security policy enabled.

If execution is blocked:
- Stop. Do not retry with security controls disabled.
- Record the exact Windows error and the path of the blocked file.
- Ask the device administrator or IT security team to review the official release and approve the exact files through the organization's normal application-control policy process.
- Do not create broad allow rules or approve unrelated files.

The REVIVO project does not provide a security bypass.

## 4. Verify execution in PowerShell

After the binary is approved, run the launcher help command. Adjust the path if you extracted it elsewhere:

```powershell
& "C:\Tools\COLMAP\COLMAP.bat" -h
```

Successful verification means COLMAP prints its command-line help and exits successfully. If Windows blocks it or the command fails, COLMAP is not ready for REVIVO.

## 5. Configure the REVIVO backend

Open `backend/.env` (create it from the root `.env.example` if needed) and set:

```dotenv
COLMAP_EXECUTABLE=C:\Tools\COLMAP\COLMAP.bat
```

Use the actual absolute path on your machine. Keep `backend/.env` local; never commit it.

Restart the FastAPI backend after changing the setting.

## 6. Check backend capability

Open:

`http://127.0.0.1:8000/api/reconstructions/capabilities`

Expected when the executable is permitted and its help command succeeds:

```json
{
  "colmap_available": true,
  "colmap_version": "..."
}
```

The version field currently contains the first non-empty line returned by the executable's help output. It is an execution/capability indicator, not a guarantee that a complete reconstruction has been run.

If `colmap_available` is false:
- Confirm the configured path exists.
- Confirm the launcher path is correctly quoted if it contains spaces.
- Run the PowerShell verification command again.
- Inspect the backend terminal for process errors.
- If Application Control blocks execution, return to the administrator approval step.

## 7. What this enables, and what it does not

Once COLMAP is available, REVIVO can attempt the existing sparse Structure-from-Motion workflow: feature extraction, image matching, sparse mapping, and PLY model conversion.

This does not mean dense multi-view stereo, watertight surface meshing, calibrated dimensions, or manufacturing-ready CAD are available. Those require separate implementation and validation.

Use overlapping, sharp photographs of the same stationary object with consistent focus and lighting. A real reconstruction must be tested with actual photographs; mocked unit tests do not prove photogrammetry works on a physical product.
