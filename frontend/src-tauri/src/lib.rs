use std::io::{Read, Write};
use std::net::{SocketAddr, TcpListener, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Child, Command};
use std::sync::Mutex;
use std::time::Duration;
use tauri::window::Color;
use tauri::{AppHandle, Manager, RunEvent, WebviewUrl, WebviewWindowBuilder};

#[cfg(windows)]
use std::os::windows::process::CommandExt;

const DEFAULT_PORT: u16 = 8000;
#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

struct SidecarState(Mutex<Option<Child>>);
struct ApiBaseState(Mutex<String>);

#[tauri::command]
fn get_api_base(state: tauri::State<'_, ApiBaseState>) -> String {
    state
        .0
        .lock()
        .map(|g| g.clone())
        .unwrap_or_else(|_| format!("http://127.0.0.1:{}", DEFAULT_PORT))
}

/// Detect portable mode when `portable.flag` sits beside the executable.
/// In portable mode, all backend data and WebView2 state stay strictly inside `<exe_dir>\data`.
fn detect_portable_root() -> Option<PathBuf> {
    let exe = std::env::current_exe().ok()?;
    let exe_dir = exe.parent()?.to_path_buf();
    if exe_dir.join("portable.flag").is_file() {
        Some(exe_dir)
    } else {
        None
    }
}

/// Confirm that our own FastAPI backend (not an unrelated process) is serving /health on `port`.
fn backend_already_listening(port: u16) -> bool {
    let addr_str = format!("127.0.0.1:{}", port);
    let addr: SocketAddr = match addr_str.parse() {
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
        addr_str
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

/// Pick port 8000 if free; otherwise ask the OS for an ephemeral free loopback port.
fn allocate_free_port() -> u16 {
    if let Ok(listener) = TcpListener::bind(("127.0.0.1", DEFAULT_PORT)) {
        drop(listener);
        return DEFAULT_PORT;
    }
    TcpListener::bind(("127.0.0.1", 0))
        .ok()
        .and_then(|l| l.local_addr().ok())
        .map(|addr| addr.port())
        .unwrap_or(DEFAULT_PORT)
}

fn resolve_sidecar_executable(app_handle: &AppHandle) -> Option<PathBuf> {
    #[cfg(windows)]
    const EXE_NAME: &str = "pr-review-backend.exe";
    #[cfg(not(windows))]
    const EXE_NAME: &str = "pr-review-backend";

    let mut candidates: Vec<PathBuf> = Vec::new();
    if let Ok(current_exe) = std::env::current_exe() {
        if let Some(exe_dir) = current_exe.parent() {
            candidates.push(exe_dir.join("sidecar").join("pr-review-backend").join(EXE_NAME));
            candidates.push(exe_dir.join("pr-review-backend").join(EXE_NAME));
            candidates.push(exe_dir.join(EXE_NAME));
        }
    }
    if let Ok(res_dir) = app_handle.path().resource_dir() {
        candidates.push(res_dir.join("sidecar").join("pr-review-backend").join(EXE_NAME));
        candidates.push(res_dir.join("pr-review-backend").join(EXE_NAME));
    }

    candidates.into_iter().find(|p| p.is_file())
}

fn spawn_backend_sidecar(
    app_handle: &AppHandle,
    port: u16,
    portable_root: Option<&Path>,
) -> Option<Child> {
    let sidecar_path = resolve_sidecar_executable(app_handle)?;
    let mut cmd = Command::new(&sidecar_path);
    cmd.env("PRWB_HOST", "127.0.0.1")
        .env("PRWB_PORT", port.to_string());
    if let Some(root) = portable_root {
        cmd.env("PRWB_DATA_DIR", root);
    }
    if let Some(parent) = sidecar_path.parent() {
        cmd.current_dir(parent);
    }
    #[cfg(windows)]
    cmd.creation_flags(CREATE_NO_WINDOW);

    cmd.spawn().ok()
}

fn stop_sidecar(state: &SidecarState) {
    if let Ok(mut guard) = state.0.lock() {
        if let Some(mut child) = guard.take() {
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
        .plugin(tauri_plugin_dialog::init())
        .manage(SidecarState(Mutex::new(None)))
        .manage(ApiBaseState(Mutex::new(format!(
            "http://127.0.0.1:{}",
            DEFAULT_PORT
        ))))
        .invoke_handler(tauri::generate_handler![get_api_base])
        .setup(|app| {
            let portable_root = detect_portable_root();

            let mut win_builder =
                WebviewWindowBuilder::new(app, "main", WebviewUrl::App("index.html".into()))
                    .title("PR Review Workbench")
                    .inner_size(1400.0, 880.0)
                    .min_inner_size(1024.0, 680.0)
                    .background_color(Color(0x0e, 0x0e, 0x10, 0xff));

            if let Some(ref root) = portable_root {
                let webview_dir = root.join("data").join("webview2");
                let _ = std::fs::create_dir_all(&webview_dir);
                win_builder = win_builder.data_directory(webview_dir);
            }
            win_builder.build()?;

            // Reuse an already-running dev backend on :8000; otherwise allocate a free port and launch --onedir sidecar.
            if !backend_already_listening(DEFAULT_PORT) {
                let port = allocate_free_port();
                if let Some(child) =
                    spawn_backend_sidecar(app.handle(), port, portable_root.as_deref())
                {
                    let base = format!("http://127.0.0.1:{}", port);
                    if let Ok(mut api_guard) = app.state::<ApiBaseState>().0.lock() {
                        *api_guard = base;
                    }
                    if let Ok(mut guard) = app.state::<SidecarState>().0.lock() {
                        *guard = Some(child);
                    }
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
