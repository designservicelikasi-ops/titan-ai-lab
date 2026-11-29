//! Directory scan with SHA-256, used for indexing and duplicate detection.
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::fs::File;
use std::io::{BufReader, Read};
use std::path::Path;
use std::time::UNIX_EPOCH;
use walkdir::WalkDir;

pub fn sha256(path: &Path) -> std::io::Result<String> {
    let mut reader = BufReader::with_capacity(1 << 16, File::open(path)?);
    let (mut hasher, mut buf) = (Sha256::new(), vec![0u8; 1 << 16]);
    loop {
        let n = reader.read(&mut buf)?;
        if n == 0 {
            break;
        }
        hasher.update(&buf[..n]);
    }
    Ok(hasher.finalize().iter().map(|b| format!("{b:02x}")).collect())
}

/// Symlinks are never followed, so a scan cannot leave `root`.
pub fn hash_tree(root: &str, excludes: &[String], max_bytes: u64, max_files: usize) -> Result<Value, String> {
    let root = Path::new(root);
    if !root.is_dir() {
        return Err(format!("not a directory: {}", root.display()));
    }
    let (mut files, mut skipped, mut truncated) = (Vec::new(), 0usize, false);
    let walker = WalkDir::new(root).follow_links(false).into_iter().filter_entry(|e| {
        e.depth() == 0
            || !excludes
                .iter()
                .any(|x| e.file_name().to_string_lossy().eq_ignore_ascii_case(x))
    });
    for entry in walker {
        let Ok(entry) = entry else {
            skipped += 1;
            continue;
        };
        if !entry.file_type().is_file() {
            continue;
        }
        if files.len() >= max_files {
            truncated = true;
            break;
        }
        let Ok(meta) = entry.metadata() else {
            skipped += 1;
            continue;
        };
        if meta.len() > max_bytes {
            skipped += 1;
            continue;
        }
        let mtime = meta
            .modified()
            .ok()
            .and_then(|t| t.duration_since(UNIX_EPOCH).ok())
            .map(|d| d.as_secs())
            .unwrap_or(0);
        match sha256(entry.path()) {
            Ok(hash) => {
                files.push(json!({"path": entry.path().to_string_lossy(), "size": meta.len(), "mtime": mtime, "sha256": hash}))
            }
            Err(_) => skipped += 1,
        }
    }
    Ok(json!({"files": files, "skipped": skipped, "truncated": truncated}))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    #[test]
    fn hashes_known_content() {
        let d = tempfile::tempdir().unwrap();
        let p = d.path().join("a.txt");
        fs::write(&p, "abc").unwrap();
        assert_eq!(
            sha256(&p).unwrap(),
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
        );
    }

    #[test]
    fn scan_excludes_limits_and_rejects_files() {
        let d = tempfile::tempdir().unwrap();
        fs::create_dir(d.path().join(".git")).unwrap();
        fs::write(d.path().join(".git/x"), "1").unwrap();
        fs::write(d.path().join("a"), "1").unwrap();
        fs::write(d.path().join("big"), vec![0u8; 100]).unwrap();
        let root = d.path().to_str().unwrap();
        let v = hash_tree(root, &[".git".into()], 50, 100).unwrap();
        assert_eq!(v["files"].as_array().unwrap().len(), 1);
        assert_eq!(v["skipped"], 1);
        assert_eq!(hash_tree(root, &[], 500, 1).unwrap()["truncated"], true);
        assert!(hash_tree(d.path().join("a").to_str().unwrap(), &[], 1, 1).is_err());
    }
}
