use std::io::{Read, Write};
use std::net::{SocketAddr, TcpStream};
use std::process::{Child, Command};
use std::sync::Mutex;
use std::time::Duration;
use tauri::{Manager, RunEvent};

#[cfg(windows)]
use std::os::windows::process::CommandExt;

const BACKEND_ADDR: &str = "127.0.0.1:8000";
#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

struct SidecarState(Mutex<Option<Child>>);

/// Confirm that our own FastAPI backend (not an unrelated process on :8000) is serving /health.
fn backend_already_listening() -> bool {
    let addr: SocketAddr = match BACKEND_ADDR.parse() {
        Ok(a) => a,
        Err(_) => return false,
    };
    let mut stream = match TcpStream::connect_timeout(&addr, Duration::from_millis(200)) {
        Ok(s) => s,
        Err(_) => return false,
    };
    let _ = stream.set_read_timeout(Some(Duration::from_millis(300)));
    let _ = stream.set_write_timeout(Some(Duration::from_millis(200)));

    let req = format!(
        "GET /health HTTP/1.1\r\nHost: {}\r\nConnection: close\r\n\r\n",
        BACKEND_ADDR
    );
    if stream.write_all(req.as_bytes()).is_err() {
        return false;
    }

    let mut buf = [0u8; 1024];
    let n = match stream.read(&mut buf) {
        Ok(n) if n > 0 => n,
        _ => return false,
    };
    let resp = String::from_utf8_lossy(&buf[..n]);
    resp.starts_with("HTTP/1.") && resp.contains("200") && resp.contains("sandbox_mode")
}

fn spawn_backend_sidecar() -> Option<Child> {
    let current_exe = std::env::current_exe().ok()?;
    let exe_dir = current_exe.parent()?;
    #[cfg(windows)]
    let sidecar_path = exe_dir.join("pr-review-backend.exe");
    #[cfg(not(windows))]
    let sidecar_path = exe_dir.join("pr-review-backend");

    if !sidecar_path.is_file() {
        return None;
    }

    let mut cmd = Command::new(&sidecar_path);
    cmd.env("PRWB_HOST", "127.0.0.1").env("PRWB_PORT", "8000");
    #[cfg(windows)]
    cmd.creation_flags(CREATE_NO_WINDOW);

    cmd.spawn().ok()
}

fn stop_sidecar(state: &SidecarState) {
    if let Ok(mut guard) = state.0.lock() {
        if let Some(mut child) = guard.take() {
            // PyInstaller --onefile spawns a child Python interpreter; kill the full tree on Windows.
            #[cfg(windows)]
            {
                let pid = child.id().to_string();
                let mut kill_cmd = Command::new("taskkill");
                kill_cmd.args(["/T", "/F", "/PID", &pid]);
                kill_cmd.creation_flags(CREATE_NO_WINDOW);
                let _ = kill_cmd.status();
            }
            let _ = child.kill();
            let _ = child.wait();
        }
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let app = tauri::Builder::default()
        .manage(SidecarState(Mutex::new(None)))
        .setup(|app| {
            // Reuse an already-running dev backend; otherwise start our bundled sidecar silently.
            if !backend_already_listening() {
                if let Some(child) = spawn_backend_sidecar() {
                    let state = app.state::<SidecarState>();
                    if let Ok(mut guard) = state.0.lock() {
                        *guard = Some(child);
                    };
                }
            }
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building PR Review Workbench");

    app.run(|app_handle, event| {
        if matches!(event, RunEvent::ExitRequested { .. } | RunEvent::Exit) {
            let state = app_handle.state::<SidecarState>();
            stop_sidecar(&state);
        }
    });
}
