// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

#[cfg(unix)]
use super::write_browser_p12;
use super::write_export_csv;

fn scratch(name: &str) -> std::path::PathBuf {
    std::env::temp_dir().join(format!("ah-export-csv-{name}-{}", std::process::id()))
}

#[test]
fn writes_the_csv_and_creates_the_parent() {
    let dir = scratch("write");
    let dest = dir.join("sub").join("history.CSV");
    let written = write_export_csv(&dest, "time,cpu\n1,2\n").unwrap();
    assert_eq!(written, dest.to_string_lossy());
    assert_eq!(std::fs::read_to_string(&dest).unwrap(), "time,cpu\n1,2\n");
    std::fs::remove_dir_all(&dir).unwrap();
}

#[cfg(unix)]
#[test]
fn the_p12_is_only_the_owners_also_where_it_replaces_a_file() {
    use std::os::unix::fs::PermissionsExt;
    let dir = scratch("p12");
    let fresh = dir.join("new.p12");
    let replaced = dir.join("old.p12");
    std::fs::create_dir_all(&dir).unwrap();
    std::fs::write(&replaced, "an older export").unwrap();
    std::fs::set_permissions(&replaced, std::fs::Permissions::from_mode(0o644)).unwrap();

    for dest in [&fresh, &replaced] {
        let written = write_browser_p12(dest, b"pkcs12").unwrap();
        assert_eq!(written, dest.to_string_lossy());
        assert_eq!(std::fs::read(dest).unwrap(), b"pkcs12");
        let mode = std::fs::metadata(dest).unwrap().permissions().mode() & 0o777;
        assert_eq!(mode, 0o600, "{}", dest.display());
    }
    std::fs::remove_dir_all(&dir).unwrap();
}

#[test]
fn refuses_a_path_without_the_csv_extension() {
    let dir = scratch("refuse");
    for name in ["history.txt", "history", "history.csv.sh", ".bashrc"] {
        let dest = dir.join(name);
        let err = write_export_csv(&dest, "x").unwrap_err();
        assert!(
            matches!(err, crate::error::AppError::Validation(_)),
            "{name}: {err:?}"
        );
        assert!(!dest.exists(), "{name} was written");
    }
    assert!(!dir.exists());
}
