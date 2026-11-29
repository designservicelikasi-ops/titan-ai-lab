//! Last line of defence for commands. Python enforces user permissions; this
//! module refuses commands that are destructive whatever the caller claims.
use std::path::Path;

const FORBIDDEN: &[&str] = &[
    "mkfs",
    "diskpart",
    "format",
    "shutdown",
    "reboot",
    "halt",
    "poweroff",
    "sudo",
    "su",
    "doas",
    "runas",
    "bcdedit",
    "reg",
    "regedit",
    "vssadmin",
    "cipher",
    "launchctl",
    "systemctl",
    "dd",
    "fdisk",
    "diskutil",
];
const SHELLS: &[&str] = &[
    "sh",
    "bash",
    "zsh",
    "fish",
    "dash",
    "ksh",
    "cmd",
    "powershell",
    "pwsh",
    "wscript",
    "cscript",
    "mshta",
];

fn stem(program: &str) -> String {
    let normalised = program.replace('\\', "/");
    let name = normalised.rsplit('/').next().unwrap_or("").to_ascii_lowercase();
    for ext in [".exe", ".com", ".bat", ".cmd"] {
        if let Some(s) = name.strip_suffix(ext) {
            return s.to_string();
        }
    }
    name
}

/// Returns Err(reason) when the command must not run.
pub fn check_command(program: &str, args: &[String], cwd: Option<&str>) -> Result<(), String> {
    let name = stem(program);
    if name.is_empty() {
        return Err("empty program".into());
    }
    if program.contains('\0') || args.iter().any(|a| a.contains('\0')) {
        return Err("NUL byte in command".into());
    }
    if FORBIDDEN.contains(&name.as_str()) {
        return Err(format!("command '{name}' is forbidden"));
    }
    // A shell would re-interpret its arguments and defeat every other check.
    if SHELLS.contains(&name.as_str()) {
        return Err(format!("shell '{name}' is forbidden: pass program and arguments directly"));
    }
    let recursive = args
        .iter()
        .any(|a| a == "--recursive" || (a.starts_with('-') && !a.starts_with("--") && a.to_ascii_lowercase().contains('r')));
    if matches!(name.as_str(), "rm" | "del" | "erase" | "rmdir" | "rd") && (recursive || name != "rm") {
        return Err("recursive deletion is forbidden".into());
    }
    if let Some(dir) = cwd {
        if !Path::new(dir).is_dir() {
            return Err(format!("working directory does not exist: {dir}"));
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    fn s(v: &[&str]) -> Vec<String> {
        v.iter().map(|x| x.to_string()).collect()
    }

    #[test]
    fn refuses_dangerous_programs_whatever_the_path_or_case() {
        for p in [
            "sudo",
            "/usr/bin/sudo",
            "C:\\Windows\\System32\\SHUTDOWN.EXE",
            "mkfs",
            "Format.com",
        ] {
            assert!(check_command(p, &[], None).is_err(), "{p}");
        }
    }

    #[test]
    fn refuses_shells_and_recursive_deletes() {
        assert!(check_command("bash", &s(&["-c", "ls"]), None).is_err());
        assert!(check_command("powershell.exe", &s(&["-Command", "ls"]), None).is_err());
        assert!(check_command("rm", &s(&["-rf", "/"]), None).is_err());
        assert!(check_command("rm", &s(&["-R", "x"]), None).is_err());
        assert!(check_command("rm", &s(&["--recursive", "x"]), None).is_err());
    }

    #[test]
    fn allows_ordinary_commands() {
        assert!(check_command("python3", &s(&["-I", "a.py"]), None).is_ok());
        assert!(check_command("rm", &s(&["one.txt"]), None).is_ok());
    }

    #[test]
    fn refuses_missing_cwd_and_nul() {
        assert!(check_command("ls", &[], Some("/definitely/not/here")).is_err());
        assert!(check_command("ls", &s(&["a\0b"]), None).is_err());
        assert!(check_command("", &[], None).is_err());
    }
}
