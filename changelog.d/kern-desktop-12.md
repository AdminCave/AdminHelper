### Fixed
- Desktop: links into the documentation open the pages of the installed version instead of the current main branch (R-2179).
- Desktop on Linux: after a package update while the app runs, opening a workspace, deleting one and starting the picker work again instead of failing with "not found" (R-2177).
- Desktop: a workspace purge that runs past its two minutes is still watched; when it succeeds the workspace leaves the list, and a second delete waits for it (R-2050).
